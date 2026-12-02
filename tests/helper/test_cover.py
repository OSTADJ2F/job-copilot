"""The cover_letter handler: text and file delivery, the user's own edit, reuse, regenerate, one generation at a time,
and the errors. Every render is faked (fake_render); no test starts Word."""
import asyncio
import base64

import pytest

from jobflow.helper import app, store, tasks  # noqa: F401  (tasks registers the handlers)
from jobflow.helper.claude import FakeRunner, UsageLimitError
from jobflow.resume import render
from tests.helper.conftest import ctx, ctx_job, events  # noqa: F401  (fixtures)
from tests.resume.conftest import fake_render  # noqa: F401  (fixture)

LETTER = "Dear Hiring Team,\n\nAcme needs a backend developer who knows Python.\n\nI would be glad to talk."
OTHER = "Dear Acme,\n\nI build payments software in Python."
NO_FLAGS = {"unsupported": []}


def fake(*letters: str) -> FakeRunner:
    return FakeRunner({"cover": [{"text": t} for t in letters], "factcheck": [NO_FLAGS] * len(letters)}, validate=True)


async def ask(c, **msg):
    return await app.dispatch(c, {"id": 1, "type": "cover_letter", "job_id": c.job_id, "mode": "text", **msg})


def n_calls(c, task="cover") -> int:
    return sum(1 for t, _, _ in c.runner.calls if t == task)


def failed(reply: dict, code: str) -> str:
    assert reply["ok"] is False and reply["code"] == code, reply
    return reply["error"]


async def test_text_mode_writes_and_returns_the_letter(ctx_job):
    ctx_job.runner = fake(LETTER)
    reply = await ask(ctx_job)
    assert reply == {"id": 1, "ok": True, "result": {"text": LETTER, "words": len(LETTER.split())}}
    folder = store.job_folder(ctx_job.conn, ctx_job.job_id)
    assert (folder / "cover-letter.md").read_text(encoding="utf-8") == LETTER
    assert not (folder / "cover-letter.pdf").exists()                      # text mode renders nothing


async def test_an_existing_letter_is_reused_without_calling_claude(ctx_job):
    ctx_job.runner = fake(LETTER)
    await ask(ctx_job)
    again = await ask(ctx_job)
    assert again["result"]["text"] == LETTER and n_calls(ctx_job) == 1


async def test_regenerate_writes_a_new_one(ctx_job):
    ctx_job.runner = fake(LETTER, OTHER)
    await ask(ctx_job)
    reply = await ask(ctx_job, regenerate=True)
    assert reply["result"]["text"] == OTHER and n_calls(ctx_job) == 2
    assert (await ask(ctx_job))["result"]["text"] == OTHER                 # and that one is kept


async def test_the_users_edit_is_saved_without_claude(ctx_job):
    ctx_job.runner = fake()
    reply = await ask(ctx_job, text="  My own letter.\r\n\r\nSecond paragraph.  ")
    assert reply["result"] == {"text": "My own letter.\n\nSecond paragraph.", "words": 5}
    assert ctx_job.runner.calls == []
    assert (await ask(ctx_job))["result"]["text"] == "My own letter.\n\nSecond paragraph."


async def test_file_mode_renders_the_pdf_once_and_serves_it(ctx_job, fake_render):
    ctx_job.runner = fake(LETTER)
    reply = await ask(ctx_job, mode="file")
    assert reply["ok"] is True and reply["result"]["ready"] is True and reply["result"]["words"] == len(LETTER.split())
    assert len(fake_render.calls) == 1 and fake_render.on_main_thread == [False]   # off the event loop
    served = await app.dispatch(ctx_job, {"id": 2, "type": "file", "job_id": ctx_job.job_id, "which": "cover", "part": 0})
    r = served["result"]
    assert r["name"] == "Sam Rivera - Cover Letter.pdf" and base64.b64decode(r["b64"]).startswith(b"%PDF")
    await ask(ctx_job, mode="file")                                          # reused: no new render, no new call
    assert len(fake_render.calls) == 1 and n_calls(ctx_job) == 1


async def test_an_edit_in_file_mode_renders_again(ctx_job, fake_render):
    ctx_job.runner = fake(LETTER)
    await ask(ctx_job, mode="file")
    reply = await ask(ctx_job, mode="file", text="Edited letter.")
    assert reply["result"]["ready"] is True and len(fake_render.calls) == 2
    assert "Edited letter." in fake_render.texts[1] and n_calls(ctx_job) == 1


async def test_a_letter_written_in_text_mode_gets_its_pdf_in_file_mode(ctx_job, fake_render):
    ctx_job.runner = fake(LETTER)
    await ask(ctx_job)
    assert fake_render.calls == []
    await ask(ctx_job, mode="file")
    assert len(fake_render.calls) == 1 and n_calls(ctx_job) == 1


async def test_regenerate_in_file_mode_replaces_the_pdf(ctx_job, fake_render):
    ctx_job.runner = fake(LETTER, OTHER)
    await ask(ctx_job, mode="file")
    await ask(ctx_job, mode="file", regenerate=True)
    assert len(fake_render.calls) == 2 and "payments software" in fake_render.texts[1]


async def test_concurrent_requests_write_one_letter(ctx_job):
    ctx_job.runner = fake(LETTER, OTHER)
    first, second = await asyncio.gather(ask(ctx_job), ask(ctx_job, regenerate=True))
    assert first["result"] == second["result"] and n_calls(ctx_job) == 1


async def test_an_edit_waits_for_the_letter_being_written(ctx_job):
    ctx_job.runner = fake(LETTER)
    written, edited = await asyncio.gather(ask(ctx_job), ask(ctx_job, text="Mine."))
    assert written["result"]["text"] == LETTER and edited["result"]["text"] == "Mine."
    assert (await ask(ctx_job))["result"]["text"] == "Mine."              # the edit came last and stays


async def test_a_failed_run_can_be_asked_again(ctx_job):
    ctx_job.runner = FakeRunner({"cover": [UsageLimitError(reset_at="2026-12-02T15:00:00+00:00"), {"text": LETTER}],
                                 "factcheck": [NO_FLAGS]})
    reply = await ask(ctx_job)
    assert failed(reply, "usage_limit") and reply["reset_at"] == "2026-12-02T15:00:00+00:00"
    assert (await ask(ctx_job))["result"]["text"] == LETTER


async def test_unsupported_claims_are_reported_plainly(ctx_job):
    bad = {"unsupported": [{"block_id": "cover", "claim": "led forty people"}]}
    ctx_job.runner = FakeRunner({"cover": [{"text": LETTER}], "factcheck": [bad, bad], "cover_rewrite": [{"text": OTHER}]})
    reply = await ask(ctx_job)
    assert failed(reply, "cover_unsupported") == "couldn't write a cover letter without unsupported claims"
    assert not (store.job_folder(ctx_job.conn, ctx_job.job_id) / "cover-letter.md").exists()


async def test_a_render_failure_is_render_failed(ctx_job, monkeypatch):
    def boom(docx, pdf, *a, **k):
        raise render.RenderError("no Word and no LibreOffice")

    monkeypatch.setattr(render, "render_pdf", boom)
    ctx_job.runner = fake(LETTER)
    assert "no Word and no LibreOffice" in failed(await ask(ctx_job, mode="file"), "render_failed")
    assert (await ask(ctx_job))["result"]["text"] == LETTER                  # the text itself was kept


@pytest.mark.parametrize("msg", [{"mode": "pdf"}, {"mode": None}, {"regenerate": "yes"}, {"text": ""}, {"text": 5},
                                 {"text": "x" * 20_001}, {"job_id": 999}, {"job_id": "1"}])
async def test_bad_requests(ctx_job, msg):
    ctx_job.runner = fake(LETTER)
    assert failed(await ask(ctx_job, **msg), "bad_request")
