"""Résumé fixtures: a small master résumé shaped like a real one (Word-made, tables for layout)."""
from pathlib import Path

import pytest
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

# The template's bullet list. Word gives every bullet list in a document the same numId, so both lists
# here share it too.
BULLET_NUM_ID = 1


def add_hyperlink(paragraph, text: str, url: str) -> None:
    """Append a w:hyperlink to `url` (python-docx has no API for adding one)."""
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True))
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    for tag, val in (("w:color", "0563C1"), ("w:u", "single")):
        el = OxmlElement(tag)
        el.set(qn("w:val"), val)
        rpr.append(el)
    t = OxmlElement("w:t")
    t.text = text
    run.extend([rpr, t])
    link.append(run)
    paragraph._p.append(link)


def bulletize(paragraph):
    """Make `paragraph` a `List Paragraph` bullet with its own numPr, the way Word writes one."""
    paragraph.style = "List Paragraph"
    num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
    num_pr.get_or_add_ilvl().val = 0
    num_pr.get_or_add_numId().val = BULLET_NUM_ID
    return paragraph


def make_resume_docx(path: Path) -> Path:
    """The master résumé, in document order:
    p0 name (bold); p1 contact line: hyperlink, three grey runs, hyperlink; p2 summary;
    a table whose cells hold p3 the employer (bold) and p4 the dates; p5-p7 the job's bullets;
    p8 a project heading (bold name, then a "GitHub" hyperlink); p9-p10 the project's bullets;
    p11-p12 skills lines (bold label, plain value)."""
    doc = Document()
    name = doc.add_paragraph().add_run("Sam Rivera")
    name.bold, name.font.size = True, Pt(16)
    contact = doc.add_paragraph()
    add_hyperlink(contact, "sam@example.test", "mailto:sam@example.test")
    for text in (" | ", "Toronto, ON", " | "):
        contact.add_run(text).font.color.rgb = RGBColor(0x59, 0x59, 0x59)
    add_hyperlink(contact, "github.com/samrivera", "https://github.com/samrivera")
    doc.add_paragraph("Backend developer with five years of Python and PostgreSQL.")
    row = doc.add_table(rows=1, cols=2).rows[0]
    row.cells[0].paragraphs[0].add_run("Acme Payments").bold = True
    row.cells[1].paragraphs[0].add_run("2019 – 2024")
    for text in ("Built a payments API serving two million requests a day.",
                 "Led the migration from MySQL to PostgreSQL.",
                 "Cut deploy time from an hour to ten minutes."):
        bulletize(doc.add_paragraph(text))
    project = doc.add_paragraph()
    project.add_run("Ledger: a double-entry bookkeeping service ").bold = True
    add_hyperlink(project, "GitHub", "https://github.com/samrivera/ledger")
    for text in ("Wrote the ledger core in Go.", "Added property-based tests for every posting rule."):
        bulletize(doc.add_paragraph(text))
    for label, value in (("Skills: ", "Python, PostgreSQL, Docker"), ("Languages: ", "Python, SQL, Bash")):
        line = doc.add_paragraph()
        line.add_run(label).bold = True
        line.add_run(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path


@pytest.fixture
def docx(tmp_path) -> Path:
    return make_resume_docx(tmp_path / "master" / "resume.docx")
