import pytest

from jobflow import db


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "jobs.db")
    yield c
    c.close()


def make_job(**kw):
    base = dict(dedupe_key="acme|senior engineer|remote", source="manual", company="Acme",
                title="Senior Engineer", location="Remote", url="https://example.test/1")
    base.update(kw)
    return db.Job(**base)


def test_upsert_new_job_returns_id_and_new(conn):
    job_id, was_new = db.upsert_job(conn, make_job())
    assert was_new is True
    assert db.get_job(conn, job_id)["status"] == "new"


def test_upsert_existing_key_updates_last_seen_not_new(conn, monkeypatch):
    monkeypatch.setattr(db, "now", lambda: "2026-01-01T00:00:00+00:00")
    first, _ = db.upsert_job(conn, make_job())
    monkeypatch.setattr(db, "now", lambda: "2026-01-05T00:00:00+00:00")
    again, was_new = db.upsert_job(conn, make_job(url="https://example.test/other"))
    row = db.get_job(conn, first)
    assert (again, was_new) == (first, False)
    assert row["first_seen"] == "2026-01-01T00:00:00+00:00"
    assert row["last_seen"] == "2026-01-05T00:00:00+00:00"


def test_illegal_transition_raises(conn):
    job_id, _ = db.upsert_job(conn, make_job())
    with pytest.raises(db.TransitionError, match="new -> offer"):
        db.set_status(conn, job_id, "offer")


def test_unknown_status_raises(conn):
    job_id, _ = db.upsert_job(conn, make_job())
    with pytest.raises(db.TransitionError, match="unknown status"):
        db.set_status(conn, job_id, "hired")


def test_every_transition_writes_event(conn):
    job_id, _ = db.upsert_job(conn, make_job())
    db.set_status(conn, job_id, "scored")
    db.set_status(conn, job_id, "shortlisted")
    events = db.events_for(conn, job_id)
    assert [(e["from_status"], e["to_status"]) for e in events] == [
        (None, "new"), ("new", "scored"), ("scored", "shortlisted")]


def test_skipped_requires_reason(conn):
    job_id, _ = db.upsert_job(conn, make_job())
    with pytest.raises(db.TransitionError, match="reason"):
        db.set_status(conn, job_id, "skipped")
    db.set_status(conn, job_id, "skipped", reason="too junior")
    assert db.get_job(conn, job_id)["status_reason"] == "too junior"


def test_applied_creates_application_with_follow_up(conn, monkeypatch):
    monkeypatch.setattr(db, "now", lambda: "2026-03-01T09:00:00+00:00")
    job_id, _ = db.upsert_job(conn, make_job())
    db.set_status(conn, job_id, "applied", follow_up_days=7)
    app = db.get_application(conn, job_id)
    assert app["applied_at"] == "2026-03-01T09:00:00+00:00"
    assert app["follow_up_on"] == "2026-03-08"


def test_outcome_after_applied_is_recorded(conn):
    job_id, _ = db.upsert_job(conn, make_job())
    db.set_status(conn, job_id, "applied")
    db.set_status(conn, job_id, "interview")
    assert db.get_application(conn, job_id)["outcome"] == "interview"


def test_list_jobs_orders_by_score_and_limits(conn):
    ids = []
    for i, score in enumerate([50, 90, 70]):
        jid, _ = db.upsert_job(conn, make_job(dedupe_key=f"k{i}", title=f"T{i}"))
        db.set_status(conn, jid, "scored")
        conn.execute("UPDATE jobs SET score=? WHERE id=?", (score, jid))
        ids.append(jid)
    rows = db.list_jobs(conn, "scored", limit=2)
    assert [r["score"] for r in rows] == [90, 70]


def test_missing_job_raises(conn):
    with pytest.raises(db.NotFound):
        db.set_status(conn, 999, "scored")
