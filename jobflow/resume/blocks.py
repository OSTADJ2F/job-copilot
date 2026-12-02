"""Résumé blocks: a .docx split into addressable text blocks, and edits that change only their text.

A block is a maximal group of adjacent runs with the same formatting in one paragraph. Its id is
"p{paragraph}.r{first}-{last}":
- paragraphs are counted in document order: body paragraphs and table-cell paragraphs (nested tables
  included), as they appear;
- runs are the paragraph's own (direct-child) w:r elements. Runs inside a hyperlink are neither counted
  nor part of a block, so an edit can't touch a link.

Edits replace only w:t text, so fonts, tabs, breaks, hyperlinks and every other part of the file stay as
they are. The source file is only ever read."""
import hashlib
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

P, R, T, PPR, RPR, VAL = qn("w:p"), qn("w:r"), qn("w:t"), qn("w:pPr"), qn("w:rPr"), qn("w:val")
TBL = qn("w:tbl")
# Where paragraphs sit besides the body itself: tables, their rows and cells, and content controls.
CONTAINERS = {TBL, qn("w:tr"), qn("w:tc"), qn("w:sdt"), qn("w:sdtContent")}
# Layout elements inside a run, and the character each stands for in a block's text.
SEPARATORS = {qn("w:tab"): "\t", qn("w:br"): "\n", qn("w:cr"): "\n"}


@dataclass(frozen=True)
class Block:
    """One block. `fmt` is its runs' formatting, read from w:rPr: ";"-joined `bold`, `italic`,
    `underline=`, `font=`, `sz=` (half-points) and `color=`, each only when set ("" for plain text).
    `list_id` is "{numId}@p{the list's first paragraph}" for a bullet (see _list_ids), else None."""
    id: str
    para: int
    runs: tuple[int, int]
    text: str
    style: str
    in_table: bool
    list_id: str | None
    fmt: str


def _paragraphs(body) -> list[tuple]:
    """Every w:p in document order, each with whether it sits in a table."""
    out = []

    def walk(el, in_table: bool) -> None:
        for child in el:
            if child.tag == P:
                out.append((child, in_table))
            elif child.tag in CONTAINERS:
                walk(child, in_table or child.tag == TBL)

    walk(body, False)
    return out


def _val(el, *path: str) -> str | None:
    """The w:val of the element at `path` (tag names under `el`), or None."""
    found = el.find("/".join(qn(f"w:{tag}") for tag in path))
    return None if found is None else found.get(VAL)


def _run_text(run) -> str:
    return "".join((el.text or "") if el.tag == T else SEPARATORS.get(el.tag, "") for el in run)


def _all_runs(el):
    """Every run of a paragraph, those inside hyperlinks, fields and other wrappers included."""
    for child in el:
        if child.tag == R:
            yield child
        elif child.tag != PPR:
            yield from _all_runs(child)


def _shows_text(wrapper) -> bool:
    return any((t.text or "").strip() for t in wrapper.iter(T))


def _prop(rpr, tag: str, *attrs: str) -> str | None:
    """The first of `attrs` set on rPr's `tag` child: "" when it has none of them, None when it is absent."""
    el = rpr.find(qn(f"w:{tag}"))
    if el is None:
        return None
    return next((v for a in attrs if (v := el.get(qn(f"w:{a}")))), "")


def _fmt(run) -> str:
    rpr = run.find(RPR)
    if rpr is None:
        return ""
    parts = [name for tag, name in (("b", "bold"), ("i", "italic"))
             if _prop(rpr, tag, "val") in ("", "1", "true", "on")]
    underline = _prop(rpr, "u", "val")
    if underline not in (None, "none"):
        parts.append(f"underline={underline or 'single'}")
    for key, tag, attrs in (("font", "rFonts", ("ascii", "hAnsi", "asciiTheme")), ("sz", "sz", ("val",)),
                            ("color", "color", ("val", "themeColor"))):
        if value := _prop(rpr, tag, *attrs):
            parts.append(f"{key}={value}")
    return ";".join(parts)


def _groups(p) -> list[tuple[int, int, str]]:
    """(first run, last run, fmt) of each block in paragraph `p`. A run that shows no text (a tab, a break,
    a blank or empty run) joins the block around it and is left out between two blocks; a hyperlink or
    other wrapper that shows text ends the block before it."""
    groups: list[list] = []
    index, extend = -1, False
    for child in p:
        if child.tag == R:
            index += 1
            if not _run_text(child).strip():
                continue
            fmt = _fmt(child)
            if extend and groups[-1][2] == fmt:
                groups[-1][1] = index
            else:
                groups.append([index, index, fmt])
            extend = True
        elif child.tag != PPR and _shows_text(child):
            extend = False
    return [(first, last, fmt) for first, last, fmt in groups]


def _list_ids(paras: list[tuple]) -> list[str | None]:
    """Each paragraph's bullet list: adjacent paragraphs in one parent with the same w:numPr/w:numId, level
    and style form one list, named "{numId}@p{its first paragraph}". Word gives every bullet list in a
    document the same numId, so the numId alone can't tell one job's bullets from the next job's."""
    ids: list[str | None] = []
    previous = None
    for i, (p, _) in enumerate(paras):
        num_id = _val(p, "pPr", "numPr", "numId")
        if num_id in (None, "0"):
            ids.append(None)
            previous = None
            continue
        key = (p.getparent(), num_id, _val(p, "pPr", "numPr", "ilvl") or "0", _val(p, "pPr", "pStyle"))
        ids.append(ids[-1] if key == previous else f"{num_id}@p{i}")
        previous = key
    return ids


def _scan(doc) -> tuple[list[Block], list]:
    """The document's blocks, and its paragraph elements by index."""
    paras = _paragraphs(doc.element.body)
    names = {s.style_id: s.name for s in doc.styles if s.type == WD_STYLE_TYPE.PARAGRAPH}
    default = doc.styles.default(WD_STYLE_TYPE.PARAGRAPH)
    default_name = default.name if default is not None else "Normal"
    blocks = []
    for i, ((p, in_table), list_id) in enumerate(zip(paras, _list_ids(paras))):
        style_id = _val(p, "pPr", "pStyle")
        style = default_name if style_id is None else names.get(style_id, style_id)
        runs = p.findall(R)
        for first, last, fmt in _groups(p):
            text = "".join(_run_text(r) for r in runs[first:last + 1])
            blocks.append(Block(f"p{i}.r{first}-{last}", i, (first, last), text, style, in_table, list_id, fmt))
    return blocks, [p for p, _ in paras]


def extract_blocks(path: Path) -> list[Block]:
    return _scan(Document(str(path)))[0]


def plain_text(path: Path) -> str:
    """Each paragraph's full text (hyperlinks included), in document order, joined by newlines."""
    paras = _paragraphs(Document(str(path)).element.body)
    return "\n".join("".join(_run_text(r) for r in _all_runs(p)) for p, _ in paras)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _set_text(runs: list, text: str, block_id: str) -> None:
    """Put `text` in a block's runs, changing only w:t. The block's tabs and breaks are layout and stay:
    - when `text` has the same tabs/newlines in the same order, each piece fills the first w:t between
      the same tab/break elements (one is added after the tab/break when there is none);
    - when it has none, all of it goes in the block's first w:t, and the tabs/breaks stay where they are;
    - anything else raises ValueError.
    Every other w:t is emptied."""
    segments: list[list] = [[]]
    separators = []
    for run in runs:
        for el in run:
            if el.tag == T:
                segments[-1].append(el)
            elif el.tag in SEPARATORS:
                separators.append(el)
                segments.append([])
    given = re.findall(r"[\t\n]", text)
    if not given:
        segments, pieces = [[t for segment in segments for t in segment]], [text]
    elif given == [SEPARATORS[s.tag] for s in separators]:
        pieces = re.split(r"[\t\n]", text)
    else:
        raise ValueError(f"the new text for {block_id} must keep its tabs and line breaks in order, or have none")
    for i, (ts, piece) in enumerate(zip(segments, pieces)):
        if not ts:
            if not piece:
                continue
            ts = [OxmlElement("w:t")]
            if i:
                separators[i - 1].addnext(ts[0])
            else:
                separators[0].addprevious(ts[0])
        ts[0].text = piece
        ts[0].set(qn("xml:space"), "preserve")
        for t in ts[1:]:
            t.text = ""


def _check_reorder(blocks: list[Block]) -> None:
    ids = [b.id for b in blocks]
    if len({b.para for b in blocks}) < len(blocks):
        raise ValueError(f"a reorder names one paragraph twice: {ids}")
    lists = {b.list_id for b in blocks}
    if None in lists or len(lists) > 1:
        raise ValueError(f"a reorder may only move bullets of one list: {ids}")


def _reorder(wanted: list) -> None:
    """Put the paragraph elements `wanted` (one parent) into the places they hold now, in the order given."""
    parent = wanted[0].getparent()
    places = sorted(parent.index(p) for p in wanted)
    for p in wanted:
        parent.remove(p)
    for place, p in zip(places, wanted):
        parent.insert(place, p)


def apply_edits(src: Path, dst: Path, edits: dict[str, str], reorders: list[list[str]]) -> None:
    """Write `src` to `dst` with `edits` ({block id: new text}, see _set_text) and `reorders` applied.
    Each reorder lists blocks of bullets from one list, in their new order; their whole paragraphs move
    among the places those paragraphs hold. Ids are those of `src`. Every zip entry but the main document
    part is copied byte for byte; `src` is never written. Raises ValueError for an unknown block id, a
    reorder that isn't bullets of one list, an edit that changes a block's tabs or breaks, or `dst` being
    `src`."""
    src, dst = Path(src), Path(dst)
    if dst.exists() and dst.samefile(src):
        raise ValueError("apply_edits never writes over its source résumé")
    doc = Document(str(src))
    blocks, paras = _scan(doc)
    by_id = {b.id: b for b in blocks}

    def block(block_id: str) -> Block:
        if block_id not in by_id:
            raise ValueError(f"unknown block id: {block_id}")
        return by_id[block_id]

    for block_id, text in edits.items():
        b = block(block_id)
        _set_text(paras[b.para].findall(R)[b.runs[0]:b.runs[1] + 1], text, block_id)
    for ids in reorders:
        moved = [block(i) for i in ids]
        _check_reorder(moved)
        if moved:
            _reorder([paras[b.para] for b in moved])
    name = doc.part.partname.membername
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, doc.part.blob if item.filename == name else zin.read(item))
