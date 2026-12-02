"""Résumé fixtures: a small master résumé shaped like a real one (Word-made, tables for layout), a home
holding it with a current résumé map, and a fake PDF renderer."""
import json
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import pytest
import yaml
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from jobflow import commands, db
from jobflow.cli import main
from jobflow.resume import render
from jobflow.resume.blocks import extract_blocks, file_sha256, plain_text
from jobflow.resume.resume_map import save_map
from jobflow.resume.tailor_state import write_state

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


# The blocks of make_resume_docx a résumé map makes editable: the summary, the bullets and the skills values.
SUMMARY_ID, SKILL_IDS = "p2.r0-0", ("p11.r1-1", "p12.r1-1")
EDITABLE = [SUMMARY_ID, "p5.r0-0", "p6.r0-0", "p7.r0-0", "p9.r0-0", "p10.r0-0", *SKILL_IDS]


def _role(block_id: str) -> str:
    if block_id not in EDITABLE:
        return "locked"
    return "summary" if block_id == SUMMARY_ID else "skills_value" if block_id in SKILL_IDS else "bullet"


def fixture_map(master: Path, pages: int | None = 1) -> dict:
    """A current résumé map for a make_resume_docx résumé, with Word's page count cached when `pages` is given."""
    blocks = {b.id: {"editable": b.id in EDITABLE, "role": _role(b.id), "text": b.text}
              for b in extract_blocks(master)}
    out = {"sha256": file_sha256(master), "blocks": blocks}
    if pages is not None:
        out.update(pages=pages, pages_engine="word")
    return out


def save_current_map(home: Path, pages: int | None = 1) -> dict:
    """Save fixture_map for the master résumé in `home` as data/resume-map.yaml."""
    built = fixture_map(Path(home) / "data" / "resumes" / "resume.docx", pages)
    save_map(home, built)
    return built


@dataclass
class FakeRender:
    """Stands in for render.render_with_engine (and render.render_pdf): writes a stub PDF and returns the next
    scripted page count (`default` once `pages` runs out) and renderer (the next of `engines`, else "word"; a
    renderer passed as None is skipped, as the real one does). Records each call's paths, the renderer used, the
    text of the .docx it was given, and whether it ran on the main thread (the event loop's, in tests)."""
    pages: list[int] = field(default_factory=list)
    default: int = 1
    engines: list[str] = field(default_factory=list)
    calls: list[tuple[Path, Path]] = field(default_factory=list)
    used: list[str] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    on_main_thread: list[bool] = field(default_factory=list)

    def with_engine(self, docx: Path, pdf: Path, timeout_s: int = 60, word: object = "word",
                    office: object = "libreoffice") -> tuple[int, str]:
        docx, pdf = Path(docx), Path(pdf)
        if word is None or office is None:
            engine = "libreoffice" if word is None else "word"
        else:
            engine = self.engines.pop(0) if self.engines else "word"
        self.calls.append((docx, pdf))
        self.used.append(engine)
        self.texts.append(plain_text(docx))
        self.on_main_thread.append(threading.current_thread() is threading.main_thread())
        pdf.parent.mkdir(parents=True, exist_ok=True)
        pdf.write_bytes(b"%PDF-1.4\n% stub\n")
        return (self.pages.pop(0) if self.pages else self.default), engine

    def __call__(self, docx: Path, pdf: Path, timeout_s: int = 60, **kw) -> int:
        return self.with_engine(docx, pdf, timeout_s, **kw)[0]


@pytest.fixture
def fake_render(monkeypatch) -> FakeRender:
    """render.render_with_engine and render.render_pdf replaced by a FakeRender, so no test starts Word or
    LibreOffice."""
    fake = FakeRender()
    monkeypatch.setattr(render, "render_with_engine", fake.with_engine)
    monkeypatch.setattr(render, "render_pdf", fake)
    return fake


class ResumeHome(NamedTuple):
    home: Path
    job_id: int


POSTING = "Acme is hiring a backend developer in Toronto. Python, PostgreSQL and Kubernetes required."
DIGEST = {"title": "Backend Developer", "company": "Acme", "stack": ["Python", "PostgreSQL", "Kubernetes"]}


@pytest.fixture
def home_with_resume(tmp_path, monkeypatch, docx, fake_render) -> ResumeHome:
    """An initialised home: a profile, the `docx` fixture as the master résumé, a current résumé map (page count
    cached as 1), and one `applying` job with a posting and a digest. Renders are faked."""
    home = tmp_path / "home"
    monkeypatch.setenv("JOBFLOW_HOME", str(home))
    main(["init"])
    data = home / "data"
    profile = yaml.safe_load((data / "profile.yaml").read_text(encoding="utf-8"))
    profile["identity"].update(first_name="Sam", last_name="Rivera", email="sam@example.test")
    profile["skills"]["core"] = ["Python", "PostgreSQL", "Docker", "Go"]
    (data / "profile.yaml").write_text(yaml.safe_dump(profile, sort_keys=False, allow_unicode=True),
                                       encoding="utf-8")
    (data / "resumes").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(docx, data / "resumes" / "resume.docx")
    save_current_map(home)
    conn = db.connect(data / "jobs.db")
    try:
        job_id, _ = db.upsert_job(conn, db.Job(
            dedupe_key="url:jobs.example.test/acme/1", company="Acme", title="Backend Developer",
            source="extension", location="Toronto, ON", url="https://jobs.example.test/acme/1",
            apply_url="https://jobs.example.test/acme/1", status="applying", digest=json.dumps(DIGEST)))
        commands.save_description(conn, job_id, POSTING)
    finally:
        conn.close()
    return ResumeHome(home, job_id)


@pytest.fixture
def home_job(home_with_resume) -> ResumeHome:
    """home_with_resume, and the job's tailoring is done: a ready tailor.json for the master as it is, with
    resume.docx (a copy of the master) and a stub resume.pdf in the job folder."""
    from jobflow.helper import store
    home, job_id = home_with_resume
    master = home / "data" / "resumes" / "resume.docx"
    conn = db.connect(home / "data" / "jobs.db")
    try:
        folder = store.job_folder(conn, job_id)
    finally:
        conn.close()
    shutil.copyfile(master, folder / "resume.docx")
    (folder / "resume.pdf").write_bytes(b"%PDF-1.4\n% tailored stub\n")
    write_state(folder, {"state": "ready", "started": db.now(), "finished": db.now(), "resume_sha256": file_sha256(master),
                         "edits": [], "reorders": [], "dropped": [], "pages": 1, "original_pages": 1})
    return home_with_resume
