"""Document preparation: the tailored résumé is built in the background when a job is saved or an application
starts; the panel lists its edits and reverts them. Each run reports a resume_status event when it starts and
when it ends. The `file` handler sends the résumé or cover letter to the extension for upload, in parts."""
import asyncio
import base64
import logging
import re
from collections import OrderedDict
from pathlib import Path

from jobflow import config, db
from jobflow.helper import claude, store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.resume import render, resume_map, tailor
from jobflow.resume import tailor_state as state
from jobflow.resume.blocks import file_sha256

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
        with claude.background():   # tailoring, its fact-checks and shortening: one Claude call at a time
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


# ---- files for upload ------------------------------------------------------------------------------------

PART_CHARS = 700_000   # base64 characters per reply: a reply stays well under native messaging's 1 MB
MIME = {"pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
COVER_PDF = "cover-letter.pdf"   # written by the cover letter task
ORIGINAL_PDF, ORIGINAL_SHA = "resume-original.pdf", "resume-original.sha"
_NOT_IN_NAMES = re.compile(r'[<>:"/\\|?*\x00-\x1f]')   # what Windows refuses in a file name

# The base64 of the files served last, so a file's parts read it once: (home, job id, which, format, original)
# -> (mtime_ns, size, base64), at most _B64_MAX entries, the least recently used dropped first.
_B64: OrderedDict[tuple, tuple[int, int, str]] = OrderedDict()
_B64_MAX = 4
# The original résumé's render in progress per home, so two requests render it once.
_ORIGINALS: dict[str, asyncio.Task] = {}


def _profile_name(home: Path) -> str:
    """'<First> <Last>' from the profile, without characters Windows refuses in file names; '' when unset."""
    try:
        raw = config._read_yaml(Path(home) / "data" / "profile.yaml")
    except (config.ConfigError, OSError, UnicodeDecodeError):
        return ""
    profile = config.Profile(raw if isinstance(raw, dict) else {})
    parts = (profile.get("identity.first_name"), profile.get("identity.last_name"))
    name = " ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
    return " ".join(_NOT_IN_NAMES.sub("", name).split()).strip(" .")


def file_name(home: Path, which: str, fmt: str) -> str:
    """'<First> <Last> - Resume.pdf' (or .docx), '<First> <Last> - Cover Letter.pdf'; without a name in the
    profile, 'Resume.pdf' / 'Cover Letter.pdf'."""
    kind = "Cover Letter" if which == "cover" else "Resume"
    who = _profile_name(home)
    return f"{who} - {kind}.{fmt}" if who else f"{kind}.{fmt}"


def _original_pdf(home: Path) -> Path:
    """The master résumé rendered to PDF once, as data/resume-original.pdf; data/resume-original.sha names the
    master it was made from, and a changed master is rendered again. Blocking: runs in a worker thread."""
    data = Path(home) / "data"
    master = resume_map.master_resume(home)
    if not master.is_file():
        raise HelperError("no master résumé to upload", "bad_request")
    sha, pdf, mark = file_sha256(master), data / ORIGINAL_PDF, data / ORIGINAL_SHA
    try:
        if pdf.is_file() and mark.read_text(encoding="ascii").strip() == sha:
            return pdf
    except OSError:
        pass
    mark.unlink(missing_ok=True)   # a render that stops halfway leaves no mark, so it is never taken as current
    try:
        render.render_pdf(master, pdf)
    except render.RenderError as e:
        raise HelperError(f"couldn't render your original résumé: {e}", "internal") from None
    mark.write_text(sha, encoding="ascii")
    return pdf


async def _original(ctx: Ctx) -> Path:
    key = str(ctx.home)
    task = _ORIGINALS.get(key)
    if task is None or task.done():
        task = asyncio.ensure_future(asyncio.to_thread(_original_pdf, ctx.home))
        _ORIGINALS[key] = task
        task.add_done_callback(lambda t: _ORIGINALS.pop(key) if _ORIGINALS.get(key) is t else None)
    return await task


async def _source(ctx: Ctx, job_id: int | None, which: str, fmt: str, original: bool) -> Path:
    """The file to send. The job folder is looked up here, on the event loop."""
    if which == "base":
        which, original = "resume", True
    if which == "cover":
        path = store.job_folder(ctx.conn, job_id) / COVER_PDF
        if not path.is_file():
            raise HelperError("no cover letter yet", "bad_request")
        return path
    if original:
        if fmt == "pdf":
            return await _original(ctx)
        master = resume_map.master_resume(ctx.home)
        if not master.is_file():
            raise HelperError("no master résumé to upload", "bad_request")
        return master   # only ever read
    folder = store.job_folder(ctx.conn, job_id)
    if (state.read_state(folder) or {}).get("state") != "ready":
        raise HelperError("the tailored résumé isn't ready", "bad_request")
    path = folder / (tailor.DOCX if fmt == "docx" else tailor.PDF)
    if not path.is_file():
        raise HelperError(f"{path.name} is missing", "bad_request")
    return path


def _read_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _version(path: Path) -> tuple[int, int]:
    try:
        st = path.stat()
    except OSError:
        raise HelperError(f"{path.name} is missing", "bad_request") from None
    return st.st_mtime_ns, st.st_size


async def _encoded(key: tuple, path: Path) -> tuple[str, str]:
    """The file's base64 and its version, "<mtime_ns>-<size>", read again only when the version changed. A file
    replaced while it is read (a revert renders a new one) is read again, so the base64 always matches its version."""
    for _ in range(3):
        version = _version(path)
        hit = _B64.get(key)
        if hit is not None and hit[:2] == version:
            _B64.move_to_end(key)
            return hit[2], "%d-%d" % version
        b64 = await asyncio.to_thread(_read_b64, path)
        if _version(path) != version:
            continue
        _B64[key] = (*version, b64)
        _B64.move_to_end(key)
        while len(_B64) > _B64_MAX:
            _B64.popitem(last=False)
        return b64, "%d-%d" % version
    raise HelperError(f"{path.name} keeps changing; try again", "bad_request")


@handler("file")
async def file_handler(ctx: Ctx, msg: dict) -> dict:
    """One part of a file to upload: {job_id, which: "resume"|"cover"|"base", part, format?: "pdf"|"docx", original?}
    -> {name, mime, part, parts, version, b64}, each part at most PART_CHARS base64 characters, cut from the
    file version named by `version`, so parts of two versions are never joined. "resume" is the job's tailored
    résumé, once tailor.json says ready; with original, the master résumé (as a PDF rendered once and cached, or
    the .docx itself). "cover" is the job's cover-letter.pdf. "base" is the master résumé as with original, and needs
    no job."""
    which, part = msg.get("which"), msg.get("part")
    if which not in ("resume", "cover", "base"):
        raise HelperError('file needs which: "resume", "cover" or "base"', "bad_request")
    job_id = None if which == "base" and msg.get("job_id") is None else _job_id(ctx, msg, "file")
    fmt, original = msg.get("format") or "pdf", msg.get("original", False)
    if not isinstance(part, int) or isinstance(part, bool) or part < 0:
        raise HelperError("file needs part: a number from 0", "bad_request")
    if fmt not in MIME or not isinstance(original, bool):
        raise HelperError('file takes format "pdf" or "docx", and original true or false', "bad_request")
    if which == "cover" and (fmt != "pdf" or original):
        raise HelperError("the cover letter is sent as a PDF", "bad_request")
    path = await _source(ctx, job_id, which, fmt, original)
    b64, version = await _encoded((str(ctx.home), job_id, which, fmt, original), path)
    parts = max(1, -(-len(b64) // PART_CHARS))
    if part >= parts:
        raise HelperError(f"part {part} is past the last part ({parts - 1})", "bad_request")
    return {"name": file_name(ctx.home, "resume" if which == "base" else which, fmt), "mime": MIME[fmt], "part": part, "parts": parts,
            "version": version, "b64": b64[part * PART_CHARS:(part + 1) * PART_CHARS]}
