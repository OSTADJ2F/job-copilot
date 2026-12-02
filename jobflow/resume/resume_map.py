"""The résumé map: which blocks of the résumé tailoring may edit.

Claude classifies each block once; code then forces the safe locks whatever Claude says. The map is
kept in data/resume-map.yaml, keyed by the résumé file's sha256, so a changed résumé needs a new map."""
import json
import os
import re
import tempfile
from pathlib import Path

import yaml
from docx import Document

from jobflow.helper.claude import Runner, data_block
from jobflow.resume.blocks import Block, _scan, file_sha256, is_bold

ROLES = ("summary", "bullet", "skills_value", "locked")
EDITABLE_ROLES = {"summary", "bullet", "skills_value"}
HEADER_PARAS = 2       # paragraphs 0..2 are the name and contact lines: always locked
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
Return every block id exactly once."""


def forced_lock(block: Block, doc) -> str | None:
    """Why this block can never be editable, or None."""
    if is_bold(block, doc):
        return "it is bold"
    if block.para <= HEADER_PARAS:
        return "it is in the name and contact lines"
    if YEAR.search(block.text):
        return "it contains a year"
    return None


async def build_map(runner: Runner, resume: Path) -> dict:
    """Ask Claude for each block's role, then lock whatever it must not edit. A block Claude left out, or
    gave an unknown role, is locked; an id that is not a block is dropped."""
    resume = Path(resume)
    doc = Document(str(resume))
    blocks = _scan(doc)[0]
    listing = "\n".join(json.dumps({"id": b.id, "text": b.text, "style": b.style, "in_table": b.in_table},
                                   ensure_ascii=False) for b in blocks)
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


def load_map(home: Path) -> dict | None:
    try:
        text = map_path(home).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    data = yaml.safe_load(text)
    return data if isinstance(data, dict) else None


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


def set_editable(resume_map: dict, resume: Path, block_id: str, editable: bool) -> None:
    """Change one entry by hand. Raises KeyError for an unknown id and ValueError when a forced lock
    refuses. A block Claude had locked gets the role its place suggests: bullet in a list, else summary."""
    entry = resume_map["blocks"][block_id]
    if editable:
        doc = Document(str(resume))
        block = next(b for b in _scan(doc)[0] if b.id == block_id)
        why = forced_lock(block, doc)
        if why:
            raise ValueError(f"{block_id} stays locked: {why}")
        if entry["role"] not in EDITABLE_ROLES:
            entry["role"] = "bullet" if block.list_id else "summary"
    else:
        entry["role"] = "locked"
    entry["editable"] = editable
