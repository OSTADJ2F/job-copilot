import csv
import json

import pytest

from jobflow import db, pipeline
from jobflow.cli import main


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    assert main(["init"]) == 0
    return tmp_path


def run(capsys, *argv):
    capsys.readouterr()
    code = main([*argv, "--json"])
    out = capsys.readouterr().out.strip().splitlines()
    return code, json.loads(out[-1])


def add(capsys, title="Senior Engineer", company="Acme", location="Remote", url=None):
    url = url or f"https://example.test/{company}/{title}".replace(" ", "-")
    return run(capsys, "add", url, "--title", title, "--company", company, "--location", location)


def test_dedupe_key_ignores_noise():
    assert pipeline.dedupe_key("Acme", "Sr. Engineer (Remote) - R1234", "Remote") == \
        pipeline.dedupe_key("Acme Inc.", "Senior Engineer", "remote")


def test_dedupe_key_keeps_different_titles_apart():
    assert pipeline.dedupe_key("Acme", "Senior Engineer", "Remote") != \
        pipeline.dedupe_key("Acme", "Staff Engineer", "Remote")


def test_add_and_list(home, capsys):
    code, out = add(capsys)
    assert code == 0 and out["new"] is True
    code, out = run(capsys, "list", "--status", "new")
    assert code == 0
    assert out["jobs"][0] == {"id": 1, "company": "Acme", "title": "Senior Engineer",
                              "location": "Remote", "status": "new", "score": None, "why": None}


def test_add_same_job_twice_is_not_new(home, capsys):
    add(capsys)
    code, out = add(capsys, title="Sr. Engineer", url="https://other.test/x")
    assert code == 0 and out == {"id": 1, "new": False, "status": "new"}


def test_add_without_title_errors(home, capsys):
    code, out = run(capsys, "add", "https://unknown.test/job")
    assert code == 1 and "--title" in out["error"]


def test_add_with_jd_file_saves_posting_text(home, capsys, tmp_path):
    jd = tmp_path / "jd.txt"
    jd.write_text("Build things.", encoding="utf-8")
    _, out = run(capsys, "add", "https://example.test/1", "--title", "Engineer", "--company", "Acme",
                 "--jd-file", str(jd))
    _, shown = run(capsys, "show", str(out["id"]))
    assert shown["description"] == "Build things."


def test_show_includes_history_and_notes(home, capsys):
    add(capsys)
    run(capsys, "note", "1", "Recruiter is Sam")
    _, out = run(capsys, "show", "1")
    assert out["job"]["title"] == "Senior Engineer"
    assert [n["text"] for n in out["notes"]] == ["Recruiter is Sam"]
    assert out["events"][0]["to_status"] == "new"


def test_set_status_many_ids(home, capsys):
    add(capsys)
    add(capsys, title="Data Engineer")
    code, out = run(capsys, "set-status", "1", "2", "approved")
    assert code == 0 and out == {"updated": [1, 2], "errors": []}


def test_set_status_reports_bad_ids_and_exits_nonzero(home, capsys):
    add(capsys)
    code, out = run(capsys, "set-status", "1", "99", "approved")
    assert code == 1
    assert out["updated"] == [1]
    assert out["errors"][0]["id"] == 99


def test_skip_needs_reason(home, capsys):
    add(capsys)
    code, out = run(capsys, "set-status", "1", "skipped")
    assert code == 1 and "reason" in out["errors"][0]["error"]
    code, _ = run(capsys, "set-status", "1", "skipped", "--reason", "too junior")
    assert code == 0


def test_export_writes_one_row_per_job(home, capsys):
    add(capsys)
    add(capsys, title="Data Engineer")
    run(capsys, "set-status", "1", "applied")
    code, out = run(capsys, "export")
    rows = list(csv.DictReader(open(home / "data" / "tracker.csv", encoding="utf-8")))
    assert code == 0 and out["rows"] == 2
    assert {r["title"]: r["status"] for r in rows} == {"Senior Engineer": "applied", "Data Engineer": "new"}
    assert rows[0]["applied_at"] or rows[1]["applied_at"]


def test_tracker_csv_refreshes_after_status_change(home, capsys):
    add(capsys)
    run(capsys, "set-status", "1", "applied")
    rows = list(csv.DictReader(open(home / "data" / "tracker.csv", encoding="utf-8")))
    assert rows[0]["status"] == "applied"


def test_due_lists_applied_jobs_past_follow_up(home, capsys, monkeypatch):
    add(capsys)
    add(capsys, title="Data Engineer")
    monkeypatch.setattr(db, "now", lambda: "2026-03-01T09:00:00+00:00")
    run(capsys, "set-status", "1", "2", "applied")
    run(capsys, "set-status", "2", "rejected")
    monkeypatch.setattr(db, "now", lambda: "2026-03-09T09:00:00+00:00")
    _, out = run(capsys, "due")
    assert [j["id"] for j in out["due"]] == [1]


def test_due_empty_before_follow_up_date(home, capsys, monkeypatch):
    add(capsys)
    monkeypatch.setattr(db, "now", lambda: "2026-03-01T09:00:00+00:00")
    run(capsys, "set-status", "1", "applied")
    monkeypatch.setattr(db, "now", lambda: "2026-03-05T09:00:00+00:00")
    _, out = run(capsys, "due")
    assert out["due"] == []


def test_stats_counts_by_status(home, capsys):
    add(capsys)
    add(capsys, title="Data Engineer")
    run(capsys, "set-status", "1", "applied")
    _, out = run(capsys, "stats")
    assert out["by_status"] == {"applied": 1, "new": 1}
    assert out["total"] == 2


def test_non_latin_text_prints_through_a_pipe(home):
    import os, subprocess, sys
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    cmd = [sys.executable, "-m", "jobflow", "add", "https://example.test/t", "--title", "エンジニア",
           "--company", "東京 Labs", "--json"]
    subprocess.run(cmd, cwd=home, env=env, capture_output=True, check=True)
    out = subprocess.run([sys.executable, "-m", "jobflow", "list", "--json"], cwd=home, env=env,
                         capture_output=True)
    assert out.returncode == 0, out.stderr.decode(errors="replace")
    assert "東京 Labs" in out.stdout.decode("utf-8")


def test_list_filters_by_company(home, capsys):
    add(capsys)
    add(capsys, title="Analyst", company="Beta Corp")
    _, out = run(capsys, "list", "--company", "beta")
    assert [j["company"] for j in out["jobs"]] == ["Beta Corp"]


def test_check_reports_template_profile_as_incomplete(home, capsys):
    code, out = run(capsys, "check")
    assert code == 1 and "identity.first_name" in out["error"]


def test_check_ok_after_profile_filled(home, capsys):
    import yaml
    prof = home / "data" / "profile.yaml"
    data = yaml.safe_load(prof.read_text(encoding="utf-8"))
    data["identity"].update(first_name="Ada", last_name="Lovelace", email="ada@example.test")
    prof.write_text(yaml.safe_dump(data), encoding="utf-8")
    code, out = run(capsys, "check")
    assert code == 0 and out["ok"] is True
    assert out["resume_found"] is False


# ---- final review fixes ----------------------------------------------------

def test_add_same_url_with_different_title_is_not_new(home, capsys):
    run(capsys, "add", "https://x.test/1", "--title", "Engineer", "--company", "Acme", "--location", "Remote")
    code, out = run(capsys, "add", "https://x.test/1", "--title", "Software Engineer III",
                    "--company", "Acme", "--location", "Remote (US)")
    assert code == 0 and out == {"id": 1, "new": False, "status": "new"}


def test_add_known_url_needs_no_title(home, capsys):
    add(capsys, url="https://x.test/2")
    code, out = run(capsys, "add", "https://x.test/2")
    assert code == 0 and out["id"] == 1 and out["new"] is False


def test_add_with_missing_jd_file_errors_and_adds_nothing(home, capsys):
    code, out = run(capsys, "add", "https://x.test/3", "--title", "Engineer", "--company", "Acme",
                    "--jd-file", "nope.txt")
    assert code == 1 and "nope.txt" in out["error"]
    _, listed = run(capsys, "list")
    assert listed["jobs"] == []


def test_add_attaches_description_to_existing_job_without_one(home, capsys, tmp_path):
    add(capsys, url="https://x.test/4")
    jd = tmp_path / "jd.txt"
    jd.write_text("Late text.", encoding="utf-8")
    run(capsys, "add", "https://x.test/4", "--jd-file", str(jd))
    _, shown = run(capsys, "show", "1")
    assert shown["description"] == "Late text."


def test_add_from_json_file(home, capsys, tmp_path):
    src = tmp_path / "in.json"
    src.write_text(json.dumps({"url": "https://x.test/5", "title": "Eng $(whoami) \"q\"",
                               "company": "Acme", "location": "Berlin",
                               "description": "Full posting."}), encoding="utf-8")
    code, out = run(capsys, "add", "--from-json", str(src))
    assert code == 0 and out["new"] is True
    _, shown = run(capsys, "show", str(out["id"]))
    assert shown["job"]["title"] == "Eng $(whoami) \"q\""
    assert shown["description"] == "Full posting."


def test_tracker_csv_lives_in_data(home, capsys):
    add(capsys)
    _, out = run(capsys, "export")
    assert out["path"].endswith(str(home / "data" / "tracker.csv")[-30:])
    assert not (home / "tracker.csv").exists()


def test_list_company_filter_folds_non_ascii_case(home, capsys):
    add(capsys, company="Émile Co")
    for q in ("Émile", "émile", "ÉMILE"):
        _, out = run(capsys, "list", "--company", q)
        assert [j["company"] for j in out["jobs"]] == ["Émile Co"], q


def test_dedupe_keeps_cpp_and_csharp_apart():
    assert pipeline.dedupe_key("Acme", "C++ Developer", "Berlin") != \
        pipeline.dedupe_key("Acme", "C# Developer", "Berlin")


def test_dedupe_keeps_remote_regions_apart():
    assert pipeline.dedupe_key("Acme", "Engineer", "Remote - US") != \
        pipeline.dedupe_key("Acme", "Engineer", "Remote - EU")
    assert pipeline.dedupe_key("Acme", "Engineer", "Remote (US)") == \
        pipeline.dedupe_key("Acme", "Engineer", "US - Remote")


def test_add_from_json_list_adds_each(home, capsys, tmp_path):
    src = tmp_path / "many.json"
    src.write_text(json.dumps([
        {"url": "https://x.test/a", "title": "Engineer", "company": "Acme", "location": "Remote"},
        {"url": "https://x.test/b", "title": "Analyst", "company": "Beta", "description": "Numbers."},
        {"url": "https://x.test/c", "company": "NoTitle"},
    ]), encoding="utf-8")
    code, out = run(capsys, "add", "--from-json", str(src))
    assert code == 1
    assert [r["id"] for r in out["added"]] == [1, 2]
    assert out["errors"][0]["index"] == 3


def test_answer_add_refuses_a_password_question(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    f = tmp_path / "a.json"
    f.write_text(json.dumps([{"q": "Create a password", "answer": "x"}]), encoding="utf-8")
    capsys.readouterr()
    assert main(["answer", "add", "--from-json", str(f), "--json"]) == 1
    assert "password" in capsys.readouterr().out.lower()


def test_answer_add_refuses_a_government_id_question(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    f = tmp_path / "a.json"
    f.write_text(json.dumps([{"q": "Social insurance number (SIN)", "answer": "123 456 789"}]), encoding="utf-8")
    capsys.readouterr()
    assert main(["answer", "add", "--from-json", str(f), "--json"]) == 1
    assert "never saved" in capsys.readouterr().out
    assert "123 456 789" not in (tmp_path / "data" / "answers.yaml").read_text(encoding="utf-8")
