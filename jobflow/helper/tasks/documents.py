"""Document preparation: the tailored résumé is built in the background when a job is saved or an application
starts; the panel lists its edits and reverts them. Each run reports a resume_status event when it starts and
when it ends."""
import asyncio
import logging
from pathlib import Path

from jobflow import db
from jobflow.helper import store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.resume import tailor
from jobflow.resume import tailor_state as state

log = logging.getLogger("jobflow.helper")

# The live run (tailoring or a revert) per (home, job id). A tailor.json left "running" with no live task here was
# written by a helper that stopped: resume_diff reports it "interrupted" and prepare starts it again.
_ACTIVE: dict[tuple[str, int], asyncio.Task] = {}


def _key(ctx: Ctx, job_id: int) -> tuple[str, int]:
    return str(ctx.home), job_id


def active(ctx: Ctx, job_id: int) -> asyncio.Task | None:
    """The job's run in progress, if any."""
    task = _ACTIVE.get(_key(ctx, job_id))
    return task if task is not None and not task.done() else None


def _track(ctx: Ctx, job_id: int, coro) -> asyncio.Task:
    key = _key(ctx, job_id)
    task = asyncio.create_task(coro)
    _ACTIVE[key] = task
    task.add_done_callback(lambda t: _ACTIVE.pop(key) if _ACTIVE.get(key) is t else None)
    return task


def _event(job_id: int, record: dict) -> dict:
    event = {"event": "resume_status", "job_id": job_id, "state": record["state"], "changes": state.changes(record)}
    event.update({k: record[k] for k in ("error", "code", "reset_at") if k in record})
    return event


EXPECTED = (HelperError, state.StaleMapError, state.NoResumeError, state.PageCountError)   # logged without a trace


async def _run(ctx: Ctx, job_id: int, folder: Path) -> None:
    try:
        record = await tailor.tailor(ctx.runner, ctx.home, job_id, conn=ctx.conn)
    except Exception as e:
        log.warning("tailoring the résumé for job %s failed: %s", job_id, e, exc_info=not isinstance(e, EXPECTED))
        record = {"state": "failed", **state.failure(e)}
        if (state.read_state(folder) or {}).get("state") == "running":   # it failed before it could say so
            state.mark_failed(folder, e)
    ctx.emit(_event(job_id, record))


async def prepare(ctx: Ctx, job_id: int) -> dict:
    """Start tailoring the job's résumé in the background, unless it is in progress or ready for the master résumé
    as it is now. A failed or interrupted run starts again (the panel's Retry)."""
    if active(ctx, job_id):
        return {"state": "running"}
    folder = store.job_folder(ctx.conn, job_id)
    record = state.read_state(folder)
    if state.is_ready(record, ctx.home):
        return {"state": "ready", "changes": state.changes(record)}
    state.write_state(folder, {"state": "running", "started": db.now()})
    ctx.emit(_event(job_id, {"state": "running"}))
    _track(ctx, job_id, _run(ctx, job_id, folder))
    return {"state": "running"}


def _job_id(ctx: Ctx, msg: dict, task: str) -> int:
    job_id = msg.get("job_id")
    if not isinstance(job_id, int) or isinstance(job_id, bool):
        raise HelperError(f"{task} needs job_id", "bad_request")
    try:
        db.get_job(ctx.conn, job_id)
    except db.NotFound as e:
        raise HelperError(str(e), "bad_request") from None
    return job_id


@handler("prepare")
async def prepare_handler(ctx: Ctx, msg: dict) -> dict:
    return await prepare(ctx, _job_id(ctx, msg, "prepare"))


@handler("resume_diff")
async def resume_diff_handler(ctx: Ctx, msg: dict) -> dict:
    """The tailored résumé's edits ({block_id, old, new, reason, reverted}) and state: "none" before any run, and
    "interrupted" for a run that says it is running but is not (the helper stopped during it)."""
    job_id = _job_id(ctx, msg, "resume_diff")
    record = state.read_state(store.job_folder(ctx.conn, job_id)) or {"state": "none"}
    shown = "interrupted" if record["state"] == "running" and not active(ctx, job_id) else record["state"]
    out = {"state": shown, "changes": state.changes(record), "edits": record.get("edits") or [],
           "reorders": record.get("reorders") or []}
    out.update({k: record[k] for k in ("error", "code", "reset_at") if k in record})
    return out


@handler("resume_revert")
async def resume_revert_handler(ctx: Ctx, msg: dict) -> dict:
    """Undo one edit: the résumé is rebuilt from the master without it and rendered again."""
    job_id = _job_id(ctx, msg, "resume_revert")
    block_id = msg.get("block_id")
    if not isinstance(block_id, str) or not block_id:
        raise HelperError("resume_revert needs block_id", "bad_request")
    if active(ctx, job_id):
        raise HelperError("the résumé is still being prepared; try again when it is ready", "bad_request")
    folder = store.job_folder(ctx.conn, job_id)
    try:
        record = await _track(ctx, job_id, tailor.revert(ctx.home, folder, block_id))
    except state.RevertError as e:
        raise HelperError(str(e), "bad_request") from None
    except state.RevertIncompleteError as e:   # tailor.json now says failed: tell the panel, then report it
        ctx.emit(_event(job_id, {"state": "failed", **state.failure(e)}))
        raise
    ctx.emit(_event(job_id, record))
    return {"state": record["state"], "changes": state.changes(record), "edits": record["edits"],
            "pages": record["pages"]}
