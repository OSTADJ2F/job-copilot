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
    text = "Apply for this job\nToronto, ON\nFrontend Developer · Data Engineer"
    assert store.link_job(conn, "https://acme.example.test/careers/apply", text, title="Careers at ACME CORP",
                          headings=["Backend  developer"]) == {
        "job_id": jid, "key": "k1", "title": "Backend Developer", "company": "Acme Corp"}
    # the title may be in the page title, a heading or the text; both must appear as whole words
    assert store.link_job(conn, "https://x.test/", "Backend Developer", title="Initech careers") is None
    assert store.link_job(conn, "https://x.test/", "hiring Backend Developers", title="Acme Corporation") is None


def test_link_job_company_must_be_in_the_url_the_page_title_or_a_heading(conn):
    _job(conn, "linkedin:1", "LinkedIn", "Software Engineer", "saved", url="https://www.linkedin.com/jobs/view/1/")
    # Stripe's Lever form names LinkedIn only in its form text ("LinkedIn URL"), which never counts
    assert store.link_job(conn, "https://jobs.lever.co/stripe/abc/apply", "Stripe\nSoftware Engineer\nLinkedIn URL",
                          title="Stripe - Software Engineer", headings=["Software Engineer"]) is None
    assert store.link_job(conn, "https://jobs.lever.co/stripe/abc/apply",          # the reviewer's probe, as sent
                          "Stripe\nSoftware Engineer\nSubmit your application\nLinkedIn URL\nGitHub URL") is None
    _job(conn, "k2", "Box", "Product Designer", "saved")
    assert store.link_job(conn, "https://jobs.ashbyhq.com/figma/1/application",
                          "Figma\nProduct Designer\nCheck this box if you want job alerts",
                          title="Product Designer @ Figma", headings=["Product Designer"]) is None
    # a Greenhouse board: the company in the URL path, the title in an h1
    jid = _job(conn, "k3", "Acme", "Backend Developer", "saved")
    assert store.link_job(conn, "https://job-boards.greenhouse.io/acme/jobs/123", "Apply for this job",
                          title="Job Application", headings=["Backend Developer"])["job_id"] == jid
    # a URL slug joining or hyphenating the company's words counts too
    jid4 = _job(conn, "k4", "Blue Origin", "Systems Engineer", "saved")
    for url in ("https://boards.greenhouse.io/blueorigin/jobs/9", "https://careers.blue-origin.com/jobs/9/apply"):
        assert store.link_job(conn, url, "", headings=["Systems Engineer"])["job_id"] == jid4, url


def test_link_job_never_takes_a_board_or_ats_name_for_the_company(conn):
    _job(conn, "linkedin:1", "LinkedIn", "Software Engineer", "saved", url="https://www.linkedin.com/jobs/view/1/")
    _job(conn, "gh:1", "Greenhouse", "Product Manager", "saved")
    _job(conn, "lv:1", "Lever", "Account Executive", "saved")
    _job(conn, "in:1", "Indeed", "Data Analyst", "saved")
    # the board's host and its title suffix name the board, not the employer
    assert store.link_job(conn, "https://www.linkedin.com/jobs/view/2/", "Stripe\nSoftware Engineer\nContact info",
                          title="Software Engineer | Stripe | LinkedIn", headings=["Software Engineer", "Apply to Stripe"]) is None
    assert store.link_job(conn, "https://job-boards.greenhouse.io/acme/jobs/5", "Apply for this job",
                          title="Job Application for Product Manager at Acme - Greenhouse", headings=["Product Manager"]) is None
    assert store.link_job(conn, "https://jobs.lever.co/stripe/abc/apply", "", title="Stripe - Account Executive",
                          headings=["Account Executive"]) is None
    assert store.link_job(conn, "https://smartapply.indeed.com/beta/indeedapply/form/1", "", title="Data Analyst - Indeed",
                          headings=["Data Analyst"]) is None
    # on such hosts the path still names the employer
    jid = _job(conn, "k5", "Acme", "Product Manager", "saved")
    assert store.link_job(conn, "https://job-boards.greenhouse.io/acme/jobs/5", "Apply for this job",
                          title="Job Application for Product Manager - Greenhouse", headings=["Product Manager"])["job_id"] == jid
    # a company named like a board still links where the page names it outside a site suffix
    assert store.link_job(conn, "https://careers.example.test/jobs/7", "", title="Lever - Account Executive",
                          headings=["Account Executive"])["key"] == "lv:1"


def test_link_job_prefers_the_url_then_the_longest_title_and_skips_placeholders(conn):
    _job(conn, "k1", "Acme", "Backend Developer", "saved")
    senior = _job(conn, "k2", "Acme", "Senior Backend Developer", "applying")
    heads = ["Senior Backend Developer — Acme"]                             # both titles appear in it
    assert store.link_job(conn, "https://x.test/apply", "", headings=heads)["job_id"] == senior
    # the posting's own URL wins (an application page drops /apply), whatever the page says
    lever = _job(conn, "k3", "Globex", "Platform Engineer", "saved", url="https://jobs.lever.co/globex/1234")
    assert store.link_job(conn, "https://jobs.lever.co/globex/1234/apply", "", headings=heads)["job_id"] == lever
    # a digest without a company or title saves "Unknown": that never matches
    _job(conn, "k4", "Unknown", "Unknown", "saved")
    assert store.link_job(conn, "https://x.test/", "Try again.", title="Unknown error", headings=["Unknown"]) is None


async def test_link_handler_returns_the_match_or_not_found(ctx):
    jid = _job(ctx.conn, "k1", "Acme Corp", "Backend Developer", "saved")
    r = await app.dispatch(ctx, {"id": 1, "type": "link", "url": "https://x.test/apply", "title": "Acme Corp careers",
                                 "headings": ["Backend Developer"], "text": "Apply"})
    assert r == {"id": 1, "ok": True, "result": {"found": True, "job_id": jid, "key": "k1",
                                                 "title": "Backend Developer", "company": "Acme Corp"}}
    r = await app.dispatch(ctx, {"id": 2, "type": "link", "url": "https://x.test/apply", "text": "Backend Developer at Acme Corp"})
    assert r["result"] == {"found": False}                                  # the company only in the page text
    assert ctx.runner.calls == []                                           # no Claude call
    for bad in ({"text": "x"}, {"url": "https://x.test/"}, {"url": "", "text": "x"}, {"url": "https://x.test/", "text": 5},
                {"url": "https://x.test/", "text": "x", "title": 3}, {"url": "https://x.test/", "text": "x", "headings": "h"},
                {"url": "https://x.test/", "text": "x", "headings": [1]}):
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
    assert reply["result"] == {"job_id": jid, "title": "Dev", "company": "Acme", "status": "applying"}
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
    assert r["result"] == {"job_id": jid, "title": "Backend Developer", "company": "Acme", "status": "applying"}
    assert db.get_job(ctx.conn, jid)["status"] == "applying"
    for bad in ({}, {"key": ""}, {"key": "linkedin:404"}):
        reply = await app.dispatch(ctx, {"id": 2, "type": "start_application", **bad})
        assert reply["ok"] is False and reply["code"] == "bad_request", bad


async def test_start_application_without_prepare_starts_no_tailoring(ctx, monkeypatch):
    prepared = []

    async def fake_prepare(c, job_id):
        prepared.append(job_id)

    monkeypatch.setattr(documents, "prepare", fake_prepare)
    store.put_digest(ctx.conn, "linkedin:5", POSTING, {"title": "Dev", "company": "Acme"}, "The posting")
    reply = await app.dispatch(ctx, {"id": 1, "type": "start_application", "key": "linkedin:5", "prepare": False})
    jid = reply["result"]["job_id"]
    assert reply["result"]["status"] == "applying" and db.get_job(ctx.conn, jid)["status"] == "applying"
    assert prepared == [] and documents.active(ctx, jid) is None
    bad = await app.dispatch(ctx, {"id": 2, "type": "start_application", "key": "linkedin:5", "prepare": "no"})
    assert bad["ok"] is False and bad["code"] == "bad_request"


async def test_save_without_prepare(ctx, monkeypatch):
    prepared = []

    async def fake_prepare(c, job_id):
        prepared.append(job_id)

    monkeypatch.setattr(documents, "prepare", fake_prepare)
    store.put_digest(ctx.conn, "linkedin:5", POSTING, {"title": "Dev", "company": "Acme"}, "The posting")
    reply = await app.dispatch(ctx, {"id": 1, "type": "save", "key": "linkedin:5", "prepare": False})
    assert reply["ok"] and prepared == []
    reply = await app.dispatch(ctx, {"id": 2, "type": "save", "key": "linkedin:5"})
    assert prepared == [reply["result"]["job_id"]]                          # the default still prepares
