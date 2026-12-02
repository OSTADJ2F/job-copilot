"""Cover letters (spec §6.5). Claude writes one from the posting, the profile's facts and the tailored résumé: under
250 words, specific to the company and role, no clichés, nothing the sources don't support. The whole letter is
fact-checked with tailoring's fact-check, as one edit of the block "cover"; flagged claims get one rewrite, and a
letter still flagged (or unclear) is never saved. The letter is <job folder>/cover-letter.md (plain paragraphs);
cover_pdf builds cover-letter.pdf from the master résumé's name and contact lines plus the letter, for a file field.

Blocking work (reading the .docx, building and rendering the PDF) is for worker threads; write_cover looks the job
up first, on the calling thread, and never touches SQLite afterwards."""
import asyncio
import hashlib
import logging
import os
import re
import sqlite3
import tempfile
import uuid
from pathlib import Path

import yaml
from docx import Document
from docx.shared import Pt

from jobflow import db
from jobflow.helper import store
from jobflow.helper.app import HelperError
from jobflow.helper.claude import ClaudeTaskError, Runner
from jobflow.resume import render, resume_map
from jobflow.resume.blocks import file_sha256, plain_text
from jobflow.resume.cover_prompts import COVER_SCHEMA, rewrite_prompt, too_long, write_prompt
from jobflow.resume.tailor import DOCX as TAILORED_DOCX
from jobflow.resume.tailor import fact_check
from jobflow.resume.tailor_checks import FACT_SECTIONS, profile_facts
from jobflow.resume.tailor_state import is_ready, read_state

log = logging.getLogger("jobflow.helper")

LETTER, PDF, DOCX, STAMP = "cover-letter.md", "cover-letter.pdf", "cover-letter.docx", "cover-letter.sha"
MAX_WORDS = 250   # a letter of this many words or more is too long
BLOCK = "cover"
UNSUPPORTED = "couldn't write a cover letter without unsupported claims"
HEADER_PARAGRAPHS = 2   # the master's name and contact lines
GAP = Pt(10)   # between the letter's paragraphs


class CoverUnsupportedError(HelperError):
    """The letter still held claims the sources don't support after one rewrite, or the fact-check was unclear."""

    def __init__(self, message: str = UNSUPPORTED):
        super().__init__(message, "cover_unsupported")


def normalize(text: str) -> str:
    """Paragraphs separated by one blank line; the lines of a paragraph joined by single spaces."""
    paragraphs = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    return "\n\n".join(" ".join(p.split()) for p in paragraphs if p.strip())


def word_count(text: str) -> int:
    return len(text.split())


def read_letter(folder: Path) -> str | None:
    """The saved letter, or None when there is none."""
    try:
        return (Path(folder) / LETTER).read_text(encoding="utf-8") or None
    except OSError:
        return None


def save_letter(folder: Path, text: str) -> None:
    """Writes cover-letter.md atomically."""
    folder = Path(folder)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".cover-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, folder / LETTER)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _fact_yaml(profile_text: str) -> str:
    """The profile's fact sections as YAML (what the fact-check is shown): no identity, links, compensation, EEO or
    résumé settings. "" when the YAML can't be read."""
    try:
        data = yaml.safe_load(profile_text)
    except yaml.YAMLError:
        return ""
    if not isinstance(data, dict):
        return ""
    return yaml.safe_dump({k: data[k] for k in FACT_SECTIONS if data.get(k) is not None}, sort_keys=False,
                          allow_unicode=True)


async def _tailored_text(home: Path, folder: Path, master_text: str) -> str:
    """The tailored résumé's text when tailoring is ready for the master as it is, else the master's."""
    if is_ready(read_state(folder), home) and (folder / TAILORED_DOCX).is_file():
        try:
            return await asyncio.to_thread(plain_text, folder / TAILORED_DOCX)
        except Exception as e:   # an unreadable copy: the master says the same thing
            log.warning("could not read the tailored résumé for the cover letter: %s", e)
    return master_text


async def _write(runner: Runner, prompt: str, task: str) -> str:
    """One writing call, asked again once (with a reminder of its length) when the letter runs to MAX_WORDS or more."""
    ask = prompt
    for _ in range(2):
        text = normalize((await runner.run(task, ask, COVER_SCHEMA))["text"])
        if not text:
            raise ClaudeTaskError("the cover letter came back empty")
        n = word_count(text)
        if n < MAX_WORDS:
            return text
        ask = too_long(prompt, n)
    raise ClaudeTaskError("cover letter too long")


async def write_cover(runner: Runner, home: Path, job_id: int, conn: sqlite3.Connection | None = None) -> str:
    """Writes the job's cover letter, fact-checks it, saves it as cover-letter.md and returns it. ClaudeTaskError
    when it runs to 250 words twice; CoverUnsupportedError when it still holds unsupported claims after one rewrite
    (nothing is saved); HelperError "bad_request" without a master résumé. `conn` (else one opened here) is used
    only first, on the calling thread."""
    home = Path(home)
    own = conn is None
    conn = db.connect(home / "data" / "jobs.db") if own else conn
    try:
        job = db.get_job(conn, job_id)
        folder = store.job_folder(conn, job_id)
    finally:
        if own:
            conn.close()
    master = resume_map.master_resume(home)
    if not master.is_file():
        raise HelperError("no master résumé to write a cover letter from", "bad_request")
    master_text = await asyncio.to_thread(plain_text, master)
    resume = await _tailored_text(home, folder, master_text)
    profile = _fact_yaml(_read(home / "data" / "profile.yaml"))
    facts = profile_facts(profile)
    where = f"\nLocation: {job['location']}" if job["location"] else ""
    jd = _read(home / job["jd_path"]) if job["jd_path"] else ""
    posting = f"Company: {job['company']}\nTitle: {job['title']}{where}\n\n{jd}".strip()
    # the sources the letter is checked against: the master résumé, and the job it is for (so naming it is no claim)
    sources = f"{master_text}\n\nThe job applied for: {job['title']} at {job['company']}."
    prompt = write_prompt(posting, job["digest"] or "", resume, facts)
    text = await _write(runner, prompt, "cover")
    flagged = await _flags(runner, text, profile, sources)
    if flagged:
        log.info("cover letter for job %s: rewriting without %d flagged claims", job_id, len(flagged))
        text = await _write(runner, rewrite_prompt(text, flagged, posting, master_text, facts), "cover_rewrite")
        if await _flags(runner, text, profile, sources):
            raise CoverUnsupportedError()
    await asyncio.to_thread(save_letter, folder, text)
    return text


async def _flags(runner: Runner, text: str, profile: str, sources: str) -> list[str]:
    """The claims of the letter the fact-check flags: "fact-check unclear" when its reply can't be trusted."""
    found = await fact_check(runner, [{"block_id": BLOCK, "new_text": text}], {"blocks": {BLOCK: {"text": ""}}},
                             profile, sources)
    return [why.removeprefix("fact-check: ") for why in found.values()]


def _stamp(letter: str, master: Path) -> str:
    return hashlib.sha256(f"{letter}\n{file_sha256(master)}".encode("utf-8")).hexdigest()


def pdf_is_current(home: Path, folder: Path) -> bool:
    """cover-letter.pdf was built from the saved letter and the master résumé as they are now (cover-letter.sha
    names them): an edit or a changed master makes it stale. Modification times are too coarse to tell."""
    folder = Path(folder)
    letter, master = read_letter(folder), resume_map.master_resume(home)
    try:
        return (letter is not None and master.is_file() and (folder / PDF).is_file()
                and (folder / STAMP).read_text(encoding="ascii").strip() == _stamp(letter, master))
    except OSError:
        return False


def cover_pdf(home: Path, job_id: int, folder: Path | None = None) -> Path:
    """Builds <job folder>/cover-letter.pdf: a copy of the master résumé with its name and contact lines (the first
    two paragraphs) and its final section properties (page size and margins) kept, everything else in the body
    removed, and the letter's paragraphs added in the Normal style. cover-letter.docx is kept beside it. Blocking:
    run it in a worker thread, with `folder` given (else the job is looked up here). RenderError when no renderer
    works; HelperError "bad_request" without a letter or a master résumé."""
    home = Path(home)
    if folder is None:
        conn = db.connect(home / "data" / "jobs.db")
        try:
            folder = store.job_folder(conn, job_id)
        finally:
            conn.close()
    folder = Path(folder)
    letter = read_letter(folder)
    if letter is None:
        raise HelperError("no cover letter yet", "bad_request")
    master = resume_map.master_resume(home)
    if not master.is_file():
        raise HelperError("no master résumé to build the cover letter from", "bad_request")
    draft = folder / f".draft.{uuid.uuid4().hex[:8]}.{DOCX}"
    try:
        doc = Document(master)
        body = doc.element.body
        keep = [p._p for p in doc.paragraphs[:HEADER_PARAGRAPHS]]
        for child in list(body):
            if child not in keep and not child.tag.endswith("}sectPr"):
                body.remove(child)
        try:
            doc.styles["Normal"]
            style = "Normal"
        except KeyError:   # a template without one: the document's default
            style = None
        for i, text in enumerate(letter.split("\n\n")):
            p = doc.add_paragraph(text, style=style)
            p.paragraph_format.space_after = GAP
            if i == 0:
                p.paragraph_format.space_before = GAP
        doc.save(draft)
        (folder / STAMP).unlink(missing_ok=True)   # a render that stops halfway is never taken as current
        render.render_pdf(draft, folder / PDF)
        os.replace(draft, folder / DOCX)
        (folder / STAMP).write_text(_stamp(letter, master), encoding="ascii")
    finally:
        draft.unlink(missing_ok=True)
    return folder / PDF

