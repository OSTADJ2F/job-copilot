import json

import pytest
import yaml

from jobflow import config, db
from jobflow.cli import main
from jobflow.forms import greenhouse
from jobflow.forms.schema import Field

FIELDS = [
    Field("first_name", "First Name", "text", True, selector="#first_name"),
    Field("email", "Email", "text", True, selector="#email"),
    Field("resume", "Resume/CV", "file", True, selector="#resume"),
    Field("q1", "Do you require visa sponsorship?", "combobox", True, ["Yes", "No"], "#q1"),
    Field("q2", "Have you ever interviewed at Acme before?", "combobox", True, ["Yes", "No"], "#q2"),
    Field("q3", "Why Acme?", "textarea", True, selector="#q3"),
    Field("q4", "Additional Information", "textarea", False, selector="#q4"),
    Field("q5", "Please read the arbitration agreement below", "combobox", True, ["I agree"], "#q5"),
]


@pytest.fixture
def home(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    d = tmp_path / "data"
    p = yaml.safe_load((d / "profile.yaml").read_text(encoding="utf-8"))
    p["identity"].update(first_name="Sam", last_name="Rivera", email="sam@example.test")
    p["work_auth"] = [{"country": "US", "authorized": True, "needs_sponsorship": False}]
    (d / "profile.yaml").write_text(yaml.safe_dump(p), encoding="utf-8")
    (d / "resumes" / "resume.pdf").write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(greenhouse, "fetch_fields", lambda slug, job_id, client: list(FIELDS))
    c = db.connect(d / "jobs.db")
    db.upsert_job(c, db.Job(dedupe_key="k", company="Acme", title="Engineer", source="greenhouse:acme",
                            ats="greenhouse", ats_job_id="77", location="Chicago, IL",
                            url="https://job-boards.greenhouse.io/acme/jobs/77",
                            apply_url="https://job-boards.greenhouse.io/acme/jobs/77", status="approved"))
    c.close()
    capsys.readouterr()
    return tmp_path


def run(capsys, *argv):
    capsys.readouterr()
    code = main([*argv, "--json"])
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def write_json(home, name, data):
    p = home / name
    p.write_text(json.dumps(data), encoding="utf-8")
    return str(p)


def test_form_splits_resolved_and_unresolved(home, capsys):
    code, out = run(capsys, "form", "1")
    assert code == 0 and out["resolved"] == 4          # name, email, resume, sponsorship (US from Chicago, IL)
    kinds = {u["label"]: u["kind"] for u in out["unresolved"]}
    assert kinds == {"Have you ever interviewed at Acme before?": "factual", "Why Acme?": "freetext",
                     "Additional Information": "freetext",
                     "Please read the arbitration agreement below": "consent"}
    assert (home / out["dir"] / "form.json").exists()


def test_packet_rejects_factual_answer_from_model(home, capsys):
    run(capsys, "form", "1")
    f = write_json(home, "a.json", {"q2": "No", "q3": "Because."})
    code, out = run(capsys, "packet", "1", "--answers", f)
    assert code == 1 and "answer add" in out["error"] and "interviewed" in out["error"]


def test_packet_lists_missing_required_facts(home, capsys):
    run(capsys, "form", "1")
    code, out = run(capsys, "packet", "1", "--answers", write_json(home, "a.json", {"q3": "Because."}))
    assert code == 1 and "Have you ever interviewed at Acme before?" in out["error"]


def test_packet_after_user_answer_is_saved(home, capsys):
    _, form = run(capsys, "form", "1")
    row = next(u for u in form["unresolved"] if u["label"].startswith("Have you ever interviewed"))
    assert row["scope"] == "company:acme"
    bank = write_json(home, "bank.json", [{"q": row["label"], "answer": "No", "options": row["options"],
                                           "scope": row["scope"]}])
    code, out = run(capsys, "answer", "add", "--from-json", bank)
    assert code == 0 and out["saved"] == 1
    code, out = run(capsys, "packet", "1", "--answers", write_json(home, "a.json", {"q3": "I like rockets."}))
    assert code == 0 and out["review"] == 1 and out["blank"] == ["Additional Information",
                                                                  "Please read the arbitration agreement below"]
    pk = json.loads((home / out["packet"]).read_text(encoding="utf-8"))
    vals = {f["key"]: f for f in pk["fields"]}
    assert vals["q2"]["value"] == "No" and vals["q2"]["source"] == "answers"
    assert vals["q3"]["value"] == "I like rockets." and vals["q3"]["review"] is True
    assert vals["q5"]["value"] is None and vals["q5"]["kind"] == "consent"
    assert vals["resume"]["value"].endswith("resume.pdf")
    c = db.connect(config.data_dir() / "jobs.db")
    assert db.get_job(c, 1)["status"] == "prepared"


def test_answer_choice_must_be_an_option(home, capsys):
    run(capsys, "form", "1")
    run(capsys, "answer", "add", "--from-json", write_json(home, "b.json", [
        {"q": "Have you ever interviewed at Acme before?", "answer": "Never", "options": ["Yes", "No"]}]))
    code, out = run(capsys, "packet", "1", "--answers", write_json(home, "a.json", {"q3": "x"}))
    assert code == 1 and "Have you ever interviewed" in out["error"]


def test_form_with_no_fields_points_to_assisted_path(home, capsys, monkeypatch):
    monkeypatch.setattr(greenhouse, "fetch_fields", lambda *a: [])
    code, out = run(capsys, "form", "1")
    assert code == 1 and "/job-apply" in out["error"]
