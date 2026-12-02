"""Phase 4: dashboard, open applications."""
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


def test_dashboard_counts_and_lists_saved_and_applying_jobs(home, conn, capsys):
    job(conn, 1, status="saved", company="Acme")
    job(conn, 2, status="applying", company="Beta")
    conn.commit()
    run(capsys, "dashboard")
    html = page(home)
    bars = html[html.index('class="bars"'):html.index('class="other"')]
    assert 'data-stage="saved">1<' in bars and 'data-stage="applying">1<' in bars
    open_ = html[html.index('id="open"'):]
    open_ = open_[:open_.index("</section>")]
    assert "Acme" in open_ and "Beta" in open_ and "Nothing in progress" not in open_
    assert open_.index("Beta") < open_.index("Acme")   # applying before saved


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

