"""Résumé tailoring: Claude rewords editable blocks for a posting, code checks and a separate fact-check drop
anything unsupported, the edits go into a copy of the master résumé, and the copy is rendered to a PDF with exactly
the original's page count.

The state lives in <job folder>/tailor.json (see tailor_state). Blocking work (reading the .docx, apply_edits,
rendering) runs in worker threads and never touches SQLite: the job is looked up first, on the event loop thread.
Each try is rendered as draft files beside resume.docx and resume.pdf, which replace them only once it fits."""
import asyncio
import logging
import os
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from jobflow import db
from jobflow.helper import store
from jobflow.helper.claude import ClaudeTaskError, Runner
from jobflow.resume import render, resume_map
from jobflow.resume.blocks import apply_edits, extract_blocks, plain_text
from jobflow.resume.tailor_checks import (check_edits, check_reorders, effective_map, fact_yaml, new_terms,
                                          profile_facts, terms)
from jobflow.resume.tailor_prompts import (FACTCHECK_SCHEMA, TAILOR_SCHEMA, factcheck_prompt, shorten_prompt,
                                           tailor_prompt)
from jobflow.resume.tailor_state import (NoResumeError, PageCountError, RevertError, RevertIncompleteError,
                                         StaleMapError, is_ready, mark_failed, read_state, write_state)

log = logging.getLogger("jobflow.helper")

DOCX, PDF = "resume.docx", "resume.pdf"
DRAFT_DOCX, DRAFT_PDF = ".draft.resume.docx", ".draft.resume.pdf"
PAGE_WHY = "dropped to keep the page count"
UNCLEAR = "fact-check unclear"
REVERT_PAGES = "Undoing this change would change the page count; undo a longer change first"


async def fact_check(runner: Runner, edits: list, rmap: dict, profile_text: str, original_text: str, *,
                     all_claims: bool = False, context: str = "") -> dict:
    """{block_id: why} for the edits to drop: those a separate Claude call flags ("fact-check: <claim>"). A reply
    that names anything but a checked edit fails closed: every edit checked is dropped ("fact-check unclear").
    Each edit goes with its new terms (in neither the résumé nor the profile's facts), as a hint. No call without
    edits. `profile_text` is the profile's fact sections as YAML (fact_yaml). With `all_claims`, each value is the list of every claim flagged in
    that block ([UNCLEAR] alone when the reply can't be trusted). `context`: text about the job, shown to the
    checker in its own block as context about the employer; it never supports a claim and adds no known terms."""
    if not edits:
        return {}
    known = terms(original_text) | terms(profile_facts(profile_text))
    listing = []
    for e in edits:
        old = rmap["blocks"][e["block_id"]]["text"]
        listing.append({"block_id": e["block_id"], "original": old, "edited": e["new_text"],
                        "new_terms": new_terms(e["new_text"], old, known)})
    reply = await runner.run("factcheck", factcheck_prompt(listing, original_text, profile_text, context),
                              FACTCHECK_SCHEMA)
    ids, flagged = {e["block_id"] for e in edits}, {}
    unsupported = reply.get("unsupported")
    for item in unsupported if isinstance(unsupported, list) else [None]:
        bid = item.get("block_id") if isinstance(item, dict) else None
        if not isinstance(bid, str) or bid not in ids:
            log.warning("fact-check named %r, not one of the edits it checked; dropping them all", bid)
            return {i: [UNCLEAR] if all_claims else UNCLEAR for i in ids}
        claim = item.get("claim") or "an unsupported claim"
        if all_claims:
            flagged.setdefault(bid, []).append(claim)
        else:
            flagged.setdefault(bid, f"fact-check: {claim}")
    return flagged


def _drop_flagged(edits: list, flagged: dict, dropped: list) -> list:
    dropped.extend({"block_id": e["block_id"], "why": flagged[e["block_id"]]}
                   for e in edits if e["block_id"] in flagged)
    return [e for e in edits if e["block_id"] not in flagged]


def _draft(master: Path, folder: Path, edits: list, reorders: list) -> tuple[int, str]:
    """Write the edited copy and its PDF as draft files in `folder`; returns (pages, renderer). Blocking."""
    apply_edits(master, folder / DRAFT_DOCX, {e["block_id"]: e["new_text"] for e in edits}, reorders)
    return render.render_with_engine(folder / DRAFT_DOCX, folder / DRAFT_PDF)


def _commit(folder: Path) -> None:
    """The draft replaces resume.docx, then resume.pdf. A failure raises; _discard then removes the draft."""
    os.replace(folder / DRAFT_DOCX, folder / DOCX)
    os.replace(folder / DRAFT_PDF, folder / PDF)


def _discard(folder: Path) -> None:
    for name in (DRAFT_DOCX, DRAFT_PDF):
        (folder / name).unlink(missing_ok=True)


def _cached_pages(home: Path, sha: str) -> int | None:
    try:
        m = resume_map.load_map(home)
    except resume_map.MapError:
        return None
    return resume_map.get_pages(m) if m is not None and m.get("sha256") == sha else None


async def _original_pages(home: Path, master: Path, sha: str, engine: str, measured: dict) -> int:
    """The master's page count from `engine`, the renderer of the draft it is compared with. Word's count is cached
    in the résumé map; LibreOffice's is measured fresh (once per run, in `measured`) and never cached."""
    if engine == "word" and (cached := _cached_pages(home, sha)) is not None:
        return cached
    if engine not in measured:
        only = {"office": None} if engine == "word" else {"word": None}
        with tempfile.TemporaryDirectory(prefix="jc-original-", ignore_cleanup_errors=True) as tmp:
            pages, _ = await asyncio.to_thread(render.render_with_engine, master, Path(tmp) / "original.pdf", **only)
        if engine == "word":
            resume_map.set_pages(home, sha, pages)
        measured[engine] = pages
    return measured[engine]


@dataclass
class _Run:
    runner: Runner
    home: Path
    master: Path
    folder: Path
    rmap: dict          # effective_map of the current résumé map
    profile: str        # fact_yaml of the profile
    original: str
    measured: dict = field(default_factory=dict)

    async def draft(self, edits: list, reorders: list) -> tuple[int, int]:
        """Render a draft: (its pages, the master's pages from the same renderer)."""
        pages, engine = await asyncio.to_thread(_draft, self.master, self.folder, edits, reorders)
        return pages, await _original_pages(self.home, self.master, self.rmap["sha256"], engine, self.measured)

    def growth(self, e: dict) -> int:
        return len(e["new_text"]) - len(self.rmap["blocks"][e["block_id"]]["text"])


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


async def _fit(run: _Run, edits: list, reorders: list, dropped: list) -> tuple:
    """Draft until the page count equals the master's. Too long: one shorten call first. Then, one at a time, drop
    the edit that adds the most characters (too long) or removes the most (too short) while one does, then the
    reorders. Raises PageCountError when nothing is left to drop. Returns (edits, reorders, pages)."""
    pages, original = await run.draft(edits, reorders)
    if pages > original and (shorter := await _shorten(run, edits, dropped)) is not None:
        edits = shorter
        pages, original = await run.draft(edits, reorders)
    while pages != original:
        sign = 1 if pages > original else -1
        movers = [e for e in edits if sign * run.growth(e) > 0]
        if movers:
            worst = max(movers, key=lambda e: sign * run.growth(e))
            edits = [e for e in edits if e is not worst]
            dropped.append({"block_id": worst["block_id"], "why": PAGE_WHY})
        elif reorders:
            dropped.extend({"block_id": ",".join(r), "why": PAGE_WHY} for r in reorders)
            reorders = []
        else:
            raise PageCountError()
        pages, original = await run.draft(edits, reorders)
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
        raise NoResumeError(f"no master résumé at {_rel(master, home)}")
    rmap = _current_map(home, master)
    blocks = await asyncio.to_thread(extract_blocks, master)
    original = await asyncio.to_thread(plain_text, master)
    # the profile's fact sections only, for every call and check of the run: never identity, compensation or EEO
    run = _Run(runner, home, master, folder, effective_map(rmap, blocks),
               fact_yaml(_read(home / "data" / "profile.yaml")), original)
    editable = [{"id": i, "role": b["role"], "text": b["text"], "list": b["list"]}
                for i, b in run.rmap["blocks"].items() if b["editable"]]
    reply = await runner.run("tailor", tailor_prompt(posting, digest, original, editable, run.profile), TAILOR_SCHEMA)
    edits, dropped = check_edits(run.rmap, reply.get("edits") or [], run.profile, original)
    reorders, unordered = check_reorders(run.rmap, reply.get("reorders") or [])
    dropped += unordered
    edits = _drop_flagged(edits, await fact_check(runner, edits, run.rmap, run.profile, original), dropped)
    try:
        edits, reorders, pages = await _fit(run, edits, reorders, dropped)
        _commit(folder)
    finally:
        _discard(folder)
    return {"state": "ready", "started": started, "finished": db.now(), "resume_sha256": rmap["sha256"],
            "edits": [{"block_id": e["block_id"], "old": run.rmap["blocks"][e["block_id"]]["text"],
                       "new": e["new_text"], "reason": e["reason"], "reverted": False} for e in edits],
            "reorders": reorders, "dropped": dropped, "pages": pages, "original_pages": pages,   # _fit made them equal
            "docx": _rel(folder / DOCX, home), "pdf": _rel(folder / PDF, home)}


async def tailor(runner: Runner, home: Path, job_id: int, conn: sqlite3.Connection | None = None) -> dict:
    """Tailor the master résumé for a job: <job folder>/resume.docx and resume.pdf, and tailor.json "ready",
    which is returned. A failure writes tailor.json "failed" (best effort) and is raised; StaleMapError when the
    résumé map is missing or not for the résumé as it is. `conn` (else a connection opened here) is used only
    first, on the calling thread."""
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
    try:
        write_state(folder, {"state": "running", "started": started})
        record = await _tailor(runner, home, folder, _read(home / job["jd_path"]) if job["jd_path"] else "",
                               job["digest"] or "", started)
        write_state(folder, record)
    except Exception as e:
        mark_failed(folder, e, started)
        raise
    return record


async def revert(home: Path, folder: Path, block_id: str) -> dict:
    """Mark the edit of `block_id` reverted and rebuild resume.docx and resume.pdf from the master with the
    edits left and the reorders. Raises RevertError, leaving the files and tailor.json as they were, when nothing
    is ready, there is no such edit, the master changed since, or the page count would change. Once resume.docx
    is replaced, a failure (the PDF, or tailor.json) marks tailor.json failed ("revert_incomplete") and raises
    RevertIncompleteError. Returns the updated tailor.json."""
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
    master = resume_map.master_resume(home)
    try:
        pages, engine = await asyncio.to_thread(_draft, master, folder, live, record.get("reorders") or [])
        if pages != await _original_pages(home, master, record["resume_sha256"], engine, {}):
            raise RevertError(REVERT_PAGES)
        os.replace(folder / DRAFT_DOCX, folder / DOCX)
        try:   # resume.docx has the revert now: the PDF and tailor.json must follow, or say they didn't
            os.replace(folder / DRAFT_PDF, folder / PDF)
            record = {**record, "edits": edits, "pages": pages, "updated": db.now()}
            write_state(folder, record)
        except Exception as e:
            incomplete = RevertIncompleteError()
            mark_failed(folder, incomplete)
            raise incomplete from e
    finally:
        _discard(folder)
    return record
