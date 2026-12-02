"""Tailoring: the code checks, the pipeline (fact-check, page-count guard) and the prepare, resume_diff and
resume_revert handlers. Every render is faked (the fake_render fixture); no test starts Word."""
import asyncio
import json
from pathlib import Path

import pytest
from docx import Document

from jobflow.helper import app, store
from jobflow.helper.claude import ClaudeTaskError, FakeRunner, UsageLimitError
from jobflow.helper.tasks import documents
from jobflow.resume import resume_map, tailor
from jobflow.resume.blocks import extract_blocks, file_sha256, plain_text
from jobflow.resume.tailor import StaleMapError, check_edits, check_reorders
from jobflow.resume.tailor_checks import numbers
from tests.helper.conftest import ctx, ctx_job, events  # noqa: F401  (fixtures for the handler tests)
from tests.resume.conftest import fixture_map, save_current_map

SUMMARY = "Backend developer with five years of Python and PostgreSQL."
PAYMENTS = "Built a payments API serving two million requests a day."
MIGRATION = "Led the migration from MySQL to PostgreSQL."
DEPLOY = "Cut deploy time from an hour to ten minutes."
LEDGER = "Wrote the ledger core in Go."

MAP = {"sha256": "0" * 64, "blocks": {
    "p0.r0-0": {"editable": False, "role": "locked", "text": "Sam Rivera"},
    "p2.r0-0": {"editable": True, "role": "summary", "text": SUMMARY},
    "p6.r0-0": {"editable": True, "role": "bullet", "text": MIGRATION},
    "p7.r0-0": {"editable": True, "role": "bullet", "text": DEPLOY},
    "p9.r0-0": {"editable": True, "role": "bullet", "text": LEDGER},
}}
ORIGINAL = "\n".join(["Sam Rivera", SUMMARY, "Acme Payments", "2019 – 2024", MIGRATION, DEPLOY, LEDGER])
PROFILE = "identity:\n  first_name: Sam\nskills:\n  core: [Python, PostgreSQL, Kubernetes]\n"
NO_FLAGS = {"unsupported": []}


def edit(block_id: str, new_text: str, reason: str = "matches the posting") -> dict:
    return {"block_id": block_id, "new_text": new_text, "reason": reason}


def ids(items: list[dict]) -> list[str]:
    return [e["block_id"] for e in items]


def grow(text: str, n: int) -> str:
    """`text` made `n` characters longer (n > 0) or shorter (n < 0), with no digits added."""
    return text[:-1] + "y" * n + "." if n >= 0 else text[:n - 1] + "."


# ---- check_edits -----------------------------------------------------------------------------------------

POSTGRES = "Led the migration from MySQL to Postgres."              # -2 characters


def test_check_drops_locked_block_edit():
    kept, dropped = check_edits(MAP, [edit("p0.r0-0", "Samuel Rivera"), edit("p99.r0-0", "Anything."),
                                      edit("p6.r0-0", POSTGRES)], PROFILE, ORIGINAL)
    assert kept == [edit("p6.r0-0", POSTGRES)]
    assert dropped == [{"block_id": "p0.r0-0", "why": "the block is locked"},
                       {"block_id": "p99.r0-0", "why": "not a block of the résumé"}]


def test_check_drops_unchanged_duplicate_and_malformed_edits():
    second = POSTGRES
    kept, dropped = check_edits(MAP, [edit("p7.r0-0", DEPLOY), edit("p6.r0-0", second),
                                      edit("p6.r0-0", "Led a migration from MySQL to Postgres."),
                                      {"block_id": "p9.r0-0"}, "not an edit"], PROFILE, ORIGINAL)
    assert ids(kept) == ["p6.r0-0"] and kept[0]["new_text"] == second
    assert [d["why"] for d in dropped] == ["unchanged", "a second edit of the same block", "malformed edit",
                                          "malformed edit"]


def test_check_drops_new_number():
    latency = "Cut deploy latency by 40% with faster builds."    # 40 is in neither source
    ten = "Cut deploy time from an hour to 10 minutes."            # the résumé says "ten", not 10
    kept, dropped = check_edits(MAP, [edit("p7.r0-0", latency)], PROFILE, ORIGINAL)
    assert kept == [] and dropped == [{"block_id": "p7.r0-0", "why": "new number: 40%"}]
    assert check_edits(MAP, [edit("p7.r0-0", ten)], PROFILE, ORIGINAL)[1] == [
        {"block_id": "p7.r0-0", "why": "new number: 10"}]
    for source in ("cut build latency by 40%", "cut build latency by 40 percent"):
        kept, _ = check_edits(MAP, [edit("p7.r0-0", latency)], PROFILE + f"note: {source}\n", ORIGINAL)
        assert ids(kept) == ["p7.r0-0"], source
    kept, _ = check_edits(MAP, [edit("p7.r0-0", latency)], PROFILE + "team: 40 people\n", ORIGINAL)
    assert kept == []                                               # 40 does not support 40%
    kept, _ = check_edits(MAP, [edit("p7.r0-0", latency)], PROFILE, ORIGINAL + "\nCut build latency 40%.")
    assert ids(kept) == ["p7.r0-0"]                                 # the résumé is a source too


def test_numbers_normalize_thousands_separators_and_percent():
    assert numbers("1,000 users, 40 percent, 3.5x, 12 %, 2,5 and 7 per cent") == {
        "1000", "40%", "3.5", "12%", "2,5", "7%"}


def test_check_drops_over_15_percent_length_change():
    shorter, much_shorter = "Led the move from MySQL to PostgreSQL.", "Moved MySQL to PostgreSQL."   # -5, -17
    longer, much_longer = MIGRATION[:-1] + " fully.", MIGRATION[:-1] + " quickly."                  # +6, +8
    for text, why in ((shorter, None), (much_shorter, "length changed by 40% (limit 15%)"),
                      (longer, None), (much_longer, "length changed by 19% (limit 15%)")):
        # On its own, a change over 10% would also break the total; a summary edit the other way offsets it.
        offset = edit("p2.r0-0", grow(SUMMARY, 4 if len(text) < len(MIGRATION) else -4))
        kept, dropped = check_edits(MAP, [edit("p6.r0-0", text), offset], PROFILE, ORIGINAL)
        assert ids(kept) == (["p2.r0-0"] if why else ["p6.r0-0", "p2.r0-0"]), text
        assert dropped == ([{"block_id": "p6.r0-0", "why": why}] if why else []), text


def test_check_one_edit_is_held_to_the_10_percent_total():
    kept, dropped = check_edits(MAP, [edit("p6.r0-0", "Led the move from MySQL to PostgreSQL.")], PROFILE, ORIGINAL)
    assert kept == [] and dropped == [{"block_id": "p6.r0-0", "why": "the total length change was over 10%"}]


def test_check_drops_edit_whose_separators_differ():
    line = "Languages:\tPython, SQL, Bash and Go\nTools: Docker, Git, GitHub Actions"
    m = {"sha256": "", "blocks": {"p3.r0-1": {"editable": True, "role": "skills_value", "text": line}}}
    good = line.replace("SQL", "PostgreSQL")
    assert ids(check_edits(m, [edit("p3.r0-1", good)], "", "")[0]) == ["p3.r0-1"]
    for bad in (line.replace("\t", " "), line.replace("\n", " "), line.replace(" and", "\tand")):
        kept, dropped = check_edits(m, [edit("p3.r0-1", bad)], "", "")
        assert kept == [] and dropped == [{"block_id": "p3.r0-1", "why": "separators differ"}]
    kept, dropped = check_edits(m, [edit("p3.r0-1", line.replace("Go", "G\x0bo"))], "", "")
    assert dropped == [{"block_id": "p3.r0-1", "why": "control characters"}]


def hundred(n: int) -> str:
    return ("word " * n)[:-1] + "."


def test_check_trims_total_to_10_percent():
    m = {"sha256": "", "blocks": {i: {"editable": True, "role": "bullet", "text": hundred(20)} for i in "abc"}}
    assert len(hundred(20)) == 100
    edits = [edit("a", grow(hundred(20), 14)), edit("b", grow(hundred(20), 13)), edit("c", grow(hundred(20), 4))]
    kept, dropped = check_edits(m, edits, "", "")                  # +31 of 300 chars: over 10%
    assert ids(kept) == ["b", "c"]                                 # +17 of 200: within
    assert dropped == [{"block_id": "a", "why": "the total length change was over 10%"}]


def test_check_total_trim_keeps_edits_that_offset_growth():
    """The total is the net change: the largest edit that adds to the excess goes first, never one that offsets it."""
    blocks = {f"g{i}": {"editable": True, "role": "bullet", "text": hundred(20)} for i in range(7)}
    blocks["s"] = {"editable": True, "role": "bullet", "text": hundred(24)}              # 120 chars
    m = {"sha256": "", "blocks": blocks}
    edits = [edit(f"g{i}", grow(hundred(20), 15)) for i in range(7)] + [edit("s", grow(hundred(24), -18))]
    kept, dropped = check_edits(m, edits, "", "")                  # +105 - 18 = +87 of 820: over 10%
    assert dropped == [{"block_id": "g0", "why": "the total length change was over 10%"}]
    assert "s" in ids(kept) and len(kept) == 7                     # +72 of 720: exactly 10%


# ---- reorders and the effective map ---------------------------------------------------------------------

def test_check_reorders_keeps_bullets_of_one_list(docx):
    eff = tailor.effective_map(fixture_map(docx), extract_blocks(docx))
    kept, dropped = check_reorders(eff, [["p7.r0-0", "p5.r0-0"], ["p10.r0-0", "p5.r0-0"], ["p3.r0-0", "p4.r0-0"],
                                         ["p6.r0-0", "p6.r0-0"], ["p7.r0-0", "p6.r0-0"], ["p5.r0-0", "p99.r0-0"],
                                         ["p9.r0-0", "p10.r0-0"]])
    assert kept == [["p7.r0-0", "p5.r0-0"]]                        # p9, p10 in their own order is no move
    assert dropped == [
        {"block_id": "p10.r0-0,p5.r0-0", "why": "a reorder may only move bullets of one list"},
        {"block_id": "p3.r0-0,p4.r0-0", "why": "a reorder moves a locked block"},
        {"block_id": "p6.r0-0,p6.r0-0", "why": "a reorder names a bullet twice"},
        {"block_id": "p7.r0-0,p6.r0-0", "why": "a bullet is in two reorders"},
        {"block_id": "p5.r0-0,p99.r0-0", "why": "a reorder names an unknown block"}]


def test_map_entry_whose_text_differs_from_the_resume_is_locked(docx):
    m = fixture_map(docx)
    m["blocks"]["p6.r0-0"]["text"] = "Some other text."
    eff = tailor.effective_map(m, extract_blocks(docx))
    assert eff["blocks"]["p6.r0-0"]["editable"] is False and eff["blocks"]["p7.r0-0"]["editable"] is True
    assert eff["blocks"]["p7.r0-0"]["list"] == "1@p5" and eff["blocks"]["p2.r0-0"]["list"] is None


# ---- the pipeline ---------------------------------------------------------------------------------------

def job_folder(home: Path, job_id: int) -> Path:
    (found,) = (home / "applications").glob(f"{job_id:04d}-*")
    return found


def state_of(folder: Path) -> dict:
    return json.loads((folder / "tailor.json").read_text(encoding="utf-8"))


def add_paragraph(master: Path) -> None:
    doc = Document(str(master))
    doc.add_paragraph("Added later.")
    doc.save(master)


async def test_tailor_refuses_stale_map(home_with_resume):
    home, job_id = home_with_resume
    add_paragraph(home / "data" / "resumes" / "resume.docx")
    with pytest.raises(StaleMapError):
        await tailor.tailor(FakeRunner({}), home, job_id)
    state = state_of(job_folder(home, job_id))
    assert state["state"] == "failed" and state["code"] == "stale_map"
    assert state["error"] == "run `jf resume-map` to confirm which parts of your résumé can change"


async def test_tailor_refuses_missing_or_corrupt_map(home_with_resume):
    home, job_id = home_with_resume
    path = resume_map.map_path(home)
    path.unlink()
    with pytest.raises(StaleMapError):
        await tailor.tailor(FakeRunner({}), home, job_id)
    assert state_of(job_folder(home, job_id))["code"] == "stale_map"
    path.write_text("blocks: [", encoding="utf-8")
    with pytest.raises(StaleMapError, match="--rebuild"):
        await tailor.tailor(FakeRunner({}), home, job_id)


async def test_tailor_drops_factcheck_flags_and_writes_ready(home_with_resume, fake_render):
    home, job_id = home_with_resume
    master = home / "data" / "resumes" / "resume.docx"
    before = file_sha256(master)
    new6 = "Led the data migration from MySQL to PostgreSQL."
    runner = FakeRunner({
        "tailor": [{"edits": [edit("p6.r0-0", new6, "the posting asks for data migrations"),
                              edit("p9.r0-0", "Wrote the ledger API in Go."), edit("p4.r0-0", "2019 – now")],
                    "reorders": [["p7.r0-0", "p5.r0-0", "p6.r0-0"], ["p10.r0-0", "p5.r0-0"]]}],
        "factcheck": [{"unsupported": [{"block_id": "p9.r0-0", "claim": "ledger API"},
                                       {"block_id": "p0.r0-0", "claim": "ignored: not an edit"}]}],
    }, validate=True)
    record = await tailor.tailor(runner, home, job_id)
    folder = job_folder(home, job_id)
    assert record == state_of(folder)
    assert record["state"] == "ready" and record["pages"] == 1 and record["original_pages"] == 1
    assert record["edits"] == [{"block_id": "p6.r0-0", "old": MIGRATION, "new": new6,
                                "reason": "the posting asks for data migrations", "reverted": False}]
    assert record["reorders"] == [["p7.r0-0", "p5.r0-0", "p6.r0-0"]]
    assert record["dropped"] == [
        {"block_id": "p4.r0-0", "why": "the block is locked"},
        {"block_id": "p10.r0-0,p5.r0-0", "why": "a reorder may only move bullets of one list"},
        {"block_id": "p9.r0-0", "why": "fact-check: ledger API"}]
    assert record["docx"] == f"applications/{folder.name}/resume.docx"
    assert record["pdf"] == f"applications/{folder.name}/resume.pdf"
    assert record["resume_sha256"] == before and record["started"] <= record["finished"]
    lines = plain_text(folder / "resume.docx").split("\n")
    assert lines.index(DEPLOY) < lines.index(PAYMENTS) < lines.index(new6) and LEDGER in lines
    assert MIGRATION not in lines
    assert (folder / "resume.pdf").exists() and file_sha256(master) == before
    assert len(fake_render.calls) == 1 and fake_render.calls[0][1] == folder / "resume.pdf"   # pages cached
    assert fake_render.on_main_thread == [False]
    assert not list(folder.glob(".*"))                             # no temporary files left


async def test_tailor_prompts_wrap_their_inputs_as_data(home_with_resume, fake_render):
    home, job_id = home_with_resume
    new6 = POSTGRES
    runner = FakeRunner({"tailor": [{"edits": [edit("p6.r0-0", new6)], "reorders": []}], "factcheck": [NO_FLAGS]})
    await tailor.tailor(runner, home, job_id)
    (task, prompt, schema), (fact_task, fact_prompt, fact_schema) = runner.calls
    assert task == "tailor" and schema is tailor.TAILOR_SCHEMA
    for name in ("posting", "digest", "blocks", "profile", "resume"):
        assert f'<data name="{name}">' in prompt, name
    assert "Kubernetes required" in prompt and '"stack"' in prompt and "first_name: Sam" in prompt
    assert '"id": "p6.r0-0", "role": "bullet", "text": "' + MIGRATION + '", "list": "1@p5"' in prompt
    assert '"id": "p11.r1-1", "role": "skills_value"' in prompt and '"id": "p0.r0-0"' not in prompt
    assert fact_task == "factcheck" and fact_schema is tailor.FACTCHECK_SCHEMA
    assert '<data name="posting">' not in fact_prompt and "Kubernetes required" not in fact_prompt
    assert MIGRATION in fact_prompt and new6 in fact_prompt and '<data name="profile">' in fact_prompt


async def test_tailor_without_edits_skips_the_factcheck(home_with_resume, fake_render):
    home, job_id = home_with_resume
    runner = FakeRunner({"tailor": [{"edits": [], "reorders": []}]})
    record = await tailor.tailor(runner, home, job_id)
    assert [c[0] for c in runner.calls] == ["tailor"]
    assert record["state"] == "ready" and record["edits"] == [] and record["pages"] == 1
    assert plain_text(job_folder(home, job_id) / "resume.docx") == plain_text(home / "data/resumes/resume.docx")


async def test_tailor_shrinks_when_pages_grow(home_with_resume, fake_render):
    home, job_id = home_with_resume
    new2 = "Backend developer with five years of Python and PostgreSQL work."                 # +5
    new6, short6 = "Led the data migration from MySQL to PostgreSQL.", "Led the data move from MySQL to PostgreSQL."
    fake_render.pages = [2, 1]
    runner = FakeRunner({
        "tailor": [{"edits": [edit("p2.r0-0", new2), edit("p6.r0-0", new6)], "reorders": []}],
        "factcheck": [NO_FLAGS, NO_FLAGS],
        "tailor_shorten": [{"edits": [edit("p6.r0-0", short6), edit("p2.r0-0", new2[:-1] + " too.")],
                            "reorders": [["p7.r0-0", "p5.r0-0"]]}],
    }, validate=True)
    record = await tailor.tailor(runner, home, job_id)
    assert [c[0] for c in runner.calls] == ["tailor", "factcheck", "tailor_shorten", "factcheck"]
    shorten_prompt, recheck = runner.calls[2][1], runner.calls[3][1]
    assert new6 in shorten_prompt and MIGRATION in shorten_prompt and runner.calls[2][2] is tailor.TAILOR_SCHEMA
    assert short6 in recheck and new2 not in recheck                # only the shortened edit is re-checked
    assert [(e["block_id"], e["new"]) for e in record["edits"]] == [("p2.r0-0", new2), ("p6.r0-0", short6)]
    assert record["reorders"] == [] and record["pages"] == 1 and len(fake_render.calls) == 2
    assert short6 in plain_text(job_folder(home, job_id) / "resume.docx")


@pytest.mark.parametrize("shorten_reply", [{"edits": [], "reorders": []}, ClaudeTaskError("tailor_shorten: bad")])
async def test_tailor_drops_the_edits_that_add_most_until_it_fits(home_with_resume, fake_render, shorten_reply):
    home, job_id = home_with_resume
    edits = [edit("p2.r0-0", "Backend developer, five years of Python and PostgreSQL."),          # -4
             edit("p6.r0-0", "Led the data migration from MySQL to PostgreSQL."),                # +5
             edit("p7.r0-0", "Cut deploy time from one hour to ten minutes."),                   # +1
             edit("p5.r0-0", "Built a payments API that served two million requests a day.")]    # +4
    fake_render.pages = [2, 2, 1]
    runner = FakeRunner({"tailor": [{"edits": edits, "reorders": []}], "factcheck": [NO_FLAGS],
                         "tailor_shorten": [shorten_reply]})
    record = await tailor.tailor(runner, home, job_id)
    assert [c[0] for c in runner.calls] == ["tailor", "factcheck", "tailor_shorten"]
    assert ids(record["edits"]) == ["p2.r0-0", "p7.r0-0"]
    assert record["dropped"] == [{"block_id": "p6.r0-0", "why": "dropped to keep the page count"},
                                 {"block_id": "p5.r0-0", "why": "dropped to keep the page count"}]
    assert record["pages"] == 1 and len(fake_render.calls) == 3
    assert "Led the data migration" in fake_render.texts[0] and "Led the data migration" not in fake_render.texts[1]
    assert "that served" in fake_render.texts[1] and "that served" not in fake_render.texts[2]


async def test_tailor_drops_reorders_last_when_still_too_long(home_with_resume, fake_render):
    home, job_id = home_with_resume
    fake_render.pages = [2, 1]
    runner = FakeRunner({"tailor": [{"edits": [], "reorders": [["p7.r0-0", "p5.r0-0"]]}]})
    record = await tailor.tailor(runner, home, job_id)
    assert [c[0] for c in runner.calls] == ["tailor"]               # nothing to shorten or fact-check
    assert record["reorders"] == [] and record["pages"] == 1
    assert record["dropped"] == [{"block_id": "p7.r0-0,p5.r0-0", "why": "dropped to keep the page count"}]


async def test_original_pages_rendered_once_and_cached(home_with_resume, fake_render):
    home, job_id = home_with_resume
    save_current_map(home, pages=None)
    fake_render.pages = [2, 2]                                      # the original, then the tailored copy
    runner = FakeRunner({"tailor": [{"edits": [], "reorders": []}] * 2})
    record = await tailor.tailor(runner, home, job_id)
    master = home / "data" / "resumes" / "resume.docx"
    assert fake_render.calls[0][0] == master and record["original_pages"] == 2 and record["pages"] == 2
    cached = resume_map.load_map(home)
    assert cached["pages"] == 2 and resume_map.get_pages(cached) == 2 and resume_map.is_current(cached, master)
    await tailor.tailor(runner, home, job_id)
    assert len(fake_render.calls) == 3                              # the original is not rendered again


def test_set_pages_leaves_a_rebuilt_map_alone(home_with_resume):
    home, _ = home_with_resume
    resume_map.set_pages(home, "f" * 64, 5)
    assert resume_map.load_map(home)["pages"] == 1
    resume_map.set_pages(home, resume_map.load_map(home)["sha256"], 3)
    assert resume_map.get_pages(resume_map.load_map(home)) == 3
    assert resume_map.get_pages({"pages": True}) is None and resume_map.get_pages({}) is None


async def test_tailor_usage_limit_writes_failed_with_reset_time(home_with_resume):
    home, job_id = home_with_resume
    runner = FakeRunner({"tailor": [UsageLimitError(reset_at="2026-12-02T15:00:00+00:00")]})
    with pytest.raises(UsageLimitError):
        await tailor.tailor(runner, home, job_id)
    state = state_of(job_folder(home, job_id))
    assert {k: state[k] for k in ("state", "code", "reset_at", "error")} == {
        "state": "failed", "code": "usage_limit", "reset_at": "2026-12-02T15:00:00+00:00",
        "error": "Claude usage limit reached"}


def test_master_resume_follows_the_profile_default(home_with_resume):
    home, _ = home_with_resume
    data = home / "data"
    assert resume_map.master_resume(home) == data / "resumes" / "resume.docx"   # the template names a .pdf
    profile = (data / "profile.yaml").read_text(encoding="utf-8")
    (data / "profile.yaml").write_text(profile.replace("resumes/resume.pdf", "resumes/mine.docx"), encoding="utf-8")
    assert resume_map.master_resume(home) == data / "resumes" / "mine.docx"


# ---- handlers -------------------------------------------------------------------------------------------

TWO_EDITS = {"edits": [edit("p2.r0-0", "Backend developer with five years of Python and PostgreSQL work."),
                       edit("p6.r0-0", "Led the data migration from MySQL to PostgreSQL.")], "reorders": []}


class GatedRunner(FakeRunner):
    """A FakeRunner whose calls wait until `gate` is set."""

    def __init__(self, responses: dict):
        super().__init__(responses)
        self.gate = asyncio.Event()

    async def run(self, task: str, prompt: str, schema: dict) -> dict:
        await self.gate.wait()
        return await super().run(task, prompt, schema)


def status(job_id: int, state: str, changes: int = 0, **extra) -> dict:
    return {"event": "resume_status", "job_id": job_id, "state": state, "changes": changes, **extra}


async def prepared(c, job_id: int) -> dict:
    """Run prepare for the job and wait for the background run."""
    reply = await app.dispatch(c, {"id": 1, "type": "prepare", "job_id": job_id})
    task = documents.active(c, job_id)
    if task is not None:
        await task
    return reply


async def test_prepare_is_not_started_twice(ctx_job, fake_render, events):
    save_current_map(ctx_job.home)
    jid = ctx_job.job_id
    ctx_job.runner = runner = GatedRunner({"tailor": [TWO_EDITS], "factcheck": [NO_FLAGS]})
    first = await app.dispatch(ctx_job, {"id": 1, "type": "prepare", "job_id": jid})
    second = await app.dispatch(ctx_job, {"id": 2, "type": "prepare", "job_id": jid})
    assert first == {"id": 1, "ok": True, "result": {"state": "running"}}
    assert second == {"id": 2, "ok": True, "result": {"state": "running"}}
    folder = store.job_folder(ctx_job.conn, jid)
    assert state_of(folder)["state"] == "running"
    runner.gate.set()
    await documents.active(ctx_job, jid)
    assert [c[0] for c in runner.calls] == ["tailor", "factcheck"]
    assert events == [status(jid, "running"), status(jid, "ready", 2)]
    third = await app.dispatch(ctx_job, {"id": 3, "type": "prepare", "job_id": jid})
    assert third["result"] == {"state": "ready", "changes": 2}
    assert documents.active(ctx_job, jid) is None and len(events) == 2


async def test_prepare_restarts_a_stale_running_or_failed_state(ctx_job, fake_render, events):
    save_current_map(ctx_job.home)
    jid = ctx_job.job_id
    folder = store.job_folder(ctx_job.conn, jid)
    tailor.write_state(folder, {"state": "running", "started": "2026-12-01T00:00:00+00:00"})   # helper restarted
    ctx_job.runner = FakeRunner({"tailor": [ClaudeTaskError("tailor: bad reply"), TWO_EDITS],
                                 "factcheck": [NO_FLAGS]})
    await prepared(ctx_job, jid)
    assert events[-1] == status(jid, "failed", error="tailor: bad reply", code="claude_error")
    assert state_of(folder)["state"] == "failed"
    await prepared(ctx_job, jid)                                    # Retry
    assert events[-1] == status(jid, "ready", 2) and state_of(folder)["state"] == "ready"


async def test_prepare_reports_usage_limit_and_stale_map(ctx_job, fake_render, events):
    jid = ctx_job.job_id
    await prepared(ctx_job, jid)                                    # no résumé map yet
    assert events[-1] == status(jid, "failed", code="stale_map",
                                error="run `jf resume-map` to confirm which parts of your résumé can change")
    save_current_map(ctx_job.home)
    ctx_job.runner = FakeRunner({"tailor": [UsageLimitError(reset_at="2026-12-02T15:00:00+00:00")]})
    await prepared(ctx_job, jid)
    assert events[-1] == status(jid, "failed", error="Claude usage limit reached", code="usage_limit",
                                reset_at="2026-12-02T15:00:00+00:00")


async def test_prepare_restarts_when_the_master_changed(ctx_job, fake_render, events):
    save_current_map(ctx_job.home)
    jid = ctx_job.job_id
    ctx_job.runner = FakeRunner({"tailor": [TWO_EDITS], "factcheck": [NO_FLAGS]})
    await prepared(ctx_job, jid)
    assert events[-1]["state"] == "ready"
    add_paragraph(ctx_job.home / "data" / "resumes" / "resume.docx")
    await prepared(ctx_job, jid)                                    # not ready for this master: runs again
    assert events[-2:] == [status(jid, "running"), status(jid, "failed", code="stale_map", error=events[-1]["error"])]


async def test_revert_rerenders_without_that_edit(ctx_job, fake_render, events):
    save_current_map(ctx_job.home)
    jid = ctx_job.job_id
    ctx_job.runner = FakeRunner({"tailor": [TWO_EDITS], "factcheck": [NO_FLAGS]})
    await prepared(ctx_job, jid)
    folder = store.job_folder(ctx_job.conn, jid)
    renders = len(fake_render.calls)
    reply = await app.dispatch(ctx_job, {"id": 5, "type": "resume_revert", "job_id": jid, "block_id": "p6.r0-0"})
    assert reply["ok"] is True and reply["result"]["changes"] == 1 and reply["result"]["state"] == "ready"
    state = state_of(folder)
    assert [(e["block_id"], e["reverted"]) for e in state["edits"]] == [("p2.r0-0", False), ("p6.r0-0", True)]
    text = plain_text(folder / "resume.docx")
    assert MIGRATION in text and "Python and PostgreSQL work." in text
    assert len(fake_render.calls) == renders + 1 and MIGRATION in fake_render.texts[-1]
    assert fake_render.on_main_thread[-1] is False
    assert events[-1] == status(jid, "ready", 1)
    diff = await app.dispatch(ctx_job, {"id": 6, "type": "resume_diff", "job_id": jid})
    assert diff["result"]["edits"] == state["edits"] and diff["result"]["changes"] == 1
    again = await app.dispatch(ctx_job, {"id": 7, "type": "resume_revert", "job_id": jid, "block_id": "p6.r0-0"})
    assert again["ok"] is False and again["code"] == "bad_request"


async def test_revert_refused_while_a_run_is_in_progress(ctx_job, fake_render):
    save_current_map(ctx_job.home)
    jid = ctx_job.job_id
    ctx_job.runner = runner = GatedRunner({"tailor": [TWO_EDITS], "factcheck": [NO_FLAGS]})
    await app.dispatch(ctx_job, {"id": 1, "type": "prepare", "job_id": jid})
    reply = await app.dispatch(ctx_job, {"id": 2, "type": "resume_revert", "job_id": jid, "block_id": "p2.r0-0"})
    assert reply["ok"] is False and reply["code"] == "bad_request"
    runner.gate.set()
    await documents.active(ctx_job, jid)


async def test_revert_refuses_when_the_master_changed_since(ctx_job, fake_render):
    save_current_map(ctx_job.home)
    jid = ctx_job.job_id
    ctx_job.runner = FakeRunner({"tailor": [TWO_EDITS], "factcheck": [NO_FLAGS]})
    await prepared(ctx_job, jid)
    add_paragraph(ctx_job.home / "data" / "resumes" / "resume.docx")
    reply = await app.dispatch(ctx_job, {"id": 2, "type": "resume_revert", "job_id": jid, "block_id": "p2.r0-0"})
    assert reply["ok"] is False and reply["code"] == "bad_request" and "changed" in reply["error"]


async def test_resume_diff_before_any_run_and_bad_requests(ctx_job):
    jid = ctx_job.job_id
    diff = await app.dispatch(ctx_job, {"id": 1, "type": "resume_diff", "job_id": jid})
    assert diff["result"] == {"state": "none", "changes": 0, "edits": [], "reorders": []}
    for msg in ({"type": "prepare"}, {"type": "prepare", "job_id": 999}, {"type": "resume_diff", "job_id": "1"},
                {"type": "resume_revert", "job_id": jid},
                {"type": "resume_revert", "job_id": jid, "block_id": "p2.r0-0"}):   # nothing tailored yet
        reply = await app.dispatch(ctx_job, {"id": 9, **msg})
        assert reply["ok"] is False and reply["code"] == "bad_request", msg
