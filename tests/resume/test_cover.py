"""Cover letters (spec §6.5): the writing call and its word limit, the fact-check and its one rewrite, the .md file,
and the PDF built from the résumé's header. Every render is faked (fake_render); no test starts Word."""
import json
from pathlib import Path

import pytest
import yaml
from docx import Document
from docx.oxml.ns import qn

from jobflow import db
from jobflow.helper import store
from jobflow.helper.app import HelperError
from jobflow.helper.claude import ClaudeTaskError, FakeRunner, UsageLimitError
from jobflow.resume import cover
from tests.resume.conftest import docx, fake_render, home_job, home_with_resume  # noqa: F401  (fixtures)

LETTER = ("Dear Hiring Team,\n\nAcme needs a backend developer who knows Python and PostgreSQL. I spent five years "
          "building payments software in both, and I led the migration from MySQL to PostgreSQL.\n\n"
          "I would be glad to talk about how that work could help Acme.")
FIXED = "Dear Hiring Team,\n\nAcme needs a backend developer. I spent five years building payments software in Python."
NO_FLAGS = {"unsupported": []}


def flag(claim: str, block_id: str = "cover") -> dict:
    return {"unsupported": [{"block_id": block_id, "claim": claim}]}


def words(n: int) -> str:
    return " ".join(["word"] * n)


def runner(**tasks) -> FakeRunner:
    return FakeRunner({k: [{"text": t} if isinstance(t, str) else t for t in v] for k, v in tasks.items()},
                      validate=True)


def calls(r: FakeRunner, task: str) -> list[str]:
    return [prompt for t, prompt, _ in r.calls if t == task]


def folder_of(home_job) -> Path:
    conn = db.connect(home_job.home / "data" / "jobs.db")
    try:
        return store.job_folder(conn, home_job.job_id)
    finally:
        conn.close()


# ---- writing ---------------------------------------------------------------------------------------------

async def test_cover_is_written_and_saved(home_job):
    r = runner(cover=[LETTER], factcheck=[NO_FLAGS])
    text = await cover.write_cover(r, home_job.home, home_job.job_id)
    assert text == LETTER
    assert (folder_of(home_job) / "cover-letter.md").read_text(encoding="utf-8") == LETTER
    assert [t for t, _, _ in r.calls] == ["cover", "factcheck"]
    # the whole letter is one edit of the block "cover", with no original text
    check = calls(r, "factcheck")[0]
    assert '"block_id": "cover"' in check and '"original": ""' in check and "migration from MySQL" in check


async def test_cover_retries_when_over_250_words(home_job):
    r = runner(cover=[words(250), LETTER], factcheck=[NO_FLAGS])
    assert await cover.write_cover(r, home_job.home, home_job.job_id) == LETTER
    first, second = calls(r, "cover")
    assert second.startswith(first) and "ran to 250 words" in second and "ran to" not in first


async def test_cover_249_words_is_accepted(home_job):
    r = runner(cover=[words(249)], factcheck=[NO_FLAGS])
    assert len((await cover.write_cover(r, home_job.home, home_job.job_id)).split()) == 249
    assert len(calls(r, "cover")) == 1


async def test_cover_second_miss_raises_and_writes_nothing(home_job):
    r = runner(cover=[words(300), words(260)])
    with pytest.raises(ClaudeTaskError, match="cover letter too long"):
        await cover.write_cover(r, home_job.home, home_job.job_id)
    assert not (folder_of(home_job) / "cover-letter.md").exists()
    assert calls(r, "factcheck") == []


async def test_cover_empty_reply_fails(home_job):
    r = runner(cover=["  \n "])
    with pytest.raises(ClaudeTaskError, match="empty"):
        await cover.write_cover(r, home_job.home, home_job.job_id)


async def test_cover_factcheck_flag_triggers_rewrite(home_job):
    r = runner(cover=[LETTER], factcheck=[flag("led a team of forty"), NO_FLAGS], cover_rewrite=[FIXED])
    assert await cover.write_cover(r, home_job.home, home_job.job_id) == FIXED
    assert (folder_of(home_job) / "cover-letter.md").read_text(encoding="utf-8") == FIXED
    rewrite = calls(r, "cover_rewrite")
    assert len(rewrite) == 1 and "led a team of forty" in rewrite[0] and LETTER in rewrite[0]
    assert [t for t, _, _ in r.calls] == ["cover", "factcheck", "cover_rewrite", "factcheck"]
    assert "building payments software in Python." in calls(r, "factcheck")[1]                               # the rewrite is checked again


UNCLEAR = flag("x", block_id="somewhere else")                             # names a block that was not checked


@pytest.mark.parametrize("checks", [
    [flag("led a team of forty"), flag("led a team of forty")],             # flagged again after the rewrite
    [flag("led a team of forty"), UNCLEAR, UNCLEAR],                        # unclear twice after the rewrite
])
async def test_cover_still_flagged_fails_and_writes_nothing(home_job, checks):
    r = runner(cover=[LETTER], factcheck=checks, cover_rewrite=[FIXED])
    with pytest.raises(cover.CoverUnsupportedError) as e:
        await cover.write_cover(r, home_job.home, home_job.job_id)
    assert e.value.code == "cover_unsupported"
    assert str(e.value) == "couldn't write a cover letter without unsupported claims"
    assert not (folder_of(home_job) / "cover-letter.md").exists()
    assert len(calls(r, "cover_rewrite")) == 1                              # one rewrite, no more


async def test_an_unclear_check_is_run_again_not_rewritten(home_job):
    r = runner(cover=[LETTER], factcheck=[UNCLEAR, NO_FLAGS])
    assert await cover.write_cover(r, home_job.home, home_job.job_id) == LETTER
    assert [t for t, _, _ in r.calls] == ["cover", "factcheck", "factcheck"]


async def test_unclear_twice_fails_without_a_rewrite(home_job):
    r = runner(cover=[LETTER], factcheck=[UNCLEAR, UNCLEAR])
    with pytest.raises(cover.CoverUnsupportedError):
        await cover.write_cover(r, home_job.home, home_job.job_id)
    assert calls(r, "cover_rewrite") == [] and not (folder_of(home_job) / "cover-letter.md").exists()


async def test_the_rewrite_gets_every_flagged_claim(home_job):
    claims = ["led forty people", "AWS certified", "ten years of Go"]
    many = {"unsupported": [{"block_id": "cover", "claim": c} for c in claims]}
    r = runner(cover=[LETTER], factcheck=[many, NO_FLAGS], cover_rewrite=[FIXED])
    assert await cover.write_cover(r, home_job.home, home_job.job_id) == FIXED
    rewrite = calls(r, "cover_rewrite")[0]
    assert all(c in rewrite for c in claims)


async def test_tailoring_keeps_one_reason_per_block_by_default():
    from jobflow.resume.tailor import fact_check
    many = {"unsupported": [{"block_id": "b", "claim": "one"}, {"block_id": "b", "claim": "two"}]}
    edits, rmap = [{"block_id": "b", "new_text": "x"}], {"blocks": {"b": {"text": "y"}}}
    assert await fact_check(runner(factcheck=[many]), edits, rmap, "", "") == {"b": "fact-check: one"}
    assert await fact_check(runner(factcheck=[many]), edits, rmap, "", "", all_claims=True) == {"b": ["one", "two"]}


async def test_the_job_is_context_for_the_checker_not_a_source(home_job):
    conn = db.connect(home_job.home / "data" / "jobs.db")
    conn.execute("UPDATE jobs SET title = ? WHERE id = ?", ("Kubernetes Platform Engineer (Kafka)", home_job.job_id))
    conn.commit()
    conn.close()
    letter = "Dear Hiring Team,\n\nI run Kubernetes clusters and Kafka pipelines in Python."
    r = runner(cover=[letter], factcheck=[NO_FLAGS])
    await cover.write_cover(r, home_job.home, home_job.job_id)
    check = calls(r, "factcheck")[0]
    line = next(ln for ln in check.splitlines() if '"block_id": "cover"' in ln)
    terms = json.loads(line)["new_terms"]
    assert "Kubernetes" in terms and "Kafka" in terms                       # the job's words are not known facts
    assert '<data name="job">' in check and "Kubernetes Platform Engineer (Kafka) at Acme" in check
    resume_block = check.split('<data name="resume">')[1].split("</data>")[0]
    assert "Kubernetes" not in resume_block and "The job applied for" not in resume_block
    assert "context about the employer" in check


async def test_a_rewrite_over_the_limit_fails(home_job):
    r = runner(cover=[LETTER], factcheck=[flag("x")], cover_rewrite=[words(250), words(251)])
    with pytest.raises(ClaudeTaskError, match="cover letter too long"):
        await cover.write_cover(r, home_job.home, home_job.job_id)


async def test_usage_limit_passes_through(home_job):
    r = FakeRunner({"cover": [UsageLimitError(reset_at="2026-12-02T15:00:00+00:00")]})
    with pytest.raises(UsageLimitError):
        await cover.write_cover(r, home_job.home, home_job.job_id)


async def test_prompt_has_facts_posting_and_the_tailored_resume_only(home_job):
    home = home_job.home
    path = home / "data" / "profile.yaml"
    profile = yaml.safe_load(path.read_text(encoding="utf-8"))
    profile["compensation"] = {"salary_expectation": "187000"}
    profile["identity"]["phone"] = "416-555-0199"
    profile["skills"]["core"] = ["Python", "PostgreSQL"]
    path.write_text(yaml.safe_dump(profile, sort_keys=False, allow_unicode=True), encoding="utf-8")
    folder = folder_of(home_job)
    tailored = Document(folder / "resume.docx")
    tailored.paragraphs[2].text = "Tailored summary: backend developer, Python and PostgreSQL."
    tailored.save(folder / "resume.docx")
    r = runner(cover=[LETTER], factcheck=[NO_FLAGS])
    await cover.write_cover(r, home, home_job.job_id)
    prompt = calls(r, "cover")[0]
    assert "Under 250 words" in prompt and "I am writing to express my interest" in prompt   # named as a cliché
    assert '<data name="posting">' in prompt and "Kubernetes required" in prompt and "Backend Developer" in prompt
    assert '<data name="resume">' in prompt and "Tailored summary" in prompt                  # the tailored text
    assert '<data name="profile">' in prompt
    assert "187000" not in prompt and "416-555-0199" not in prompt and "salary_expectation" not in prompt
    assert "PostgreSQL" in prompt.split('<data name="profile">')[1]


async def test_the_master_is_used_when_tailoring_is_not_ready(home_with_resume):
    r = runner(cover=[LETTER], factcheck=[NO_FLAGS])
    await cover.write_cover(r, home_with_resume.home, home_with_resume.job_id)
    assert "Backend developer with five years" in calls(r, "cover")[0]


async def test_no_master_resume_is_a_bad_request(home_job):
    (home_job.home / "data" / "resumes" / "resume.docx").unlink()
    with pytest.raises(HelperError) as e:
        await cover.write_cover(runner(), home_job.home, home_job.job_id)
    assert e.value.code == "bad_request"


# ---- the PDF ---------------------------------------------------------------------------------------------

def test_cover_pdf_has_resume_header(home_job, fake_render):
    folder = folder_of(home_job)
    cover.save_letter(folder, LETTER)
    pdf = cover.cover_pdf(home_job.home, home_job.job_id)
    assert pdf == folder / "cover-letter.pdf" and pdf.read_bytes().startswith(b"%PDF")
    (_, pdf_path), = fake_render.calls
    assert pdf_path == pdf
    text = fake_render.texts[0]
    lines = [ln for ln in text.splitlines() if ln]
    master = Document(home_job.home / "data" / "resumes" / "resume.docx")
    assert lines[0] == "Sam Rivera" == master.paragraphs[0].text                           # the name
    assert lines[1] == master.paragraphs[1].text and "sam@example.test" in lines[1]       # the contact line
    for body in ("Backend developer with five years", "Acme Payments", "2019", "payments API", "Skills:", "Ledger"):
        assert body not in text
    assert lines[2:] == LETTER.split("\n\n")                       # the letter's paragraphs


def test_cover_pdf_keeps_page_setup_and_styles(home_job, fake_render):
    cover.save_letter(folder_of(home_job), LETTER)
    cover.cover_pdf(home_job.home, home_job.job_id)
    made = Document(folder_of(home_job) / "cover-letter.docx")
    master = Document(home_job.home / "data" / "resumes" / "resume.docx")
    assert made.sections[0].page_width == master.sections[0].page_width
    assert made.sections[0].left_margin == master.sections[0].left_margin
    assert len(made.tables) == 0
    assert {p.style.name for p in made.paragraphs[2:]} == {"Normal"}
    assert made.paragraphs[0].runs[0].bold is True                                          # the header kept its format
    assert made.element.body[-1].tag.endswith("sectPr")


def test_cover_pdf_needs_a_letter(home_job, fake_render):
    with pytest.raises(HelperError, match="no cover letter") as e:
        cover.cover_pdf(home_job.home, home_job.job_id)
    assert e.value.code == "bad_request" and fake_render.calls == []


def test_cover_pdf_leaves_no_draft_behind_when_the_render_fails(home_job, monkeypatch):
    from jobflow.resume import render
    folder = folder_of(home_job)
    cover.save_letter(folder, LETTER)

    def boom(docx, pdf, *a, **k):
        raise render.RenderError("no Word")

    monkeypatch.setattr(render, "render_pdf", boom)
    with pytest.raises(render.RenderError):
        cover.cover_pdf(home_job.home, home_job.job_id)
    assert not (folder / "cover-letter.pdf").exists()
    assert [p.name for p in folder.iterdir() if p.name.startswith(".")] == []


def test_normalize():
    # only trailing whitespace goes: a single line break stays, a blank line is a paragraph
    assert cover.normalize("  A  b \r\nc\t\n\n\n\nD \n") == "A  b\nc\n\n\n\nD"
    assert cover.normalize("  \n") == ""
    assert cover.normalize("Line one\nLine two\n\nNext") == "Line one\nLine two\n\nNext"


def test_a_line_break_in_a_paragraph_stays_a_break_in_the_pdf(home_job, fake_render):
    cover.save_letter(folder_of(home_job), "Dear Team,\n\nFirst line\nSecond line\n\nBest")
    cover.cover_pdf(home_job.home, home_job.job_id)
    made = Document(folder_of(home_job) / "cover-letter.docx")
    texts = [p.text for p in made.paragraphs[2:]]
    assert texts == ["Dear Team,", "First line\nSecond line", "Best"]
    assert len(made.paragraphs[3]._p.xpath(".//w:br")) == 1


def test_a_master_with_its_header_in_a_table_gets_a_header_from_the_profile(home_job, fake_render):
    master = home_job.home / "data" / "resumes" / "resume.docx"
    doc = Document()
    t = doc.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Sam Rivera"
    t.cell(0, 1).text = "sam@example.test | 416-555-0199"
    doc.add_paragraph("PROFESSIONAL SUMMARY")
    doc.add_paragraph("Backend developer with five years of Python.")
    doc.save(master)
    path = home_job.home / "data" / "profile.yaml"
    profile = yaml.safe_load(path.read_text(encoding="utf-8"))
    profile["identity"].update(phone="416-555-0199", city="Toronto", region="ON")
    profile["links"]["linkedin"] = "linkedin.com/in/samrivera"
    path.write_text(yaml.safe_dump(profile, sort_keys=False, allow_unicode=True), encoding="utf-8")
    cover.save_letter(folder_of(home_job), LETTER)
    cover.cover_pdf(home_job.home, home_job.job_id)
    made = Document(folder_of(home_job) / "cover-letter.docx")
    assert [p.text for p in made.paragraphs] == [
        "Sam Rivera", "sam@example.test · 416-555-0199 · Toronto, ON · linkedin.com/in/samrivera", *LETTER.split("\n\n")]
    assert len(made.tables) == 0 and made.paragraphs[0].runs[0].bold is True
    assert "PROFESSIONAL SUMMARY" not in fake_render.texts[0] and "Backend developer" not in fake_render.texts[0]


def test_a_heading_style_name_is_kept_and_missing_contact_parts_are_left_out(home_job, fake_render):
    master = home_job.home / "data" / "resumes" / "resume.docx"
    doc = Document()
    doc.add_paragraph("SUMMARY", style="Heading 1")
    doc.add_paragraph("Backend developer.")
    doc.save(master)
    cover.save_letter(folder_of(home_job), LETTER)
    cover.cover_pdf(home_job.home, home_job.job_id)
    made = Document(folder_of(home_job) / "cover-letter.docx")
    assert [p.style.name for p in made.paragraphs[:2]] == ["Heading 1", "Normal"]
    assert made.paragraphs[0].text == "Sam Rivera" and made.paragraphs[1].text == "sam@example.test"


def test_a_master_without_a_default_paragraph_style_still_gets_a_header(home_job, fake_render):
    master = home_job.home / "data" / "resumes" / "resume.docx"
    doc = Document()
    for style in doc.styles.element.findall(qn("w:style")):
        if style.get(qn("w:type")) == "paragraph":
            style.attrib.pop(qn("w:default"), None)   # no default style: a paragraph without one has style None
    doc.add_paragraph("SUMMARY")
    doc.save(master)
    assert Document(master).paragraphs[0].style is None
    cover.save_letter(folder_of(home_job), LETTER)
    cover.cover_pdf(home_job.home, home_job.job_id)
    made = Document(folder_of(home_job) / "cover-letter.docx")
    assert made.paragraphs[0].text == "Sam Rivera" and made.paragraphs[0].runs[0].bold is True


def test_a_master_whose_first_paragraph_has_the_name_keeps_its_header(home_job, fake_render):
    master = home_job.home / "data" / "resumes" / "resume.docx"
    doc = Document(master)
    doc.paragraphs[0].runs[0].text = "  SAM   RIVERA  "                      # case and spacing do not matter
    doc.save(master)
    cover.save_letter(folder_of(home_job), LETTER)
    cover.cover_pdf(home_job.home, home_job.job_id)
    made = Document(folder_of(home_job) / "cover-letter.docx")
    assert made.paragraphs[0].text == "  SAM   RIVERA  " and "github.com/samrivera" in made.paragraphs[1].text


def test_pdf_is_current_follows_the_letter_and_the_master(home_job, fake_render):
    folder = folder_of(home_job)
    assert cover.pdf_is_current(home_job.home, folder) is False
    cover.save_letter(folder, LETTER)
    cover.cover_pdf(home_job.home, home_job.job_id)
    assert cover.pdf_is_current(home_job.home, folder) is True
    cover.save_letter(folder, FIXED)                                         # an edit
    assert cover.pdf_is_current(home_job.home, folder) is False
    cover.cover_pdf(home_job.home, home_job.job_id)
    assert cover.pdf_is_current(home_job.home, folder) is True
    master = Document(home_job.home / "data" / "resumes" / "resume.docx")    # a changed master
    master.paragraphs[0].runs[0].text = "Samuel Rivera"
    master.save(home_job.home / "data" / "resumes" / "resume.docx")
    assert cover.pdf_is_current(home_job.home, folder) is False
