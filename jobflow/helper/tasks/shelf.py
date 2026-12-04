"""The upload shelf (spec §7.7): the three documents the panel's dock offers, kept on disk as upload-ready PDFs.

data/upload/Base/<First> <Last> - Resume.pdf is the master résumé, rendered once (documents._original). For a job,
data/upload/<Company> - <Title>/ holds its tailored résumé (from the job folder's resume.pdf, once tailor.json says
ready) and its cover letter (cover-letter.pdf, built from the saved letter when it is missing or stale). A file is
copied again when its source changed. Only the KEEP_JOBS most recently used job folders are kept; Base never goes.

`documents {job_id?}` reports each one's state, name, path and version; `reveal {which, job_id?}` opens Explorer on
one of them. The path is always the helper's own, never one from the message."""
import asyncio
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path

from jobflow import db
from jobflow.helper import store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.helper.tasks import cover as cover_task
from jobflow.helper.tasks import documents
from jobflow.resume import cover, tailor
from jobflow.resume import tailor_state as state

log = logging.getLogger("jobflow.helper")

UPLOAD = "upload"
BASE = "Base"
KEEP_JOBS = 20
WAIT_S = 2.0          # how long a sync waits for a render before it reports "running" (and says when it is done)
WHICH = ("base", "tailored", "cover")

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
# names Windows keeps for devices, with or without an extension
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def job_dirname(company: str | None, title: str | None, job_id: int) -> str:
    """'<Company> - <Title>' as a safe folder name (see the module docstring); 'job-<id>' when nothing is left."""
    parts = [p for p in (company, title) if isinstance(p, str) and p.strip()]
    name = _BAD.sub("-", " - ".join(parts))
    name = " ".join(name.split())[:80].rstrip(" .")
    if not name:
        return f"job-{job_id}"
    if name.split(".")[0].upper() in _RESERVED:
        return f"{name}-{job_id}"
    return name


def _upload(ctx: Ctx) -> Path:
    return Path(ctx.home) / "data" / UPLOAD


def _version(path: Path) -> str:
    st = path.stat()
    return "%d-%d" % (st.st_mtime_ns, st.st_size)


def _copy(src: Path, dest: Path) -> None:
    """dest becomes a copy of src (with its modification time), unless it is one already. Atomic: a copy beside it,
    then a rename, so an upload never reads half a file. Blocking: runs in a worker thread."""
    s = src.stat()
    try:
        d = dest.stat()
        if (d.st_size, d.st_mtime_ns) == (s.st_size, s.st_mtime_ns):
            return
    except OSError:
        pass
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".upload-", suffix=".tmp")
    os.close(fd)
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dest)
    finally:
        Path(tmp).unlink(missing_ok=True)


async def _export(src: Path, dest: Path, note: str | None = None) -> dict:
    """The Doc for `src` exported as `dest`."""
    try:
        await asyncio.to_thread(_copy, src, dest)
    except OSError as e:
        # most often the old copy is open in another program (Windows keeps it locked)
        return {"state": "failed", "error": f"couldn't update {dest}: {e.strerror or e}"}
    doc = {"state": "ready", "name": dest.name, "path": str(dest), "version": _version(src), "bytes": src.stat().st_size}
    if note:
        doc["note"] = note
    return doc


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


async def _waited(ctx: Ctx, fut: asyncio.Future):
    """The render's outcome if it ends within WAIT_S, else None; the panel then hears a documents_changed event when
    it does end."""
    done, _ = await asyncio.wait([fut], timeout=WAIT_S)
    if done:
        return fut.result()
    def done_later(f: asyncio.Future) -> None:
        if not f.cancelled():
            f.exception()                     # retrieved here: the next sync reports a failure
        ctx.emit({"event": "documents_changed"})
    fut.add_done_callback(done_later)
    return None


async def _base(ctx: Ctx) -> dict:
    task = asyncio.ensure_future(documents._original(ctx))
    try:
        src = await _waited(ctx, task)
    except HelperError as e:
        if e.code == "bad_request":           # no master résumé
            return {"state": "none"}
        return {"state": "failed", "error": str(e)}
    if src is None:
        return {"state": "running"}
    return await _export(src, _upload(ctx) / BASE / documents.file_name(ctx.home, "resume", "pdf"))


async def _tailored(ctx: Ctx, job_id: int, folder: Path, dest_dir: Path) -> dict:
    record = state.read_state(folder)
    if record is None:
        return {"state": "none"}
    if record["state"] == "running":
        if documents.active(ctx, job_id):
            return {"state": "running"}
        return {"state": "failed", "error": "the helper stopped while tailoring it; try again"}
    if record["state"] == "failed":
        return {"state": "failed", "error": record.get("error") or "tailoring failed"}
    if record["state"] != "ready":
        return {"state": "none"}
    src = folder / tailor.PDF
    if not src.is_file():
        return {"state": "failed", "error": f"{tailor.PDF} is missing; tailor it again"}
    return await _export(src, dest_dir / documents.file_name(ctx.home, "resume", "pdf"),
                         _plural(state.changes(record), "change"))


async def _cover(ctx: Ctx, job_id: int, folder: Path, dest_dir: Path) -> dict:
    letter = cover.read_letter(folder)
    if letter is None:
        return {"state": "none"}
    task = asyncio.ensure_future(cover_task._pdf(ctx, (str(ctx.home), job_id), job_id, folder))
    try:
        if await _waited(ctx, task) is None and not task.done():
            return {"state": "running"}
    except HelperError as e:
        return {"state": "failed", "error": str(e)}
    return await _export(folder / documents.COVER_PDF, dest_dir / documents.file_name(ctx.home, "cover", "pdf"),
                         _plural(cover.word_count(letter), "word"))


def _prune(root: Path, keep: Path | None) -> None:
    """Keeps the KEEP_JOBS most recently modified job folders (`keep`, the one in use, counts as the newest) and
    Base. Blocking: runs in a worker thread."""
    if keep is not None:
        try:
            os.utime(keep)
        except OSError:
            pass
    try:
        jobs = [p for p in root.iterdir() if p.is_dir() and p.name != BASE]
    except OSError:
        return
    jobs.sort(key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for old in jobs[KEEP_JOBS:]:
        shutil.rmtree(old, ignore_errors=True)


async def sync(ctx: Ctx, job_id: int | None) -> dict:
    """{"folder", "base", "tailored", "cover"}: each document's Doc, with data/upload made current."""
    out = {"folder": str(_upload(ctx)), "base": await _base(ctx), "tailored": {"state": "none"}, "cover": {"state": "none"}}
    if job_id is None:
        return out
    job = db.get_job(ctx.conn, job_id)
    folder = store.job_folder(ctx.conn, job_id)
    dest_dir = _upload(ctx) / job_dirname(job["company"], job["title"], job_id)
    out["tailored"] = await _tailored(ctx, job_id, folder, dest_dir)
    out["cover"] = await _cover(ctx, job_id, folder, dest_dir)
    await asyncio.to_thread(_prune, _upload(ctx), dest_dir if dest_dir.is_dir() else None)
    return out


def _optional_job(ctx: Ctx, msg: dict, task: str) -> int | None:
    return None if msg.get("job_id") is None else documents._job_id(ctx, msg, task)


@handler("documents")
async def documents_handler(ctx: Ctx, msg: dict) -> dict:
    return await sync(ctx, _optional_job(ctx, msg, "documents"))


@handler("reveal")
async def reveal_handler(ctx: Ctx, msg: dict) -> dict:
    """Opens Explorer with the document selected: {which: "base"|"tailored"|"cover", job_id?}."""
    which = msg.get("which")
    if which not in WHICH:
        raise HelperError('reveal needs which: "base", "tailored" or "cover"', "bad_request")
    job_id = _optional_job(ctx, msg, "reveal")
    if which != "base" and job_id is None:
        raise HelperError(f"reveal {which} needs job_id", "bad_request")
    doc = (await sync(ctx, job_id))[which]
    if doc["state"] != "ready":
        raise HelperError(f"the {'cover letter' if which == 'cover' else 'résumé'} isn't ready", "bad_request")
    ctx.launch(["explorer.exe", f"/select,{doc['path']}"])
    return {"ok": True}
