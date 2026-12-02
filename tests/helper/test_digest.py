from jobflow.helper import app, store
from jobflow.helper.claude import FakeRunner
from jobflow.helper.tasks import digest

URL = "https://www.linkedin.com/jobs/view/4012345678/"
FOUND = {"found": True, "posting": "P", "digest": {"title": "Dev", "company": "Acme"}}


async def test_digest_calls_claude_once_then_serves_cache(ctx):
    ctx.runner = FakeRunner({"digest": [FOUND]})
    a = await digest.digest(ctx, URL, "page", [], None)
    b = await digest.digest(ctx, URL, "page", [], None)
    assert a["cached"] is False and b["cached"] is True and len(ctx.runner.calls) == 1
    assert a["key"] == b["key"] == "linkedin:4012345678"
    assert a["found"] is True and b["digest"]["title"] == "Dev"


async def test_digest_prompt_wraps_page_text_and_includes_hint(ctx):
    ctx.runner = FakeRunner({"digest": [FOUND]})
    await digest.digest(ctx, "https://www.linkedin.com/jobs/search/", "page text", [{"@type": "JobPosting"}],
                        "4012345678")
    task, prompt, schema = ctx.runner.calls[0]
    assert task == "digest"
    assert '<data name="page">' in prompt and "page text" in prompt
    assert '<data name="jsonld">' in prompt and "JobPosting" in prompt
    assert "4012345678" in prompt and "https://www.linkedin.com/jobs/search/" in prompt
    assert schema is digest.DIGEST_SCHEMA


async def test_digest_caps_text_at_60000(ctx):
    ctx.runner = FakeRunner({"digest": [FOUND]})
    await digest.digest(ctx, URL, "§" * 100_000, [], None)
    assert ctx.runner.calls[0][1].count("§") == 60_000


async def test_not_found_is_not_cached(ctx):
    nf = {"found": False, "posting": "", "digest": {}}
    ctx.runner = FakeRunner({"digest": [nf, nf]})
    a = await digest.digest(ctx, URL, "page", [], None)
    assert a["found"] is False and a["cached"] is False
    assert store.get_digest(ctx.conn, a["key"]) is None
    b = await digest.digest(ctx, URL, "page", [], None)
    assert b["cached"] is False and len(ctx.runner.calls) == 2


async def test_save_creates_saved_job_once(ctx):
    ctx.runner = FakeRunner({"digest": [FOUND]})
    r = await digest.digest(ctx, URL, "page", [], None)
    a = await app.dispatch(ctx, {"id": 1, "type": "save", "key": r["key"]})
    b = await app.dispatch(ctx, {"id": 2, "type": "save", "key": r["key"]})
    assert a["ok"] and a["result"]["job_id"] == b["result"]["job_id"]
    row = ctx.conn.execute("SELECT status FROM jobs WHERE id=?", (a["result"]["job_id"],)).fetchone()
    assert row["status"] == "saved"


async def test_save_without_cached_digest_is_bad_request(ctx):
    reply = await app.dispatch(ctx, {"id": 1, "type": "save", "key": "linkedin:1"})
    assert reply["ok"] is False and reply["code"] == "bad_request"
    reply = await app.dispatch(ctx, {"id": 2, "type": "save"})
    assert reply["ok"] is False and reply["code"] == "bad_request"


async def test_digest_handler_validates_and_returns(ctx):
    for msg in ({"type": "digest", "text": "t"}, {"type": "digest", "url": URL}):
        reply = await app.dispatch(ctx, {"id": 1, **msg})
        assert reply["ok"] is False and reply["code"] == "bad_request"
    ctx.runner = FakeRunner({"digest": [FOUND]})
    reply = await app.dispatch(ctx, {"id": 2, "type": "digest", "url": URL, "text": "t"})
    assert reply["ok"] and reply["result"]["found"] is True
