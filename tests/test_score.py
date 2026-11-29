import json
from datetime import date

import pytest
import yaml

from jobflow import config, db, search
from jobflow.cli import main
from jobflow.sources.base import RawJob


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    from tests.test_review2 import _setup
    _setup(tmp_path)
    return tmp_path


def run(capsys, *argv):
    capsys.readouterr()
    code = main([*argv, "--json"])
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def add_jobs(capsys, n):
    for i in range(n):
        run(capsys, "add", f"https://x.test/{i}", "--title", f"Engineer {i}", "--company", f"Co{i}")


def scores_file(tmp_path, rows, raw_lines=()):
    p = tmp_path / "scores.jsonl"
    lines = [json.dumps(r) for r in rows] + list(raw_lines)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(p)


def row(i, score, verdict="apply"):
    return {"id": i, "score": score, "verdict": verdict, "why": f"reason {i}", "flags": []}


def test_score_stores_rows_and_moves_to_scored(home, capsys, tmp_path):
    add_jobs(capsys, 2)
    code, out = run(capsys, "score", "--file", scores_file(tmp_path, [row(1, 80), row(2, 40, "skip")]))
    assert code == 0 and out == {"stored": 2, "errors": []}
    _, listed = run(capsys, "list", "--status", "scored")
    assert [(j["id"], j["score"], j["why"]) for j in listed["jobs"]] == [(1, 80, "reason 1"), (2, 40, "reason 2")]


def test_malformed_line_rejected_with_line_number_rest_stored(home, capsys, tmp_path):
    add_jobs(capsys, 2)
    f = scores_file(tmp_path, [row(1, 80)], raw_lines=["{not json", json.dumps(row(2, 300))])
    code, out = run(capsys, "score", "--file", f)
    assert code == 1 and out["stored"] == 1
    assert [e["line"] for e in out["errors"]] == [2, 3]
    assert "score" in out["errors"][1]["error"]


def test_score_for_unknown_id_is_an_error(home, capsys, tmp_path):
    code, out = run(capsys, "score", "--file", scores_file(tmp_path, [row(42, 80)]))
    assert code == 1 and "42" in out["errors"][0]["error"]


def test_score_reads_stdin(home, capsys, monkeypatch):
    import io
    add_jobs(capsys, 1)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(row(1, 70)) + "\n"))
    code, out = run(capsys, "score", "--stdin")
    assert code == 0 and out["stored"] == 1


def test_shortlist_takes_top_n_non_skip(home, capsys, tmp_path):
    prefs = home / "data" / "preferences.yaml"
    data = yaml.safe_load(prefs.read_text(encoding="utf-8"))
    data["shortlist_size"] = 2
    prefs.write_text(yaml.safe_dump(data), encoding="utf-8")
    add_jobs(capsys, 4)
    run(capsys, "score", "--file", scores_file(tmp_path, [row(1, 60), row(2, 30), row(3, 90),
                                                         row(4, 70, "maybe")]))
    code, out = run(capsys, "shortlist")
    assert code == 0 and out["shortlisted"] == [3, 4]
    code, out = run(capsys, "shortlist")
    assert out["shortlisted"] == []          # already full


def test_batch_writes_files_with_rubric_and_feedback(home, capsys):
    add_jobs(capsys, 3)
    run(capsys, "set-status", "3", "skipped", "--reason", "too junior")
    code, out = run(capsys, "batch", "--size", "1")
    assert code == 0 and out["jobs"] == 2 and len(out["batches"]) == 2
    b = json.loads((home / out["batches"][0]).read_text(encoding="utf-8"))
    assert [j["id"] for j in b["jobs"]] == [1]
    assert set(b["rubric"]) >= {"titles_include", "must_have", "nice_to_have", "dealbreakers"}
    assert b["feedback"][0]["decision"] == "skipped" and b["feedback"][0]["reason"] == "too junior"
    assert b["scores_file"].endswith(".scores.jsonl")


def test_batch_truncates_long_descriptions(home, capsys, tmp_path):
    jd = tmp_path / "jd.txt"
    jd.write_text("x" * 5000, encoding="utf-8")
    run(capsys, "add", "https://x.test/long", "--title", "Engineer", "--company", "Acme", "--jd-file", str(jd))
    _, out = run(capsys, "batch")
    b = json.loads((home / out["batches"][0]).read_text(encoding="utf-8"))
    assert len(b["jobs"][0]["description"]) == 3000


def test_batch_with_nothing_new(home, capsys):
    _, out = run(capsys, "batch")
    assert out == {"jobs": 0, "batches": []}


def test_feedback_lists_recent_decisions(home, capsys):
    add_jobs(capsys, 2)
    run(capsys, "set-status", "1", "approved")
    run(capsys, "set-status", "2", "skipped", "--reason", "on-site only")
    _, out = run(capsys, "feedback", "--last", "5")
    assert [(f["id"], f["decision"]) for f in out["feedback"]] == [(2, "skipped"), (1, "approved")]


def test_fetch_filters_jobs_below_prescore_threshold(home):
    conn = db.connect(config.data_dir() / "jobs.db")
    prefs = config.Preferences(titles_include=["engineer"], must_have=["rust"], locations=["Berlin"],
                               remote=False, prescore_threshold=70)
    weak = RawJob(source="s", company="Acme", title="Engineer", url="https://x.test/w", location="Paris",
                  posted_at="2026-11-27", description="Java")

    class Src:
        name = "s"

        def fetch(self, client):
            return [weak]
    # passes the hard filter on title but location/must-have give a low prescore
    prefs.locations = []
    out = search.run_fetch(conn, [Src()], prefs, client=None, today=date(2026, 11, 28))
    assert out["filtered"] == 1
    assert db.get_job(conn, 1)["status_reason"].startswith("low match")


def test_score_file_path_relative_to_home(home, capsys, tmp_path, monkeypatch):
    add_jobs(capsys, 1)
    (home / "data" / "scoring").mkdir(exist_ok=True)
    (home / "data" / "scoring" / "s.jsonl").write_text(json.dumps(row(1, 70)) + "\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path.parent)          # somewhere that is not JOBFLOW_HOME
    code, out = run(capsys, "score", "--file", "data/scoring/s.jsonl")
    assert code == 0 and out["stored"] == 1


def test_batch_excerpt_keeps_requirements_of_long_posting(home, capsys, tmp_path):
    text = "About us. " * 400 + "\n\nWhat you'll need\n- 3+ years of Python\n- Postgres\n" + "Benefits. " * 200
    jd = tmp_path / "jd.txt"
    jd.write_text(text, encoding="utf-8")
    run(capsys, "add", "https://x.test/req", "--title", "Engineer", "--company", "Acme", "--jd-file", str(jd))
    _, out = run(capsys, "batch")
    desc = json.loads((home / out["batches"][0]).read_text(encoding="utf-8"))["jobs"][0]["description"]
    assert "3+ years of Python" in desc and desc.startswith("About us.")
    assert len(desc) <= 3010
