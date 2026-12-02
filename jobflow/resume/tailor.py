"""Résumé tailoring: Claude rewords editable blocks for a posting, code checks and a separate fact-check drop
anything unsupported, the edits go into a copy of the master résumé, and the copy is rendered to a PDF with the
original's page count.

The state lives in <job folder>/tailor.json (written atomically): "running", "ready" or "failed". Blocking
work (reading the .docx, apply_edits, render_pdf) runs in worker threads and never touches SQLite: the job is
looked up first, on the event loop thread."""
import asyncio
import json
import logging
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

from jobflow import db
from jobflow.helper import store
from jobflow.helper.app import HelperError
from jobflow.helper.claude import ClaudeTaskError, Runner, UsageLimitError
from jobflow.resume import render, resume_map
from jobflow.resume.blocks import apply_edits, extract_blocks, file_sha256, plain_text
from jobflow.resume.tailor_checks import check_edits, check_reorders, effective_map
from jobflow.resume.tailor_prompts import (FACTCHECK_SCHEMA, TAILOR_SCHEMA, factcheck_prompt, shorten_prompt,
                                           tailor_prompt)

log = logging.getLogger("jobflow.helper")

STATE, DOCX, PDF = "tailor.json", "resume.docx", "resume.pdf"
PAGE_WHY = "dropped to keep the page count"


class StaleMapError(Exception):
    """The résumé map is missing, unreadable, or made for another version of the résumé."""

    def __init__(self, message: str = "run `jf resume-map` to confirm which parts of your résumé can change"):
        super().__init__(message)


class RevertError(Exception):
    """A revert the saved state does not allow."""


async def fact_check(runner: Runner, edits: list, rmap: dict, profile_text: str, original_text: str) -> dict:
    """{block_id: claim} for the edits a separate Claude call finds unsupported. No call without edits."""
    if not edits:
        return {}
    listing = [{"block_id": e["block_id"], "original": rmap["blocks"][e["block_id"]]["text"],
                "edited": e["new_text"]} for e in edits]
    reply = await runner.run("factcheck", factcheck_prompt(listing, original_text, profile_text), FACTCHECK_SCHEMA)
    ids, flagged = {e["block_id"] for e in edits}, {}
    for item in reply.get("unsupported") or []:
        if isinstance(item, dict) and isinstance(item.get("block_id"), str) and item["block_id"] in ids:
            flagged.setdefault(item["block_id"], str(item.get("claim") or "an unsupported claim"))
    return flagged


def _drop_flagged(edits: list, flagged: dict, dropped: list) -> list:
    dropped.extend({"block_id": e["block_id"], "why": f"fact-check: {flagged[e['block_id']]}"}
                   for e in edits if e["block_id"] in flagged)
    return [e for e in edits if e["block_id"] not in flagged]


def read_state(folder: Path) -> dict | None:
    """tailor.json, or None when it is missing or unreadable."""
    try:
        data = json.loads((Path(folder) / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("state"), str) else None


def write_state(folder: Path, data: dict) -> None:
    """Write tailor.json atomically: a temp file in the same folder, then os.replace."""
    folder = Path(folder)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{STATE}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, folder / STATE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def changes(record: dict) -> int:
    """The kept edits not reverted."""
    return sum(1 for e in record.get("edits") or [] if isinstance(e, dict) and not e.get("reverted"))


def failure(e: BaseException) -> dict:
    """What a failed run adds to tailor.json and to its resume_status event."""
    if isinstance(e, UsageLimitError):
        return {"error": str(e), "code": "usage_limit", "reset_at": e.reset_at}
    if isinstance(e, StaleMapError):
        return {"error": str(e), "code": "stale_map"}
    if isinstance(e, HelperError):
        return {"error": str(e), "code": e.code}
    return {"error": str(e) or type(e).__name__}


def is_ready(record: dict | None, home: Path) -> bool:
    """The state is "ready" and was made from the master résumé as it is now."""
    master = resume_map.master_resume(home)
    return (bool(record) and record.get("state") == "ready" and master.is_file()
            and record.get("resume_sha256") == file_sha256(master))


def _build(master: Path, folder: Path, edits: list, reorders: list) -> int:
    """Apply the edits to a copy of the master, render it to resume.pdf, then move it to resume.docx; returns the
    page count. Blocking: run it in a worker thread. A failed render leaves both files as they were."""
    tmp = folder / f".building.{DOCX}"
    try:
        apply_edits(master, tmp, {e["block_id"]: e["new_text"] for e in edits}, reorders)
        pages = render.render_pdf(tmp, folder / PDF)
        os.replace(tmp, folder / DOCX)
        return pages
    finally:
        tmp.unlink(missing_ok=True)


@dataclass
class _Run:
    runner: Runner
    master: Path
    folder: Path
    rmap: dict          # effective_map of the current résumé map
    profile: str
    original: str

    async def build(self, edits: list, reorders: list) -> int:
        return await asyncio.to_thread(_build, self.master, self.folder, edits, reorders)

    def growth(self, e: dict) -> int:
        return len(e["new_text"]) - len(self.rmap["blocks"][e["block_id"]]["text"])


async def _original_pages(home: Path, master: Path, rmap: dict) -> int:
    """The master's page count: cached in the map, else rendered once to a temporary PDF and cached."""
    pages = resume_map.get_pages(rmap)
    if pages is None:
        with tempfile.TemporaryDirectory(prefix="jc-original-", ignore_cleanup_errors=True) as tmp:
            pages = await asyncio.to_thread(render.render_pdf, master, Path(tmp) / "original.pdf")
        resume_map.set_pages(home, rmap["sha256"], pages)
    return pages


async def _shorten(run: _Run, edits: list, dropped: list) -> list | None:
    """One "shorten these edits" call. Only shorter texts are taken, then checked again (check_edits, and a
    fact-check of the edits it changed). None when there is nothing to shorten or the call fails."""
    if not edits:
        return None
    current = {e["block_id"]: e["new_text"] for e in edits}
    listing = [{"block_id": e["block_id"], "original": run.rmap["blocks"][e["block_id"]]["text"],
                "edited": e["new_text"], "reason": e["reason"]} for e in edits]
    try:
        reply = await run.runner.run("tailor_shorten", shorten_prompt(listing), TAILOR_SCHEMA)
        offered = {}
        for item in reply.get("edits") or []:
            bid, text = (item.get("block_id"), item.get("new_text")) if isinstance(item, dict) else (None, None)
            if isinstance(bid, str) and bid in current and isinstance(text, str) and len(text) < len(current[bid]):
                offered.setdefault(bid, text)
        if not offered:
            return None
        merged = [{**e, "new_text": offered.get(e["block_id"], e["new_text"])} for e in edits]
        kept, more = check_edits(run.rmap, merged, run.profile, run.original)
        flagged = await fact_check(run.runner, [e for e in kept if e["block_id"] in offered], run.rmap,
                                   run.profile, run.original)
    except ClaudeTaskError as e:   # a usage limit is not caught: the run fails and the panel shows it
        log.warning("tailor_shorten failed (%s); dropping edits instead", e)
        return None
    dropped.extend(more)
    return _drop_flagged(kept, flagged, dropped)


async def _fit(run: _Run, edits: list, reorders: list, dropped: list, pages: int, original: int) -> tuple:
    """Bring the page count back to the original's: one shorten call, then drop the edit that adds the most
    characters, one at a time, then the reorders, rendering again after each step."""
    shorter = await _shorten(run, edits, dropped)
    if shorter is not None:
        edits = shorter
        pages = await run.build(edits, reorders)
    while pages > original and (edits or reorders):
        if edits:
            worst = max(edits, key=run.growth)
            edits = [e for e in edits if e is not worst]
            dropped.append({"block_id": worst["block_id"], "why": PAGE_WHY})
        else:
            dropped.extend({"block_id": ",".join(r), "why": PAGE_WHY} for r in reorders)
            reorders = []
        pages = await run.build(edits, reorders)
    return edits, reorders, pages


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _rel(path: Path, home: Path) -> str:
    try:
        return path.relative_to(home).as_posix()
    except ValueError:
        return str(path)


def _current_map(home: Path, master: Path) -> dict:
    try:
        rmap = resume_map.load_map(home)
    except resume_map.MapError as e:
        raise StaleMapError(str(e)) from None
    if not resume_map.is_current(rmap, master):
        raise StaleMapError()
    return rmap


async def _tailor(runner: Runner, home: Path, folder: Path, posting: str, digest: str, started: str) -> dict:
    master = resume_map.master_resume(home)
    if not master.is_file():
        raise FileNotFoundError(f"no master résumé at {_rel(master, home)}")
    rmap = _current_map(home, master)
    blocks = await asyncio.to_thread(extract_blocks, master)
    original = await asyncio.to_thread(plain_text, master)
    run = _Run(runner, master, folder, effective_map(rmap, blocks), _read(home / "data" / "profile.yaml"), original)
    editable = [{"id": i, "role": b["role"], "text": b["text"], "list": b["list"]}
                for i, b in run.rmap["blocks"].items() if b["editable"]]
    reply = await runner.run("tailor", tailor_prompt(posting, digest, original, editable, run.profile), TAILOR_SCHEMA)
    edits, dropped = check_edits(run.rmap, reply.get("edits") or [], run.profile, original)
    reorders, unordered = check_reorders(run.rmap, reply.get("reorders") or [])
    dropped += unordered
    edits = _drop_flagged(edits, await fact_check(runner, edits, run.rmap, run.profile, original), dropped)
    original_pages = await _original_pages(home, master, rmap)
    pages = await run.build(edits, reorders)
    if pages > original_pages:
        edits, reorders, pages = await _fit(run, edits, reorders, dropped, pages, original_pages)
    return {"state": "ready", "started": started, "finished": db.now(), "resume_sha256": rmap["sha256"],
            "edits": [{"block_id": e["block_id"], "old": run.rmap["blocks"][e["block_id"]]["text"],
                       "new": e["new_text"], "reason": e["reason"], "reverted": False} for e in edits],
            "reorders": reorders, "dropped": dropped, "pages": pages, "original_pages": original_pages,
            "docx": _rel(folder / DOCX, home), "pdf": _rel(folder / PDF, home)}


async def tailor(runner: Runner, home: Path, job_id: int, conn: sqlite3.Connection | None = None) -> dict:
    """Tailor the master résumé for a job: <job folder>/resume.docx and resume.pdf, and tailor.json "ready",
    which is returned. A failure writes tailor.json "failed" and is raised; StaleMapError when the résumé map
    is missing or not for the résumé as it is. `conn` (else a connection opened here) is used only first, on
    the calling thread."""
    home = Path(home)
    own = conn is None
    conn = db.connect(home / "data" / "jobs.db") if own else conn
    try:
        job = db.get_job(conn, job_id)
        folder = store.job_folder(conn, job_id)
    finally:
        if own:
            conn.close()
    started = db.now()
    write_state(folder, {"state": "running", "started": started})
    try:
        record = await _tailor(runner, home, folder, _read(home / job["jd_path"]) if job["jd_path"] else "",
                               job["digest"] or "", started)
    except Exception as e:
        write_state(folder, {"state": "failed", **failure(e), "started": started, "finished": db.now()})
        raise
    write_state(folder, record)
    return record


async def revert(home: Path, folder: Path, block_id: str) -> dict:
    """Mark the edit of `block_id` reverted and rebuild resume.docx and resume.pdf from the master with the
    edits left and the reorders. Raises RevertError when nothing is ready, there is no such edit, or the master
    changed since. Returns the updated tailor.json."""
    home, folder = Path(home), Path(folder)
    record = read_state(folder)
    if record is None or record.get("state") != "ready":
        raise RevertError("no tailored résumé is ready for this job")
    edits = record.get("edits") or []
    if not any(e.get("block_id") == block_id and not e.get("reverted") for e in edits):
        raise RevertError(f"no edit of {block_id} to revert")
    if not is_ready(record, home):
        raise RevertError("the master résumé changed since this one was tailored; prepare it again")
    edits = [{**e, "reverted": bool(e.get("reverted")) or e.get("block_id") == block_id} for e in edits]
    live = [{"block_id": e["block_id"], "new_text": e["new"]} for e in edits if not e["reverted"]]
    pages = await asyncio.to_thread(_build, resume_map.master_resume(home), folder, live, record.get("reorders") or [])
    record = {**record, "edits": edits, "pages": pages, "updated": db.now()}
    write_state(folder, record)
    return record
