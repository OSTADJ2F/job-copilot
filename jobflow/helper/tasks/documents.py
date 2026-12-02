"""Document preparation: the tailored résumé is built in the background when a job is saved or an application
starts; the panel lists its edits and reverts them. Each run reports a resume_status event when it starts and
when it ends."""
import asyncio
import logging

from jobflow import db
from jobflow.helper import store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.resume import tailor

log = logging.getLogger("jobflow.helper")

# The live run (tailoring or a revert) per (home, job id). A tailor.json left "running" with no live task here was
# written by a helper that stopped, so prepare starts it again.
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
    event = {"event": "resume_status", "job_id": job_id, "state": record["state"], "changes": tailor.changes(record)}
    event.update({k: record[k] for k in ("error", "code", "reset_at") if k in record})
    return event


async def _run(ctx: Ctx, job_id: int) -> None:
    try:
        record = await tailor.tailor(ctx.runner, ctx.home, job_id, conn=ctx.conn)
    except Exception as e:
        expected = isinstance(e, (HelperError, tailor.StaleMapError))   # Claude, usage limit, résumé map
        log.warning("tailoring the résumé for job %s failed: %s", job_id, e, exc_info=not expected)
        record = {"state": "failed", **tailor.failure(e)}
    ctx.emit(_event(job_id, record))


async def prepare(ctx: Ctx, job_id: int) -> dict:
    """Start tailoring the job's résumé in the background, unless it is in progress or ready for the master résumé
    as it is now. A failed run starts again (the panel's Retry)."""
    if active(ctx, job_id):
        return {"state": "running"}
    folder = store.job_folder(ctx.conn, job_id)
    record = tailor.read_state(folder)
    if tailor.is_ready(record, ctx.home):
        return {"state": "ready", "changes": tailor.changes(record)}
    tailor.write_state(folder, {"state": "running", "started": db.now()})
    ctx.emit(_event(job_id, {"state": "running"}))
    _track(ctx, job_id, _run(ctx, job_id))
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
    """The tailored résumé's edits ({block_id, old, new, reason, reverted}) and state."""
    job_id = _job_id(ctx, msg, "resume_diff")
    record = tailor.read_state(store.job_folder(ctx.conn, job_id)) or {"state": "none"}
    out = {"state": record["state"], "changes": tailor.changes(record), "edits": record.get("edits") or [],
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
    except tailor.RevertError as e:
        raise HelperError(str(e), "bad_request") from None
    ctx.emit(_event(job_id, record))
    return {"state": record["state"], "changes": tailor.changes(record), "edits": record["edits"],
            "pages": record["pages"]}
