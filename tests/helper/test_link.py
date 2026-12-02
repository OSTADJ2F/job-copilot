"""Linking an application form to a job (store.link_job, the `link` handler) and starting the application."""
import pytest

from jobflow import db
from jobflow.helper import app, store
from jobflow.helper.tasks import documents

POSTING = "https://www.linkedin.com/jobs/view/5/"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "jobs.db")
    yield c
    c.close()


def _job(conn, key, company, title, status, url=None):
    jid, _ = db.upsert_job(conn, db.Job(dedupe_key=key, company=company, title=title, status=status,
                                        url=url, apply_url=url))
    return jid


def test_link_job_matches_saved_job_by_company_and_title(conn):
    jid = _job(conn, "k1", "Acme Corp", "Backend Developer", "saved")
    _job(conn, "k2", "Acme Corp", "Frontend Developer", "applied")        # applied already: never linked
    _job(conn, "k3", "Acme Corp", "Data Engineer", "new")                 # never saved
    text = "Apply for this job\nBackend  developer at ACME CORP\nToronto, ON\nFrontend Developer · Data Engineer"
    assert store.link_job(conn, "https://acme.example.test/careers/apply", text) == {
        "job_id": jid, "key": "k1", "title": "Backend Developer", "company": "Acme Corp"}
    # both must appear, as whole words
    assert store.link_job(conn, "https://x.test/", "Backend Developer at Initech") is None
    assert store.link_job(conn, "https://x.test/", "Acme Corporation is hiring Backend Developers") is None


def test_link_job_prefers_the_url_then_the_longest_title_and_skips_placeholders(conn):
    _job(conn, "k1", "Acme", "Backend Developer", "saved")
    senior = _job(conn, "k2", "Acme", "Senior Backend Developer", "applying")
    text = "Senior Backend Developer — Acme"                               # both titles appear in it
    assert store.link_job(conn, "https://x.test/apply", text)["job_id"] == senior
    # the posting's own URL wins (an application page drops /apply), whatever the text says
    lever = _job(conn, "k3", "Globex", "Platform Engineer", "saved", url="https://jobs.lever.co/globex/1234")
    assert store.link_job(conn, "https://jobs.lever.co/globex/1234/apply", text)["job_id"] == lever
    # a digest without a company or title saves "Unknown": that never matches page text
    _job(conn, "k4", "Unknown", "Unknown", "saved")
    assert store.link_job(conn, "https://x.test/", "Unknown error. Try again.") is None


async def test_link_handler_returns_the_match_or_not_found(ctx):
    jid = _job(ctx.conn, "k1", "Acme Corp", "Backend Developer", "saved")
    r = await app.dispatch(ctx, {"id": 1, "type": "link", "url": "https://x.test/apply",
                                 "text": "Backend Developer — Acme Corp"})
    assert r == {"id": 1, "ok": True, "result": {"found": True, "job_id": jid, "key": "k1",
                                                 "title": "Backend Developer", "company": "Acme Corp"}}
    r = await app.dispatch(ctx, {"id": 2, "type": "link", "url": "https://x.test/apply", "text": "Nothing here"})
    assert r["result"] == {"found": False}
    assert ctx.runner.calls == []                                           # no Claude call
    for bad in ({"text": "x"}, {"url": "https://x.test/"}, {"url": "", "text": "x"}, {"url": "https://x.test/", "text": 5}):
        reply = await app.dispatch(ctx, {"id": 3, "type": "link", **bad})
        assert reply["ok"] is False and reply["code"] == "bad_request", bad


async def test_start_application_calls_prepare(ctx, monkeypatch):
    prepared = []

    async def fake_prepare(c, job_id):
        prepared.append(job_id)

    monkeypatch.setattr(documents, "prepare", fake_prepare)
    store.put_digest(ctx.conn, "linkedin:5", POSTING, {"title": "Dev", "company": "Acme"}, "The posting")
    reply = await app.dispatch(ctx, {"id": 1, "type": "start_application", "key": "linkedin:5"})
    assert reply["ok"], reply
    jid = reply["result"]["job_id"]
    assert reply["result"] == {"job_id": jid, "title": "Dev", "company": "Acme"}
    assert prepared == [jid] and db.get_job(ctx.conn, jid)["status"] == "applying"


async def test_start_application_moves_saved_to_applying(ctx):
    store.put_digest(ctx.conn, "linkedin:5", POSTING, {"title": "Dev", "company": "Acme"}, "The posting")
    saved = await app.dispatch(ctx, {"id": 1, "type": "save", "key": "linkedin:5"})
    assert db.get_job(ctx.conn, saved["result"]["job_id"])["status"] == "saved"
    started = await app.dispatch(ctx, {"id": 2, "type": "start_application", "key": "linkedin:5"})
    again = await app.dispatch(ctx, {"id": 3, "type": "start_application", "key": "linkedin:5"})
    jid = saved["result"]["job_id"]
    assert started["result"]["job_id"] == again["result"]["job_id"] == jid
    assert db.get_job(ctx.conn, jid)["status"] == "applying"
    assert [e["to_status"] for e in db.events_for(ctx.conn, jid)] == ["saved", "applying"]


async def test_start_application_on_a_linked_tracker_job_and_bad_keys(ctx):
    # a job the search pipeline saved has no digest, only its dedupe key (what `link` returns)
    jid = _job(ctx.conn, "acme|backend developer|toronto", "Acme", "Backend Developer", "saved")
    r = await app.dispatch(ctx, {"id": 1, "type": "start_application", "key": "acme|backend developer|toronto"})
    assert r["result"] == {"job_id": jid, "title": "Backend Developer", "company": "Acme"}
    assert db.get_job(ctx.conn, jid)["status"] == "applying"
    for bad in ({}, {"key": ""}, {"key": "linkedin:404"}):
        reply = await app.dispatch(ctx, {"id": 2, "type": "start_application", **bad})
        assert reply["ok"] is False and reply["code"] == "bad_request", bad
