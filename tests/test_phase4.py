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
