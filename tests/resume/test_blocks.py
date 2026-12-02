"""Résumé blocks: extraction in document order, plain text, formatting-safe edits and bullet reorders."""
import hashlib
import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import RGBColor

from jobflow.resume.blocks import apply_edits, extract_blocks, file_sha256, is_bold, plain_text
from tests.resume.conftest import add_hyperlink, bulletize

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
      'xmlns:v="urn:schemas-microsoft-com:vml"')


def t(text: str) -> str:
    return f'<w:t xml:space="preserve">{text}</w:t>'


def r(content: str, rpr: str = "") -> str:
    return f"<w:r>{f'<w:rPr>{rpr}</w:rPr>' if rpr else ''}{content}</w:r>"


def para(*runs: str, ppr: str = "") -> str:
    return f"<w:p {NS}>{ppr}{''.join(runs)}</w:p>"


def fld(kind: str) -> str:
    return r(f'<w:fldChar w:fldCharType="{kind}"/>')


def instr(code: str) -> str:
    return r(f'<w:instrText xml:space="preserve"> {code} </w:instrText>')


def xml_docx(path: Path, *body: str) -> Path:
    """A document whose body holds the given block-level XML (each declaring NS), in order."""
    doc = Document()
    for xml in body:
        doc.element.body.sectPr.addprevious(parse_xml(xml))
    doc.save(path)
    return path


def blocks_of(path: Path, para: int) -> list[tuple[str, str]]:
    return [(b.id, b.text) for b in extract_blocks(path) if b.para == para]


def para_starting(path: Path, prefix: str) -> int:
    return next(i for i, line in enumerate(plain_text(path).split("\n")) if line.startswith(prefix))


def value_block(path: Path, label: str):
    return [b for b in extract_blocks(path) if b.para == para_starting(path, label)][1]


def paragraph_of(path: Path, prefix: str):
    return next(p for p in Document(str(path)).paragraphs if p.text.startswith(prefix))


def make_layout_docx(path: Path) -> Path:
    """Tabs, breaks, blank runs and hyperlinks in the places a résumé puts them."""
    doc = Document()
    p = doc.add_paragraph()                       # p0: a tab run between two blocks
    p.add_run("Acme").bold = True
    p.add_run().add_tab()
    p.add_run("2019")
    doc.add_paragraph().add_run("Engineer\tToronto")   # p1: a tab inside one run (w:t, w:tab, w:t)
    doc.add_paragraph().add_run().add_tab()       # p2: only a tab, so no block
    p = doc.add_paragraph()                       # p3: a break run inside a block
    p.add_run("Line one")
    p.add_run().add_break()
    p.add_run("line two")
    p = doc.add_paragraph()                       # p4: a blank bold run inside a plain block
    p.add_run("Python")
    p.add_run(" ").bold = True
    p.add_run("Go")
    p = doc.add_paragraph()                       # p5: hyperlinks end blocks
    p.add_run("See ")
    add_hyperlink(p, "repo", "https://example.test/repo")
    p.add_run(" and ")
    add_hyperlink(p, "docs", "https://example.test/docs")
    doc.add_paragraph().add_run("\tIndented")     # p6: a block whose first run starts with a tab
    doc.save(path)
    return path


@pytest.fixture
def layout(tmp_path) -> Path:
    return make_layout_docx(tmp_path / "layout.docx")


def test_skills_line_splits_label_and_value(docx):
    label, value = [b for b in extract_blocks(docx) if b.para == para_starting(docx, "Languages")]
    assert (label.text, value.text) == ("Languages: ", "Python, SQL, Bash")
    assert "bold" in label.fmt.split(";") and "bold" not in value.fmt.split(";")
    assert (label.id, label.runs, value.id, value.runs) == ("p12.r0-0", (0, 0), "p12.r1-1", (1, 1))
    assert (label.style, label.in_table, label.list_id) == ("Normal", False, None)


def test_hyperlink_not_a_block_but_in_plain_text(docx):
    assert not any("GitHub" in b.text or "github.com" in b.text or "@" in b.text for b in extract_blocks(docx))
    # Runs are counted among the paragraph's own runs only: the grey runs after the first link are r0-r2.
    assert blocks_of(docx, 1) == [("p1.r0-2", " | Toronto, ON | ")]
    assert blocks_of(docx, 8) == [("p8.r0-0", "Ledger: a double-entry bookkeeping service ")]
    lines = plain_text(docx).split("\n")
    assert lines[1] == "sam@example.test | Toronto, ON | github.com/samrivera"
    assert lines[8] == "Ledger: a double-entry bookkeeping service GitHub"


def test_table_cell_paragraphs_included(docx):
    blocks = extract_blocks(docx)
    assert [(b.para, b.text) for b in blocks if b.in_table] == [(3, "Acme Payments"), (4, "2019 – 2024")]
    assert [b.para for b in blocks] == sorted(b.para for b in blocks)
    assert plain_text(docx).split("\n")[2:6] == [
        "Backend developer with five years of Python and PostgreSQL.", "Acme Payments", "2019 – 2024",
        "Built a payments API serving two million requests a day."]


def test_nested_table_paragraphs_in_document_order(tmp_path):
    doc = Document()
    doc.add_paragraph("before")
    left, right = doc.add_table(rows=1, cols=2).rows[0].cells
    left.paragraphs[0].add_run("outer A")
    left.add_table(rows=1, cols=1).cell(0, 0).paragraphs[0].add_run("inner")   # python-docx adds an empty p after it
    right.paragraphs[0].add_run("outer B")
    doc.add_paragraph("after")
    doc.save(path := tmp_path / "nested.docx")
    assert [(b.para, b.text, b.in_table) for b in extract_blocks(path)] == [
        (0, "before", False), (1, "outer A", True), (2, "inner", True), (4, "outer B", True), (5, "after", False)]
    assert plain_text(path).split("\n") == ["before", "outer A", "inner", "", "outer B", "after"]


def test_bullet_lists_are_told_apart_though_they_share_a_numid(docx):
    bullets = [b for b in extract_blocks(docx) if b.list_id]
    assert [b.para for b in bullets] == [5, 6, 7, 9, 10]
    assert {b.style for b in bullets} == {"List Paragraph"}
    assert [b.list_id for b in bullets] == ["1@p5"] * 3 + ["1@p9"] * 2


def test_bullets_in_neighbouring_table_cells_are_separate_lists(tmp_path):
    doc = Document()
    for cell, text in zip(doc.add_table(rows=1, cols=2).rows[0].cells, ("left", "right")):
        bulletize(cell.paragraphs[0]).add_run(text)
    doc.save(path := tmp_path / "cells.docx")
    assert [(b.text, b.list_id) for b in extract_blocks(path)] == [("left", "1@p0"), ("right", "1@p1")]
    with pytest.raises(ValueError, match="one list"):
        apply_edits(path, tmp_path / "out.docx", {}, [["p1.r0-0", "p0.r0-0"]])


def test_tabs_breaks_and_blank_runs(layout):
    assert [blocks_of(layout, i) for i in range(7)] == [
        [("p0.r0-0", "Acme"), ("p0.r2-2", "2019")],
        [("p1.r0-0", "Engineer\tToronto")],
        [],
        [("p3.r0-2", "Line one\nline two")],
        [("p4.r0-2", "Python Go")],
        [("p5.r0-0", "See "), ("p5.r1-1", " and ")],
        [("p6.r0-0", "\tIndented")],
    ]
    assert plain_text(layout) == ("Acme\t2019\nEngineer\tToronto\n\t\nLine one\nline two\nPython Go\n"
                                  "See repo and docs\n\tIndented")


def test_edit_value_keeps_bold_label(docx, tmp_path):
    out = tmp_path / "out.docx"
    b = value_block(docx, "Languages")
    apply_edits(docx, out, {b.id: "Python, Go"}, [])
    p = paragraph_of(out, "Languages")
    assert p.runs[0].bold and p.runs[0].text == "Languages: " and p.text.endswith("Python, Go")
    assert p.text == "Languages: Python, Go" and not p.runs[1].bold


def test_edited_text_keeps_its_edge_spaces(docx, tmp_path):
    """Word drops a w:t's leading and trailing spaces unless it has xml:space="preserve"."""
    space = qn("xml:space")
    assert paragraph_of(docx, "Languages").runs[1]._r.find(qn("w:t")).get(space) is None
    out = tmp_path / "out.docx"
    apply_edits(docx, out, {value_block(docx, "Languages").id: " Python, Go "}, [])
    value = paragraph_of(out, "Languages").runs[1]._r.find(qn("w:t"))
    assert (value.text, value.get(space)) == (" Python, Go ", "preserve")


def test_edit_keeps_hyperlink(docx, tmp_path):
    out = tmp_path / "out.docx"
    apply_edits(docx, out, {"p1.r0-2": " | Remote | ", "p8.r0-0": "Ledger: bookkeeping in Go "}, [])
    lines = plain_text(out).split("\n")
    assert lines[1] == "sam@example.test | Remote | github.com/samrivera"
    assert lines[8] == "Ledger: bookkeeping in Go GitHub"
    contact = paragraph_of(out, "sam@example.test")
    assert [r.text for r in contact.runs] == [" | Remote | ", "", ""]   # the first run gets the text
    assert all(r.font.color.rgb == RGBColor(0x59, 0x59, 0x59) for r in contact.runs)
    assert contact.runs[0]._r.find(qn("w:t")).get(qn("xml:space")) == "preserve"
    assert [(h.text, h.url) for h in contact.hyperlinks] == [
        ("sam@example.test", "mailto:sam@example.test"), ("github.com/samrivera", "https://github.com/samrivera")]
    heading = paragraph_of(out, "Ledger")
    assert heading.runs[0].bold and [(h.text, h.url) for h in heading.hyperlinks] == [
        ("GitHub", "https://github.com/samrivera/ledger")]


def test_master_never_changes_and_only_the_document_part_does(docx, tmp_path):
    sha, out = file_sha256(docx), tmp_path / "out.docx"
    assert sha == hashlib.sha256(docx.read_bytes()).hexdigest()
    edit = value_block(docx, "Skills")
    apply_edits(docx, out, {edit.id: "Python, Go"}, [])
    assert file_sha256(docx) == sha
    with zipfile.ZipFile(docx) as a, zipfile.ZipFile(out) as b:
        assert a.namelist() == b.namelist()
        assert [n for n in a.namelist() if a.read(n) != b.read(n)] == ["word/document.xml"]
    before = {b.id: b for b in extract_blocks(docx)}
    after = {b.id: b for b in extract_blocks(out)}
    assert after.keys() == before.keys()
    assert [i for i in before if before[i] != after[i]] == [edit.id] and after[edit.id].text == "Python, Go"
    with pytest.raises(ValueError, match="source"):
        apply_edits(docx, docx, {edit.id: "Rust"}, [])
    assert file_sha256(docx) == sha


def test_tab_between_blocks_survives_edits(layout, tmp_path):
    out = tmp_path / "out.docx"
    apply_edits(layout, out, {"p0.r0-0": "Acme Corp", "p0.r2-2": "2020"}, [])
    p = Document(str(out)).paragraphs[0]
    assert [r.text for r in p.runs] == ["Acme Corp", "\t", "2020"] and p.runs[0].bold


def test_tabs_and_breaks_inside_an_edited_block_stay_in_place(layout, tmp_path):
    # The same tabs and breaks in the new text: each piece goes between the same tab/break elements.
    out = tmp_path / "same.docx"
    apply_edits(layout, out, {"p1.r0-0": "Senior Engineer\tRemote", "p3.r0-2": "First\nSecond",
                              "p4.r0-2": "Rust", "p6.r0-0": "Note:\tMoved"}, [])
    p = Document(str(out)).paragraphs
    assert [child.tag for child in p[1].runs[0]._r] == [qn("w:t"), qn("w:tab"), qn("w:t")]
    assert p[1].runs[0].text == "Senior Engineer\tRemote"
    assert [r.text for r in p[3].runs] == ["First", "\n", "Second"]
    assert [r.text for r in p[4].runs] == ["Rust", "", ""]
    assert p[6].runs[0].text == "Note:\tMoved"
    # Any other tabs or breaks, none included, are refused: the block's tab/break elements are layout.
    for text in ("Lead Engineer", "Lead\nEngineer", "Lead\tEngineer\tToronto"):
        with pytest.raises(ValueError, match="separators differ"):
            apply_edits(layout, tmp_path / "other.docx", {"p1.r0-0": text}, [])
    with pytest.raises(ValueError, match="separators differ"):
        apply_edits(layout, tmp_path / "other.docx", {"p3.r0-2": "One line"}, [])
    assert not (tmp_path / "other.docx").exists()


def test_reorder_bullets_within_list(docx, tmp_path):
    before = plain_text(docx).split("\n")
    out = tmp_path / "out.docx"
    apply_edits(docx, out, {}, [["p7.r0-0", "p5.r0-0", "p6.r0-0"]])
    after = plain_text(out).split("\n")
    assert after[5:8] == [before[7], before[5], before[6]]
    assert after[:5] + after[8:] == before[:5] + before[8:]
    moved = [b for b in extract_blocks(out) if b.para in (5, 6, 7)]
    assert {(b.list_id, b.style) for b in moved} == {("1@p5", "List Paragraph")}
    # A subset swaps among its own places; edits name blocks by their ids in the master.
    out = tmp_path / "swap.docx"
    apply_edits(docx, out, {"p9.r0-0": "Wrote the ledger in Go."}, [["p10.r0-0", "p9.r0-0"]])
    assert plain_text(out).split("\n")[9:11] == [before[10], "Wrote the ledger in Go."]


def test_reorder_across_lists_raises(docx, tmp_path):
    out = tmp_path / "out.docx"
    for reorder, why in ((["p5.r0-0", "p9.r0-0"], "one list"),     # two lists, though both use numId 1
                         (["p2.r0-0", "p5.r0-0"], "one list"),     # the summary is not a bullet
                         (["p5.r0-0", "p5.r0-0"], "twice")):       # one paragraph twice
        with pytest.raises(ValueError, match=why):
            apply_edits(docx, out, {}, [reorder])
    assert not out.exists()


def test_unknown_block_id_raises(docx, tmp_path):
    out = tmp_path / "out.docx"
    with pytest.raises(ValueError, match="p99.r0-0"):
        apply_edits(docx, out, {"p99.r0-0": "x"}, [])
    with pytest.raises(ValueError, match="p5.r0-1"):
        apply_edits(docx, out, {}, [["p5.r0-1", "p6.r0-0"]])
    assert not out.exists()


def test_fmt_records_each_visible_property(tmp_path):
    props = {
        "italic": "<w:i/>", "underline=single": "<w:u/>", "underline=double": '<w:u w:val="double"/>',
        "font=Arial": '<w:rFonts w:ascii="Arial"/>', "sz=22": '<w:sz w:val="22"/>',
        "color=FF0000": '<w:color w:val="FF0000"/>', "rStyle=Strong": '<w:rStyle w:val="Strong"/>',
        "strike": "<w:strike/>", "caps": "<w:caps/>", "smallCaps": "<w:smallCaps/>",
        "vertAlign=superscript": '<w:vertAlign w:val="superscript"/>', "highlight=yellow": '<w:highlight w:val="yellow"/>',
        "bold;italic;sz=24": '<w:b/><w:i/><w:sz w:val="24"/>',
        # Off is the same as absent.
        "": '<w:b w:val="0"/><w:i w:val="false"/><w:u w:val="none"/><w:vertAlign w:val="baseline"/>'
            '<w:highlight w:val="none"/>',
    }
    path = xml_docx(tmp_path / "fmt.docx", *(para(r(t("x"), rpr)) for rpr in props.values()))
    assert [b.fmt for b in extract_blocks(path)] == list(props)
    path = xml_docx(tmp_path / "off.docx", para(r(t("off "), '<w:b w:val="0"/>'), r(t("absent ")),
                                                r(t("false "), '<w:b w:val="false"/>'), r(t("on"), "<w:b/>")))
    assert blocks_of(path, 0) == [("p0.r0-2", "off absent false "), ("p0.r3-3", "on")]


def test_character_style_label_is_its_own_block_and_bold(tmp_path):
    doc = Document()
    label = doc.styles.add_style("Label", WD_STYLE_TYPE.CHARACTER)
    label.base_style = doc.styles["Strong"]             # bold only through basedOn
    quiet = doc.styles.add_style("Quiet", WD_STYLE_TYPE.CHARACTER)
    quiet.base_style, quiet.font.bold = doc.styles["Strong"], False
    for style, name in (("Strong", "Languages: "), ("Label", "Tools: "), ("Quiet", "Note: "), (None, "Plain: ")):
        p = doc.add_paragraph()
        p.add_run(name, style=style)
        p.add_run("Python, SQL")
    doc.add_paragraph().add_run("Direct").bold = True
    doc.save(path := tmp_path / "styles.docx")
    blocks = extract_blocks(path)
    assert [(b.id, b.text, b.fmt) for b in blocks if b.para == 0] == [
        ("p0.r0-0", "Languages: ", "rStyle=Strong"), ("p0.r1-1", "Python, SQL", "")]
    loaded = Document(str(path))
    assert [(b.text, is_bold(b, loaded)) for b in blocks if b.runs[0] == 0] == [
        ("Languages: ", True), ("Tools: ", True), ("Note: ", False), ("Plain: Python, SQL", False), ("Direct", True)]
    out = tmp_path / "out.docx"
    apply_edits(path, out, {"p0.r1-1": "Python, Go"}, [])
    runs = Document(str(out)).paragraphs[0].runs
    assert [(r.style.name, r.text) for r in runs] == [("Strong", "Languages: "), ("Default Paragraph Font", "Python, Go")]


HYPERLINK_FIELD = (fld("begin") + instr('HYPERLINK "https://example.test"') + fld("separate")
                   + r(t("example.test"), '<w:rStyle w:val="Hyperlink"/>') + fld("end"))


def test_complex_fields_are_kept_whole_and_never_blocks(tmp_path):
    path = xml_docx(
        tmp_path / "fields.docx",
        para(r(t("Code at ")), HYPERLINK_FIELD, r(t(" and more"))),
        # A field inside another: only the outer end closes it.
        para(r(t("A")), fld("begin"), instr("IF 1 = 1"), fld("begin"), instr("PAGE"), fld("separate"), r(t("1")),
             fld("end"), fld("separate"), r(t("outer")), fld("end"), r(t("B"))),
        # A field may span paragraphs.
        para(r(t("Before ")), fld("begin"), instr("TOC"), fld("separate"), r(t("Entry one"))),
        para(r(t("Entry two")), fld("end"), r(t(" after"))))
    assert [blocks_of(path, i) for i in range(4)] == [
        [("p0.r0-0", "Code at "), ("p0.r6-6", " and more")], [("p1.r0-0", "A"), ("p1.r11-11", "B")],
        [("p2.r0-0", "Before ")], [("p3.r2-2", " after")]]
    assert plain_text(path).split("\n") == [
        "Code at example.test and more", "A1outerB", "Before Entry one", "Entry two after"]
    out = tmp_path / "out.docx"
    apply_edits(path, out, {"p0.r0-0": "Source at ", "p0.r6-6": " and docs"}, [])
    p = Document(str(out)).paragraphs[0]._p
    assert plain_text(out).split("\n")[0] == "Source at example.test and docs"
    assert [f.get(qn("w:fldCharType")) for f in p.iter(qn("w:fldChar"))] == ["begin", "separate", "end"]
    assert "HYPERLINK" in p.find(f"{qn('w:r')}/{qn('w:instrText')}").text


def test_hyphens_symbols_and_positional_tabs(tmp_path):
    path = xml_docx(
        tmp_path / "chars.docx",
        para(r(t("e") + "<w:noBreakHyphen/>" + t("mail"))),
        para(r(t("data") + "<w:softHyphen/>" + t("base"))),
        para(r(t("2019 ") + '<w:sym w:font="Calibri" w:char="2013"/>' + t(" 2024"))),
        para(r(t("Phone")), r('<w:sym w:font="Wingdings" w:char="F0B7"/>'), r(t("Email"))),   # a font symbol
        para(r(t("Left") + '<w:ptab w:relativeTo="margin" w:alignment="right" w:leader="none"/>' + t("Right"))))
    assert [blocks_of(path, i) for i in range(5)] == [
        [("p0.r0-0", "e‑mail")], [("p1.r0-0", "data­base")], [("p2.r0-0", "2019 – 2024")],
        [("p3.r0-0", "Phone"), ("p3.r2-2", "Email")], [("p4.r0-0", "Left\tRight")]]
    out = tmp_path / "out.docx"
    apply_edits(path, out, {"p0.r0-0": "e‑mail address", "p2.r0-0": "2019–2025",
                            "p3.r2-2": "Mail", "p4.r0-0": "Up\tDown"}, [])
    runs = [p._p.findall(qn("w:r")) for p in Document(str(out)).paragraphs]
    tags = [[child.tag.split("}")[1] for child in run] for run in (runs[0][0], runs[2][0], runs[3][1], runs[4][0])]
    assert tags == [["t", "t"], ["t", "t"], ["sym"], ["t", "ptab", "t"]]   # hyphen and symbol now text
    assert [blocks_of(out, i) for i in (0, 2, 3, 4)] == [
        [("p0.r0-0", "e‑mail address")], [("p2.r0-0", "2019–2025")],
        [("p3.r0-0", "Phone"), ("p3.r2-2", "Mail")], [("p4.r0-0", "Up\tDown")]]


def test_section_break_paragraph_is_never_reordered(tmp_path):
    doc = Document()
    for text in ("one", "two", "three", "four"):
        bulletize(doc.add_paragraph(text))
    doc.paragraphs[1]._p.get_or_add_pPr().append(OxmlElement("w:sectPr"))   # "two" ends a section
    doc.save(path := tmp_path / "sections.docx")
    assert [b.list_id for b in extract_blocks(path)] == ["1@p0", None, "1@p2", "1@p2"]
    for reorder in (["p1.r0-0", "p0.r0-0"], ["p2.r0-0", "p0.r0-0"]):
        with pytest.raises(ValueError, match="one list"):
            apply_edits(path, tmp_path / "out.docx", {}, [reorder])


SDT = f"<w:sdt {NS}><w:sdtPr/><w:sdtContent>{para(r(t('In a control')))}</w:sdtContent></w:sdt>"
CUSTOM_XML = f'<w:customXml {NS} w:element="contact">{para(r(t("Custom")))}</w:customXml>'
BOXED = '<w:txbxContent><w:p><w:r><w:t>Boxed</w:t></w:r></w:p></w:txbxContent>'
TEXT_BOX = r('<mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wps:txbx>' + BOXED
             + '</wps:txbx></w:drawing></mc:Choice><mc:Fallback><w:pict><v:textbox>' + BOXED
             + '</v:textbox></w:pict></mc:Fallback></mc:AlternateContent>')
ALTERNATE_RUNS = ('<mc:AlternateContent><mc:Choice Requires="wps">' + r(t("Once")) + '</mc:Choice>'
                  '<mc:Fallback>' + r(t("Once")) + '</mc:Fallback></mc:AlternateContent>')


def test_controls_custom_xml_text_boxes_and_alternate_content(tmp_path):
    path = xml_docx(tmp_path / "wrapped.docx", para(r(t("Anchor ")), TEXT_BOX), SDT, CUSTOM_XML,
                    para(ALTERNATE_RUNS))
    # Text boxes and alternate content are not blocks; their text is in plain_text once.
    assert [(b.id, b.text) for b in extract_blocks(path)] == [
        ("p0.r0-0", "Anchor "), ("p1.r0-0", "In a control"), ("p2.r0-0", "Custom")]
    assert plain_text(path).split("\n") == ["Anchor ", "Boxed", "In a control", "Custom", "Once"]


def test_a_failed_write_leaves_no_file(docx, tmp_path, monkeypatch):
    folder = tmp_path / "job"
    folder.mkdir()
    dst = folder / "resume.docx"

    def disk_full(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(zipfile.ZipFile, "writestr", disk_full)
    with pytest.raises(OSError, match="disk full"):
        apply_edits(docx, dst, {}, [])
    assert list(folder.iterdir()) == []
    dst.write_bytes(b"the previous tailored copy")
    with pytest.raises(OSError, match="disk full"):
        apply_edits(docx, dst, {}, [])
    assert list(folder.iterdir()) == [dst] and dst.read_bytes() == b"the previous tailored copy"
