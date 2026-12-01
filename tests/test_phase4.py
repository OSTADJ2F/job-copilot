"""Phase 4: feedback, calibration, dashboard, résumé variants, open applications."""
import json

import pytest
import yaml

from jobflow import db
from jobflow.cli import main


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    return tmp_path


@pytest.fixture
def conn(home):
    c = db.connect(home / "data" / "jobs.db")
    yield c
    c.close()


def job(conn, n, verdict=None, score=None, status="scored", company=None, title="Engineer", url=None):
    jid, _ = db.upsert_job(conn, db.Job(dedupe_key=f"k{n}", company=company or f"Co{n}", title=title,
                                     url=url or f"https://jobs.test/{n}", status=status))
    if verdict:
        db.update_job(conn, jid, verdict=verdict, score=score)
    return jid


def run(capsys, *args):
    capsys.readouterr()
    code = main([*args, "--json"])
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


# ---- Task 17: feedback and calibration ----------------------------------------------------------

def test_feedback_one_row_per_job_latest_decision(conn, capsys):
    a = job(conn, 1, "apply", 80)
    b = job(conn, 2, "maybe", 60)
    db.set_status(conn, a, "approved")
    db.set_status(conn, a, "skipped", reason="changed my mind: on-site")
    db.set_status(conn, b, "skipped", reason="too junior")
    _, out = run(capsys, "feedback")
    rows = {r["id"]: r for r in out["feedback"]}
    assert len(out["feedback"]) == 2
    assert rows[a]["decision"] == "skipped" and rows[a]["reason"] == "changed my mind: on-site"
    assert rows[a]["verdict"] == "apply" and rows[a]["score"] == 80


def test_stats_approval_rate_by_verdict(conn, capsys):
    a1, a2, a3 = (job(conn, i, "apply", 80) for i in (1, 2, 3))
    m1 = job(conn, 4, "maybe", 60)
    job(conn, 5, "skip", 20)                      # never decided
    db.set_status(conn, a1, "approved")
    db.set_status(conn, a2, "applied")            # applied straight from the shortlist counts as approved
    db.set_status(conn, a2, "interview")
    db.set_status(conn, a3, "skipped", reason="on-site")
    db.set_status(conn, m1, "skipped", reason="On-site")
    _, out = run(capsys, "stats")
    v = out["by_verdict"]
    assert v["apply"] == {"decided": 3, "approved": 2, "skipped": 1, "approval_rate": 0.67,
                          "applied": 1, "interviews": 1}
    assert v["maybe"]["approval_rate"] == 0.0
    assert v["skip"] == {"decided": 0, "approved": 0, "skipped": 0, "approval_rate": None,
                         "applied": 0, "interviews": 0}


def test_stats_top_skip_reasons(conn, capsys):
    for i, r in enumerate(["On-site", "on-site ", "too junior", "on-site", "Too junior", "pay"], 1):
        db.set_status(conn, job(conn, i, "apply", 75), "skipped", reason=r)
    _, out = run(capsys, "stats")
    assert out["skip_reasons"][:2] == [{"reason": "on-site", "count": 3}, {"reason": "too junior", "count": 2}]


# ---- Task 18: dashboard -------------------------------------------------------------------------

def page(home):
    return (home / "data" / "dashboard.html").read_text(encoding="utf-8")


def test_dashboard_escapes_job_text(home, conn, capsys):
    job(conn, 1, "apply", 90, status="shortlisted", company="<script>alert(1)</script>",
        title='Eng "<img src=x onerror=alert(2)>"')
    code, out = run(capsys, "dashboard")
    html = page(home)
    assert code == 0 and out["path"].endswith("dashboard.html")
    assert "<script>alert" not in html and "<img src=x" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "Content-Security-Policy" in html and "default-src 'none'" in html


def test_dashboard_links_only_http_urls(home, conn, capsys):
    job(conn, 1, "apply", 90, status="shortlisted", title="Good", url="https://jobs.test/good")
    job(conn, 2, "apply", 80, status="shortlisted", title="Bad", url="javascript:alert(1)")
    run(capsys, "dashboard")
    html = page(home)
    assert 'href="https://jobs.test/good"' in html
    assert "javascript:" not in html


def test_dashboard_shows_funnel_and_due(home, conn, capsys):
    a = job(conn, 1, "apply", 90, status="shortlisted", company="Acme")
    job(conn, 2, "maybe", 60, status="shortlisted", company="Beta")
    db.set_status(conn, a, "applied")
    conn.execute("UPDATE applications SET follow_up_on='2000-01-01' WHERE job_id=?", (a,))
    conn.commit()
    run(capsys, "dashboard")
    html = page(home)
    assert 'data-stage="shortlisted">1<' in html and 'data-stage="applied">1<' in html
    due = html[html.index('id="due"'):]
    due = due[:due.index("</section>")]
    assert "Acme" in due and "Beta" not in due


def test_status_change_refreshes_dashboard(home, conn, capsys):
    a = job(conn, 1, "apply", 90, status="shortlisted", company="Acme")
    conn.commit()
    assert main(["set-status", str(a), "approved", "--json"]) == 0
    assert 'data-stage="approved">1<' in page(home)


# ---- Task 19: résumé variants, open applications ------------------------------------------------

def _profile(home, variants=None):
    d = home / "data"
    p = yaml.safe_load((d / "profile.yaml").read_text(encoding="utf-8"))
    p["identity"].update(first_name="Sam", last_name="Rivera", email="sam@example.test")
    if variants is not None:
        p["resumes"]["variants"] = variants
    (d / "profile.yaml").write_text(yaml.safe_dump(p), encoding="utf-8")
    (d / "resumes" / "resume.pdf").write_bytes(b"%PDF-1.4\n")
    (d / "resumes" / "data.pdf").write_bytes(b"%PDF-1.4\n")


VARIANTS = {"data (engineer|scientist)": "resumes/data.pdf"}


def test_resume_variant_chosen_by_title(home):
    from jobflow import config
    from jobflow.apply_cmds import resume_for
    _profile(home, VARIANTS)
    prof = config.load_profile(home / "data" / "profile.yaml")
    name, path = resume_for(prof, "Senior Data Engineer")
    assert name == "data (engineer|scientist)" and path == (home / "data" / "resumes" / "data.pdf").resolve()


def test_default_resume_when_no_variant_matches(home):
    from jobflow import config
    from jobflow.apply_cmds import resume_for
    _profile(home, VARIANTS)
    prof = config.load_profile(home / "data" / "profile.yaml")
    assert resume_for(prof, "Backend Engineer") == ("default", (home / "data" / "resumes" / "resume.pdf").resolve())


def test_packet_records_resume_variant(home, conn, capsys):
    from jobflow.commands import job_dir
    _profile(home, VARIANTS)
    jid = job(conn, 1, "apply", 90, status="approved", company="Acme", title="Data Engineer")
    d = job_dir(jid, "Acme", "Data Engineer")
    d.mkdir(parents=True)
    (d / "form.json").write_text(json.dumps([
        {"key": "first_name", "label": "First Name", "type": "text", "required": True, "selector": "#first_name"},
        {"key": "resume", "label": "Resume", "type": "file", "selector": "#resume"}]), encoding="utf-8")
    code, out = run(capsys, "packet", str(jid))
    assert code == 0, out
    assert db.get_application(conn, jid)["resume_variant"] == "data (engineer|scientist)"
    pk = json.loads((d / "packet.json").read_text(encoding="utf-8"))
    assert pk["resume_path"].endswith("data.pdf")
    assert [f["value"] for f in pk["fields"] if f["key"] == "resume"][0].endswith("data.pdf")


def test_check_rejects_bad_variant_pattern(home, capsys):
    _profile(home, {"data (": "resumes/data.pdf"})
    code, out = run(capsys, "check")
    assert code != 0 and "variants" in out["error"]


def test_due_all_lists_open_applications(conn, capsys):
    a, b, c, d = (job(conn, i, "apply", 80, status="shortlisted", company=f"Co{i}") for i in (1, 2, 3, 4))
    for j in (a, b, c, d):
        db.set_status(conn, j, "applied")
    db.set_status(conn, b, "interview")
    db.set_status(conn, c, "rejected")
    _, out = run(capsys, "due", "--all")
    got = {r["id"]: r["status"] for r in out["due"]}
    assert got == {a: "applied", b: "interview", d: "applied"}
    assert all(r["applied_at"] for r in out["due"])


def test_prepared_job_is_not_counted_as_applied(home, conn, capsys):
    """A packet creates the applications row before the user applies; it is not an application yet."""
    a = job(conn, 1, "apply", 90, status="approved", company="Acme")
    conn.execute("INSERT INTO applications(job_id, packet_path) VALUES(?, 'x/packet.json')", (a,))
    db.set_status(conn, a, "prepared")
    _, out = run(capsys, "stats")
    assert out["applied"] == 0
    run(capsys, "dashboard")
    recent = page(home)
    recent = recent[recent.index('id="recent"'):]
    assert "Acme" not in recent[:recent.index("</section>")]


# ---- Phase 4 review fixes -----------------------------------------------------------------------

def test_interview_later_rejected_still_counts(conn, capsys):
    a = job(conn, 1, "apply", 85)
    for s in ("applied", "interview", "rejected"):
        db.set_status(conn, a, s)
    _, out = run(capsys, "stats")
    assert out["by_verdict"]["apply"]["interviews"] == 1


def test_form_names_the_chosen_resume(home, conn, capsys, monkeypatch):
    from jobflow import apply_cmds
    from jobflow.forms import schema
    _profile(home, VARIANTS)
    (home / "data" / "resumes" / "data.pdf").unlink()            # the variant was never copied
    jid = job(conn, 1, "apply", 90, status="approved", title="Data Engineer")
    monkeypatch.setattr(apply_cmds, "get_fields", lambda j: [schema.Field(
        key="resume", label="Resume", type="file", required=True, options=[], selector="#resume")])
    code, out = run(capsys, "form", str(jid))
    assert code == 0 and out["resume_found"] is False
    assert out["resume_path"] == "resumes/data.pdf" and out["resume_variant"] == "data (engineer|scientist)"


def test_dashboard_error_does_not_fail_a_committed_change(home, conn, capsys, monkeypatch):
    import sqlite3
    from jobflow import dashboard
    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(dashboard, "write", locked)
    a = job(conn, 1, "apply", 90, status="shortlisted")
    code, _ = run(capsys, "set-status", str(a), "approved")
    assert code == 0 and db.get_job(conn, a)["status"] == "approved"
    assert (home / "data" / "tracker.csv").exists()


# ---- triage: which connector results deserve a details call -------------------------------------

def test_triage_lists_only_new_results_that_pass_the_filters(home, conn, capsys):
    pr = yaml.safe_load((home / "data" / "preferences.yaml").read_text(encoding="utf-8"))
    pr.update(titles_include=["software developer"], titles_exclude=["senior"], locations=["Canada"])
    (home / "data" / "preferences.yaml").write_text(yaml.safe_dump(pr), encoding="utf-8")
    _profile(home)
    job(conn, 9, company="Known Co", title="Software Developer", url="https://jobs.test/known")
    db.update_job(conn, 1, location="Toronto, ON")
    items = [
        {"url": "https://to.indeed.test/a", "title": "Junior Software Developer", "company": "PK", "location": "Calgary, AB"},
        {"url": "https://to.indeed.test/b", "title": "Senior Software Developer", "company": "X", "location": "Toronto, ON"},
        {"url": "https://to.indeed.test/c", "title": "Software Developer", "company": "Y", "location": "Austin, TX"},
        {"url": "https://to.indeed.test/d", "title": "Software Developer", "company": "Known Co", "location": "Toronto, ON"},
        {"url": "https://to.indeed.test/e", "title": "Accountant", "company": "Z", "location": "Halifax, NS"},
    ]
    f = home / "data" / "scoring" / "indeed.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(items), encoding="utf-8")
    code, out = run(capsys, "triage", str(f))
    assert code == 0, out
    assert out["fetch_details"] == ["https://to.indeed.test/a"]
    assert out["known"] == 1 and out["filtered"] == 3


def test_batch_rescore_includes_undecided_scored_jobs(home, conn, capsys):
    _profile(home)
    pr = yaml.safe_load((home / "data" / "preferences.yaml").read_text(encoding="utf-8"))
    pr["titles_include"] = ["engineer"]
    (home / "data" / "preferences.yaml").write_text(yaml.safe_dump(pr), encoding="utf-8")
    a = job(conn, 1, "skip", 20, status="scored")
    b = job(conn, 2, "maybe", 55, status="shortlisted")
    c = job(conn, 3, "apply", 80, status="approved")
    _, out = run(capsys, "batch")
    assert out["jobs"] == 0
    _, out = run(capsys, "batch", "--rescore")
    ids = {j["id"] for j in json.loads(open(out["batches"][0], encoding="utf-8").read())["jobs"]}
    assert ids == {a, b}
