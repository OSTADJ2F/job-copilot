"""The résumé map: which blocks of the résumé tailoring may edit.

Claude classifies each block once; code then forces the safe locks whatever Claude says. The map is
kept in data/resume-map.yaml, keyed by the résumé file's sha256, so a changed résumé needs a new map.
Tailoring caches the résumé's page count there too, as Word rendered it: the top-level `pages`, with
`pages_engine: word` naming the renderer. A LibreOffice count is never cached, since its layout can differ."""
import json
import os
import re
import tempfile
from pathlib import Path

import yaml
from docx import Document

from jobflow import config
from jobflow.helper.claude import Runner, data_block
from jobflow.resume.blocks import Block, _scan, file_sha256, is_bold

ROLES = ("summary", "bullet", "skills_value", "locked")
EDITABLE_ROLES = {"summary", "bullet", "skills_value"}
HEADER_PARAS = 2       # paragraphs 0 and 1 are the name and contact lines: always locked; 2 when it looks like one
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
MAP_FILE = "resume-map.yaml"

MAP_SCHEMA = {
    "type": "object",
    "properties": {"blocks": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "editable": {"type": "boolean"},
                       "role": {"type": "string", "enum": list(ROLES)}},
        "required": ["id", "editable", "role"], "additionalProperties": False}}},
    "required": ["blocks"], "additionalProperties": False}

INSTRUCTIONS = """\
Classify each block of the user's résumé by its role:
- summary: the profile or summary paragraph or paragraphs.
- bullet: experience or project bullet points.
- skills_value: the value part of a "Label: values" skills line, not the label.
- locked: everything else, including names, contact details, headings, employers, titles, dates, \
schools, degrees, labels and links.
Set editable to true only for summary, bullet and skills_value blocks; locked blocks are never editable.
Skills lines arrive as separate blocks: a label block ("Skills: ") and a value block.
Each block says whether it is a list item ("bullet"). Bold blocks, list membership and header position are enforced afterwards in code, so classify by meaning only.
Return every block id exactly once."""


URL = re.compile(r"https?://|www\.|\b[\w-]+\.(?:com|io|dev|net|org|ca|co)\b", re.IGNORECASE)
PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
SEPARATED = re.compile(r"\s*[|•·]\s*")
SHORT = 40


def _header_like(text: str) -> bool:
    """Whether paragraph-2 text looks like a heading or contact line rather than prose."""
    s = text.strip()
    if len(s) < SHORT or "@" in s or URL.search(s) or PHONE.search(s):
        return True
    parts = [x for x in SEPARATED.split(s) if x]
    return len(parts) >= 2 and all(len(x) < SHORT for x in parts)


def forced_lock(block: Block, doc) -> tuple[str, bool] | None:
    """(why, whether --force-header may override it) for a block that can't be editable, or None. Bold and
    year locks, and paragraphs 0 and 1 (name and contact), are never overridable; a header-like paragraph 2
    is."""
    if is_bold(block, doc):
        return "it is bold", False
    if YEAR.search(block.text):
        return "it contains a year", False
    if block.para < HEADER_PARAS:
        return f"it is in paragraph {block.para}, the name or contact lines", False
    if block.para == HEADER_PARAS and _header_like(block.text):
        return ("it is in paragraph 2 and looks like a header or contact line (short, or holds an "
                "email, phone, link or separators)"), True
    return None


async def build_map(runner: Runner, resume: Path) -> dict:
    """Ask Claude for each block's role, then lock whatever it must not edit. A block Claude left out, or
    gave an unknown role, is locked; an id that is not a block is dropped."""
    resume = Path(resume)
    doc = Document(str(resume))
    blocks = _scan(doc)[0]
    listing = "\n".join(json.dumps({"id": b.id, "text": b.text, "style": b.style, "in_table": b.in_table,
                                    "bullet": b.list_id is not None}, ensure_ascii=False) for b in blocks)
    reply = await runner.run("resume_map", f"{INSTRUCTIONS}\n\n{data_block('resume_blocks', listing)}",
                             MAP_SCHEMA)
    claimed = {}
    for item in reply.get("blocks", []):
        if isinstance(item, dict):
            claimed.setdefault(item.get("id"), item)
    out = {}
    for b in blocks:
        item = claimed.get(b.id, {})
        role = item.get("role")
        editable = (role in EDITABLE_ROLES and item.get("editable") is True
                    and forced_lock(b, doc) is None)
        out[b.id] = {"editable": editable, "role": role if editable else "locked", "text": b.text}
    return {"sha256": file_sha256(resume), "blocks": out}


def map_path(home: Path) -> Path:
    return Path(home) / "data" / MAP_FILE


class MapError(ValueError):
    """The saved map is unreadable or malformed."""


REBUILD = "re-run `jf resume-map --rebuild`"


def load_map(home: Path) -> dict | None:
    """The saved map, or None when there is none. Raises MapError when the file is corrupt."""
    path = map_path(home)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise MapError(f"{path.name} cannot be read ({e}); {REBUILD}") from None
    blocks = data.get("blocks") if isinstance(data, dict) else None
    if (not isinstance(data.get("sha256") if isinstance(data, dict) else None, str)
            or not isinstance(blocks, dict)
            or not all(isinstance(b, dict) and isinstance(b.get("editable"), bool)
                       and isinstance(b.get("role"), str) and isinstance(b.get("text"), str)
                       for b in blocks.values())):
        raise MapError(f"{path.name} is not a valid résumé map; {REBUILD}")
    return data


def save_map(home: Path, resume_map: dict) -> None:
    """Write the map atomically: a temp file in the same folder, then os.replace."""
    path = map_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            yaml.safe_dump(resume_map, f, sort_keys=False, allow_unicode=True)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def is_current(resume_map: dict | None, resume: Path) -> bool:
    return bool(resume_map) and resume_map.get("sha256") == file_sha256(resume)


def master_resume(home: Path) -> Path:
    """The master résumé: profile `resumes.default` (relative to data/) when it is a .docx, else
    data/resumes/resume.docx. The template's default is a .pdf, which cannot be tailored."""
    data = Path(home) / "data"
    try:
        raw = config._read_yaml(data / "profile.yaml")
    except (config.ConfigError, OSError, UnicodeDecodeError):
        raw = None
    if isinstance(raw, dict):
        chosen = config.Profile(raw).get("resumes.default")
        if isinstance(chosen, str) and chosen.lower().endswith(".docx"):
            return data / chosen
    return data / "resumes" / "resume.docx"


PAGES_ENGINE = "word"   # only Word's page count is cached; LibreOffice's is measured fresh each time


def get_pages(resume_map: dict | None) -> int | None:
    """The résumé's page count as Word rendered it, cached in its map, or None."""
    m = resume_map or {}
    pages = m.get("pages")
    if m.get("pages_engine") != PAGES_ENGINE or not isinstance(pages, int) or isinstance(pages, bool):
        return None
    return pages if pages > 0 else None


def set_pages(home: Path, sha: str, pages: int) -> None:
    """Cache Word's page count of the résumé whose sha256 is `sha` in its saved map (atomically), as `pages` with
    `pages_engine: word`. A map made for another résumé since then is left alone."""
    current = load_map(home)
    if current is not None and current.get("sha256") == sha:
        current.update(pages=pages, pages_engine=PAGES_ENGINE)
        save_map(home, current)


def set_editable(resume_map: dict, resume: Path, block_id: str, editable: bool,
                 force_header: bool = False) -> None:
    """Change one entry by hand. Raises KeyError for an unknown id and ValueError when a lock refuses.
    Bold, year and paragraph 0-1 locks never give way; a header-like paragraph 2 does with `force_header`.
    A block unlocked by hand that has no editable role gets the role "manual"."""
    entry = resume_map["blocks"][block_id]
    if editable:
        doc = Document(str(resume))
        block = next((b for b in _scan(doc)[0] if b.id == block_id), None)
        if block is None:
            raise KeyError(block_id)
        lock = forced_lock(block, doc)
        if lock and not (lock[1] and force_header):
            why, overridable = lock
            hint = "; pass --force-header to unlock it" if overridable else " and that cannot be overridden"
            raise ValueError(f"{block_id} stays locked: {why}{hint}")
        if entry["role"] not in EDITABLE_ROLES:
            entry["role"] = "manual"
    else:
        entry["role"] = "locked"
    entry["editable"] = editable
