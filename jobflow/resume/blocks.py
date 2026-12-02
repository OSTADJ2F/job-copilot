"""Résumé blocks: a .docx split into addressable text blocks, and edits that change only their text.

A block is a maximal group of adjacent runs with the same formatting in one paragraph. Its id is
"p{paragraph}.r{first}-{last}":
- paragraphs are counted in document order: body paragraphs, table-cell paragraphs (nested tables
  included) and those in content controls or custom XML, as they appear;
- runs are the paragraph's own (direct-child) w:r elements. Runs inside a hyperlink are not counted.
  A hyperlink, a complex field (fldChar begin to its matching end, such as a HYPERLINK field) and a
  font symbol are never in a block, so an edit can't touch them.
Text boxes are not blocks (tailoring doesn't edit them), but plain_text includes their text.

Edits replace only text (w:t, plus the hyphen and symbol elements that stood for characters), so fonts,
tabs, breaks, hyperlinks, fields and every other part of the file stay as they are. The source file is
only ever read."""
import hashlib
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

P, R, T, PPR, RPR, VAL = qn("w:p"), qn("w:r"), qn("w:t"), qn("w:pPr"), qn("w:rPr"), qn("w:val")
TBL, SYM, FLDCHAR, TXBX = qn("w:tbl"), qn("w:sym"), qn("w:fldChar"), qn("w:txbxContent")
MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
# Where paragraphs sit besides the body itself: tables, rows, cells, content controls and custom XML.
CONTAINERS = {TBL, qn("w:tr"), qn("w:tc"), qn("w:sdt"), qn("w:sdtContent"), qn("w:customXml")}
# Layout elements inside a run, and the character each stands for in a block's text.
SEPARATORS = {qn("w:tab"): "\t", qn("w:ptab"): "\t", qn("w:br"): "\n", qn("w:cr"): "\n"}
# Elements that stand for a character; an edit replaces them with the text it is given.
HYPHENS = {qn("w:noBreakHyphen"): "‑", qn("w:softHyphen"): "­"}
ON = ("", "1", "true", "on")   # a toggle's w:val when it is on (no w:val means on)
TOGGLES = (("b", "bold"), ("i", "italic"), ("strike", "strike"), ("caps", "caps"), ("smallCaps", "smallCaps"))
# (fmt key, rPr child, attributes read in turn, value when it has none of them, value meaning off)
VALUED = (("rStyle", "rStyle", ("val",), "", ""), ("underline", "u", ("val",), "single", "none"),
          ("vertAlign", "vertAlign", ("val",), "", "baseline"), ("highlight", "highlight", ("val",), "", "none"),
          ("font", "rFonts", ("ascii", "hAnsi", "asciiTheme"), "", ""), ("sz", "sz", ("val",), "", ""),
          ("color", "color", ("val", "themeColor"), "", ""))


@dataclass(frozen=True)
class Block:
    """One block. `fmt` is its runs' formatting from w:rPr, ";"-joined: `bold`, `italic`, `strike`, `caps`
    and `smallCaps` when on, then `rStyle=`, `underline=`, `vertAlign=`, `highlight=`, `font=`, `sz=`
    (half-points) and `color=` when set ("" for none). A character style named by `rStyle=` isn't
    expanded: use is_bold for bold. `list_id` is "{numId}@p{the list's first paragraph}" for a bullet
    (see _list_ids), else None."""
    id: str
    para: int
    runs: tuple[int, int]
    text: str
    style: str
    in_table: bool
    list_id: str | None
    fmt: str


def _paragraphs(container) -> list[tuple]:
    """Every w:p in document order, each with whether it sits in a table."""
    out = []

    def walk(el, in_table: bool) -> None:
        for child in el:
            if child.tag == P:
                out.append((child, in_table))
            elif child.tag in CONTAINERS:
                walk(child, in_table or child.tag == TBL)

    walk(container, False)
    return out


def _val(el, *path: str) -> str | None:
    """The w:val of the element at `path` (tag names under `el`), or None."""
    found = el.find("/".join(qn(f"w:{tag}") for tag in path))
    return None if found is None else found.get(VAL)


def _find_all(el, tag: str):
    """The outermost descendants of `el` with `tag`, in order. mc:Fallback copies and the inside of text
    boxes are skipped."""
    for child in el:
        if child.tag == tag:
            yield child
        elif child.tag not in (MC_FALLBACK, TXBX):
            yield from _find_all(child, tag)


def _symbol(sym) -> str | None:
    """A w:sym's character when w:char is a plain Unicode code point; None for a font symbol."""
    try:
        code = int(sym.get(qn("w:char")) or "", 16)
    except ValueError:
        return None
    return chr(code) if 0x20 <= code <= 0x10FFFF and not 0xD800 <= code <= 0xF8FF else None


def _char(el) -> str:
    """The text a run's child stands for ("" for anything else)."""
    if el.tag == T:
        return el.text or ""
    if el.tag == SYM:
        return _symbol(el) or ""
    return SEPARATORS.get(el.tag) or HYPHENS.get(el.tag, "")


def _run_text(run) -> str:
    return "".join(_char(el) for el in run)


def _shows_text(wrapper) -> bool:
    return any((t.text or "").strip() for t in _find_all(wrapper, T))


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
    parts = [name for tag, name in TOGGLES if _prop(rpr, tag, "val") in ON]
    for key, tag, attrs, bare, off in VALUED:
        value = _prop(rpr, tag, *attrs)
        value = bare if value == "" else value
        if value and value != off:
            parts.append(f"{key}={value}")
    return ";".join(parts)


def is_bold(block: Block, doc) -> bool:
    """Whether a block shows bold: w:b on its runs, or their character style (following basedOn in
    styles.xml) sets it. `doc` is the python-docx Document the block was read from."""
    tokens = block.fmt.split(";")
    if "bold" in tokens:
        return True
    style_id = next((tok.removeprefix("rStyle=") for tok in tokens if tok.startswith("rStyle=")), None)
    seen = set()
    while style_id and style_id not in seen:
        seen.add(style_id)
        style = doc.styles.element.get_by_id(style_id)
        if style is None:
            return False
        rpr = style.find(RPR)
        bold = None if rpr is None else _prop(rpr, "b", "val")
        if bold is not None:
            return bold in ON
        style_id = _val(style, "basedOn")
    return False


def _groups(p, depth: int) -> tuple[list[tuple[int, int, str]], int]:
    """(first run, last run, fmt) of each block in paragraph `p`, and the open-field depth after it (a field
    can span paragraphs). A run that shows no text (a tab, a break, a blank or empty run) joins the block
    around it and is left out between two blocks. A wrapper that shows text (a hyperlink), the runs of a
    complex field from its begin to its matching end, and a run holding a font symbol end the block
    before them and are never in one."""
    groups: list[list] = []
    index, extend = -1, False
    for child in p:
        if child.tag == PPR:
            continue
        in_field = depth > 0
        kinds = [f.get(qn("w:fldCharType")) for f in _find_all(child, FLDCHAR)]
        for kind in kinds:
            if kind == "begin":
                depth += 1
            elif kind == "end" and depth:
                depth -= 1
        is_run = child.tag == R
        if is_run:
            index += 1
        if in_field or kinds or (is_run and any(_symbol(s) is None for s in child.findall(SYM))):
            extend = False
        elif not is_run:
            extend = extend and not _shows_text(child)
        elif _run_text(child).strip():
            fmt = _fmt(child)
            if extend and groups[-1][2] == fmt:
                groups[-1][1] = index
            else:
                groups.append([index, index, fmt])
            extend = True
    return [(first, last, fmt) for first, last, fmt in groups], depth


def _list_ids(paras: list[tuple]) -> list[str | None]:
    """Each paragraph's bullet list: adjacent paragraphs in one parent with the same w:numPr/w:numId, level
    and style form one list, named "{numId}@p{its first paragraph}". Word gives every bullet list in a
    document the same numId, so the numId alone can't tell one job's bullets from the next job's.
    A paragraph that holds a section break (w:pPr/w:sectPr) is in no list, so no reorder moves it."""
    ids: list[str | None] = []
    previous = None
    for i, (p, _) in enumerate(paras):
        num_id = _val(p, "pPr", "numPr", "numId")
        if num_id in (None, "0") or p.find(f"{PPR}/{qn('w:sectPr')}") is not None:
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
    blocks, depth = [], 0
    for i, ((p, in_table), list_id) in enumerate(zip(paras, _list_ids(paras))):
        style_id = _val(p, "pPr", "pStyle")
        style = default_name if style_id is None else names.get(style_id, style_id)
        runs = p.findall(R)
        groups, depth = _groups(p, depth)
        for first, last, fmt in groups:
            text = "".join(_run_text(r) for r in runs[first:last + 1])
            blocks.append(Block(f"p{i}.r{first}-{last}", i, (first, last), text, style, in_table, list_id, fmt))
    return blocks, [p for p, _ in paras]


def extract_blocks(path: Path) -> list[Block]:
    return _scan(Document(str(path)))[0]


def _lines(container) -> list[str]:
    """One line per paragraph, each followed by the lines of the text boxes it anchors."""
    lines = []
    for p, _ in _paragraphs(container):
        lines.append("".join(_run_text(r) for r in _find_all(p, R)))
        for box in _find_all(p, TXBX):
            lines.extend(_lines(box))
    return lines


def plain_text(path: Path) -> str:
    """Each paragraph's full text (hyperlinks and field results included) in document order, followed by
    the text of any text box it anchors, joined by newlines."""
    return "\n".join(_lines(Document(str(path)).element.body))


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _set_text(runs: list, text: str, block_id: str) -> None:
    """Put `text` in a block's runs. The block's tabs and breaks are layout and stay: `text` must have the
    same tabs/newlines in the same order, else ValueError. Each piece between them replaces the text
    between the same elements: it goes in that stretch's first w:t (one is added when there is none),
    its other w:t are emptied, and its hyphen and symbol elements are removed, since `text` carries
    those as characters."""
    stretches: list[list] = [[]]
    separators = []
    for run in runs:
        for el in run:
            if el.tag in SEPARATORS:
                separators.append(el)
                stretches.append([])
            elif el.tag in (T, SYM) or el.tag in HYPHENS:
                stretches[-1].append(el)
    if re.findall(r"[\t\n]", text) != [SEPARATORS[s.tag] for s in separators]:
        raise ValueError(f"separators differ: the new text for {block_id} must keep its tabs and line breaks")
    for i, (els, piece) in enumerate(zip(stretches, re.split(r"[\t\n]", text))):
        target = next((el for el in els if el.tag == T), None)
        if target is None and piece:
            target = OxmlElement("w:t")
            if els:
                els[0].addprevious(target)
            elif i:
                separators[i - 1].addnext(target)
            else:
                separators[0].addprevious(target)
        if target is not None:
            target.text = piece
            target.set(qn("xml:space"), "preserve")
        for el in els:
            if el.tag != T:
                el.getparent().remove(el)
            elif el is not target:
                el.text = ""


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
    part is copied byte for byte, into a temporary file that then replaces `dst`; `src` is never written.
    Raises ValueError for an unknown block id, a reorder that isn't bullets of one list, an edit whose
    tabs or breaks differ from its block's, or `dst` being `src`."""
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
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f, zipfile.ZipFile(f, "w") as zout, zipfile.ZipFile(src) as zin:
            for item in zin.infolist():
                zout.writestr(item, doc.part.blob if item.filename == name else zin.read(item))
        os.replace(tmp, dst)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
