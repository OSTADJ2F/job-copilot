"""Résumé blocks: extraction in document order, plain text, formatting-safe edits and bullet reorders."""
import hashlib
import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import RGBColor

from jobflow.resume.blocks import apply_edits, extract_blocks, file_sha256, plain_text
from tests.resume.conftest import add_hyperlink, bulletize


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
    # No tabs or breaks in the new text: it all goes in the first w:t and the tab element stays after it.
    out = tmp_path / "none.docx"
    apply_edits(layout, out, {"p1.r0-0": "Lead Engineer"}, [])
    assert Document(str(out)).paragraphs[1].runs[0].text == "Lead Engineer\t"
    # Different ones: refused, since the block's tab/break elements are layout.
    with pytest.raises(ValueError, match="tabs and line breaks"):
        apply_edits(layout, tmp_path / "other.docx", {"p1.r0-0": "Lead\nEngineer"}, [])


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
    for reorder in (["p5.r0-0", "p9.r0-0"],     # two lists, though both use numId 1
                    ["p2.r0-0", "p5.r0-0"],     # the summary is not a bullet
                    ["p5.r0-0", "p5.r0-0"]):    # one paragraph twice
        with pytest.raises(ValueError):
            apply_edits(docx, out, {}, [reorder])
    assert not out.exists()


def test_unknown_block_id_raises(docx, tmp_path):
    out = tmp_path / "out.docx"
    with pytest.raises(ValueError, match="p99.r0-0"):
        apply_edits(docx, out, {"p99.r0-0": "x"}, [])
    with pytest.raises(ValueError, match="p5.r0-1"):
        apply_edits(docx, out, {}, [["p5.r0-1", "p6.r0-0"]])
    assert not out.exists()
