"""Cover letters (spec §6.5). Claude writes one from the posting, the profile's facts and the tailored résumé: under
250 words, specific to the company and role, no clichés, nothing the sources don't support. The whole letter is
fact-checked with tailoring's fact-check, as one edit of the block "cover"; flagged claims get one rewrite, and a
letter still flagged (or unclear) is never saved. The letter is <job folder>/cover-letter.md (plain paragraphs);
cover_pdf builds cover-letter.pdf from the master résumé's name and contact lines plus the letter, for a file field.

Blocking work (reading the .docx, building and rendering the PDF) is for worker threads; write_cover looks the job
up first, on the calling thread, and never touches SQLite afterwards."""
import asyncio
import hashlib
import json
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

from jobflow import config, db
from jobflow.helper import store
from jobflow.helper.app import HelperError
from jobflow.helper.claude import ClaudeTaskError, Runner
from jobflow.resume import render, resume_map
from jobflow.resume.blocks import file_sha256, plain_text
from jobflow.resume.cover_prompts import COVER_SCHEMA, rewrite_prompt, too_long, write_prompt
from jobflow.resume.tailor import DOCX as TAILORED_DOCX
from jobflow.resume.tailor import UNCLEAR, fact_check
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
    """Line ends as \\n and no trailing whitespace on a line or at either end, nothing else: a blank line is a new
    paragraph and a single line break stays a line break (also in the PDF)."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip()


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
    # the checker's sources are the master résumé and the profile's facts; the job is shown apart, as context
    about = f"{job['title']} at {job['company']}" + (f", {job['location']}" if job["location"] else "")
    check = (runner, profile, master_text, about)
    prompt = write_prompt(posting, job["digest"] or "", resume, facts)
    text = await _write(runner, prompt, "cover")
    flagged = await _flags(*check, text)
    if flagged:
        log.info("cover letter for job %s: rewriting without %d flagged claims", job_id, len(flagged))
        text = await _write(runner, rewrite_prompt(text, flagged, posting, master_text, facts), "cover_rewrite")
        if await _flags(*check, text):
            raise CoverUnsupportedError()
    await asyncio.to_thread(save_letter, folder, text)
    return text


async def _flags(runner: Runner, profile: str, sources: str, about: str, text: str) -> list[str]:
    """Every claim of the letter the fact-check flags. A reply it can't trust is checked once more; unclear twice
    raises CoverUnsupportedError (nothing is rewritten on a guess)."""
    for _ in range(2):
        found = await fact_check(runner, [{"block_id": BLOCK, "new_text": text}], {"blocks": {BLOCK: {"text": ""}}},
                                 profile, sources, all_claims=True, context=about)
        claims = found.get(BLOCK, [])
        if claims != [UNCLEAR]:
            return claims
    raise CoverUnsupportedError()


def _stamp(letter: str, master: Path, identity: dict) -> str:
    key = json.dumps([letter, file_sha256(master), identity], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _fold(s: str) -> str:
    return " ".join(s.split()).casefold()


def _identity(home: Path) -> dict:
    """The profile's name and contact details (strings; "" when unset): name, email, phone, place, linkedin."""
    try:
        raw = config._read_yaml(Path(home) / "data" / "profile.yaml")
    except (config.ConfigError, OSError, UnicodeDecodeError):
        raw = None
    profile = config.Profile(raw if isinstance(raw, dict) else {})

    def get(path: str) -> str:
        v = profile.get(path)
        return " ".join(v.split()) if isinstance(v, str) else ""

    place = ", ".join(p for p in (get("identity.city"), get("identity.region")) if p)
    return {"name": " ".join(p for p in (get("identity.first_name"), get("identity.last_name")) if p),
            "email": get("identity.email"), "phone": get("identity.phone"), "place": place,
            "linkedin": get("links.linkedin")}


def pdf_is_current(home: Path, folder: Path) -> bool:
    """cover-letter.pdf was built from the saved letter and the master résumé as they are now (cover-letter.sha
    names them): an edit or a changed master makes it stale. Modification times are too coarse to tell."""
    folder = Path(folder)
    letter, master = read_letter(folder), resume_map.master_resume(home)
    try:
        return (letter is not None and master.is_file() and (folder / PDF).is_file()
                and (folder / STAMP).read_text(encoding="ascii").strip() == _stamp(letter, master, _identity(home)))
    except OSError:
        return False


def _add_header(doc, identity: dict, heading, normal) -> None:
    """The name (in the master's first paragraph's style when that is a heading or Title, else bold) and a contact
    line (email, phone, place, LinkedIn: whichever the profile has), as the first paragraphs of the copy."""
    if identity["name"]:
        p = doc.add_paragraph(style=heading or normal)
        run = p.add_run(identity["name"])
        if heading is None:
            run.bold, run.font.size = True, Pt(16)
    contact = " · ".join(identity[k] for k in ("email", "phone", "place", "linkedin") if identity[k])
    if contact:
        doc.add_paragraph(contact, style=normal)


def cover_pdf(home: Path, job_id: int, folder: Path | None = None) -> Path:
    """Builds <job folder>/cover-letter.pdf: a copy of the master résumé with its name and contact lines (the first
    two paragraphs, when the first holds the profile's full name; else a name and a contact line made from the
    profile's identity, in the copy) and its final section properties (page size and margins) kept, everything else
    in the body removed, and the letter's paragraphs added in the Normal style (a single line break inside a
    paragraph stays a line break). cover-letter.docx is kept beside it. Blocking:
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
        identity = _identity(home)
        first = doc.paragraphs[0] if doc.paragraphs else None
        master_header = bool(identity["name"] and first is not None and _fold(identity["name"]) in _fold(first.text))
        keep = [p._p for p in doc.paragraphs[:HEADER_PARAGRAPHS]] if master_header else []
        heading = first.style if first is not None and (first.style.name == "Title" or first.style.name.startswith("Heading")) else None
        for child in list(doc.element.body):
            if child not in keep and not child.tag.endswith("}sectPr"):
                doc.element.body.remove(child)
        try:
            normal = doc.styles["Normal"]
        except KeyError:   # a template without one: the document's default
            normal = None
        if not master_header:
            _add_header(doc, identity, heading, normal)
        for i, text in enumerate(re.split(r"\n\s*\n", letter)):
            p = doc.add_paragraph(text, style=normal)
            p.paragraph_format.space_after = GAP
            if i == 0:
                p.paragraph_format.space_before = GAP
        doc.save(draft)
        (folder / STAMP).unlink(missing_ok=True)   # a render that stops halfway is never taken as current
        render.render_pdf(draft, folder / PDF)
        os.replace(draft, folder / DOCX)
        (folder / STAMP).write_text(_stamp(letter, master, identity), encoding="ascii")
    finally:
        draft.unlink(missing_ok=True)
    return folder / PDF

