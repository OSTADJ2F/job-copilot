"""The `file` handler: the tailored résumé, the original résumé and the cover letter, sent to the extension in
base64 parts. Every render is faked (fake_render); no test starts Word."""
import base64
import os

import pytest
import yaml

from jobflow.helper import app, store
from jobflow.helper.tasks import documents
from jobflow.resume import tailor
from jobflow.resume.blocks import file_sha256
from tests.helper.conftest import ctx, ctx_job, events  # noqa: F401  (fixtures)
from tests.resume.conftest import fake_render  # noqa: F401  (fixture)

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture(autouse=True)
def fresh_cache():
    documents._B64.clear()
    yield
    documents._B64.clear()


def ready(c, pdf: bytes = b"%PDF-1.4 tailored", docx: bytes = b"PK tailored docx"):
    """The job's tailoring is done: tailor.json "ready", resume.pdf and resume.docx."""
    folder = store.job_folder(c.conn, c.job_id)
    tailor.write_state(folder, {"state": "ready", "edits": []})
    (folder / "resume.pdf").write_bytes(pdf)
    (folder / "resume.docx").write_bytes(docx)
    return folder


async def get(c, **msg):
    return await app.dispatch(c, {"id": 1, "type": "file", "job_id": c.job_id, "which": "resume", "part": 0, **msg})


def bad(reply: dict) -> str:
    assert reply["ok"] is False and reply["code"] == "bad_request", reply
    return reply["error"]


async def test_file_handler_chunks_large_pdf(ctx_job):
    data = os.urandom(1_200_000)
    ready(ctx_job, pdf=data)
    parts = []
    for i in range(3):
        reply = await get(ctx_job, part=i)
        assert reply["ok"] is True, reply
        r = reply["result"]
        assert (r["part"], r["parts"], r["mime"]) == (i, 3, "application/pdf")
        assert 0 < len(r["b64"]) <= documents.PART_CHARS
        parts.append(r["b64"])
    assert base64.b64decode("".join(parts)) == data
    assert "past the last part" in bad(await get(ctx_job, part=3))


async def test_file_name_uses_profile_name(ctx_job):
    ready(ctx_job)
    reply = await get(ctx_job)
    assert reply["result"]["name"] == "Sam Rivera - Resume.pdf"
    assert base64.b64decode(reply["result"]["b64"]) == b"%PDF-1.4 tailored"
    reply = await get(ctx_job, format="docx")
    assert (reply["result"]["name"], reply["result"]["mime"]) == ("Sam Rivera - Resume.docx", DOCX_MIME)
    assert base64.b64decode(reply["result"]["b64"]) == b"PK tailored docx"
    path = ctx_job.home / "data" / "profile.yaml"
    profile = yaml.safe_load(path.read_text(encoding="utf-8"))
    profile["identity"].update(first_name='Sam: "S"/', last_name="Ri<ve>ra?*. ")
    path.write_text(yaml.safe_dump(profile, allow_unicode=True), encoding="utf-8")
    assert (await get(ctx_job))["result"]["name"] == "Sam S Rivera - Resume.pdf"    # nothing Windows refuses
    profile["identity"].update(first_name="", last_name=None)
    path.write_text(yaml.safe_dump(profile, allow_unicode=True), encoding="utf-8")
    assert (await get(ctx_job))["result"]["name"] == "Resume.pdf"


async def test_tailored_resume_only_once_ready(ctx_job):
    folder = store.job_folder(ctx_job.conn, ctx_job.job_id)
    assert "isn't ready" in bad(await get(ctx_job))                    # no tailor.json yet
    tailor.write_state(folder, {"state": "running"})
    (folder / "resume.pdf").write_bytes(b"%PDF old")
    assert "isn't ready" in bad(await get(ctx_job))
    tailor.write_state(folder, {"state": "failed", "error": "x"})
    assert "isn't ready" in bad(await get(ctx_job))
    tailor.write_state(folder, {"state": "ready"})
    (folder / "resume.pdf").unlink()
    assert "missing" in bad(await get(ctx_job))


async def test_bad_requests(ctx_job):
    ready(ctx_job)
    for msg in ({"which": "photo"}, {"part": -1}, {"part": "0"}, {"part": True}, {"format": "txt"},
                {"original": "yes"}, {"which": "cover", "format": "docx"}, {"job_id": 999}, {"job_id": None}):
        bad(await get(ctx_job, **msg))


async def test_original_pdf_rendered_once_and_cached(ctx_job, fake_render):
    master = ctx_job.home / "data" / "resumes" / "resume.docx"
    reply = await get(ctx_job, original=True)                          # no tailor.json needed
    assert reply["ok"] is True and reply["result"]["name"] == "Sam Rivera - Resume.pdf"
    cached = ctx_job.home / "data" / "resume-original.pdf"
    assert fake_render.calls == [(master, cached)] and fake_render.on_main_thread == [False]
    assert base64.b64decode(reply["result"]["b64"]) == cached.read_bytes()
    assert (ctx_job.home / "data" / "resume-original.sha").read_text(encoding="ascii") == file_sha256(master)
    await get(ctx_job, original=True)
    assert len(fake_render.calls) == 1                                  # the cache is current
    with master.open("ab") as f:                                       # the master changed
        f.write(b"\0")
    await get(ctx_job, original=True)
    assert len(fake_render.calls) == 2
    assert (ctx_job.home / "data" / "resume-original.sha").read_text(encoding="ascii") == file_sha256(master)


async def test_original_render_failure_is_reported_and_leaves_no_mark(ctx_job, monkeypatch):
    from jobflow.resume import render

    def broken(docx, pdf, timeout_s=60, **kw):
        raise render.RenderError("Word: timed out")
    monkeypatch.setattr(render, "render_pdf", broken)
    reply = await get(ctx_job, original=True)
    assert reply["ok"] is False and "Word: timed out" in reply["error"]
    assert not (ctx_job.home / "data" / "resume-original.sha").exists()


async def test_original_docx_is_the_master_itself(ctx_job, fake_render):
    master = ctx_job.home / "data" / "resumes" / "resume.docx"
    reply = await get(ctx_job, original=True, format="docx")
    assert reply["result"]["name"] == "Sam Rivera - Resume.docx" and reply["result"]["mime"] == DOCX_MIME
    assert base64.b64decode(reply["result"]["b64"]) == master.read_bytes() and fake_render.calls == []
    master.unlink()
    assert "no master résumé" in bad(await get(ctx_job, original=True, format="docx"))


async def test_cover_letter(ctx_job):
    assert bad(await get(ctx_job, which="cover")) == "no cover letter yet"
    folder = store.job_folder(ctx_job.conn, ctx_job.job_id)
    (folder / "cover-letter.pdf").write_bytes(b"%PDF cover")
    r = (await get(ctx_job, which="cover"))["result"]
    assert (r["name"], r["mime"], r["parts"]) == ("Sam Rivera - Cover Letter.pdf", "application/pdf", 1)
    assert base64.b64decode(r["b64"]) == b"%PDF cover"


async def test_a_file_is_read_once_for_all_its_parts(ctx_job, monkeypatch):
    folder = ready(ctx_job, pdf=os.urandom(1_200_000))
    reads = []
    real = documents._read_b64
    monkeypatch.setattr(documents, "_read_b64", lambda path: reads.append(path) or real(path))
    for i in range(3):
        await get(ctx_job, part=i)
    assert reads == [folder / "resume.pdf"]
    (folder / "resume.pdf").write_bytes(b"%PDF a new render")             # a revert re-rendered it
    r = (await get(ctx_job))["result"]
    assert r["parts"] == 1 and base64.b64decode(r["b64"]) == b"%PDF a new render" and len(reads) == 2
    for fmt in ("docx", "pdf"):                                         # a second file has its own entry
        await get(ctx_job, format=fmt)
    assert len(reads) == 3


def version_of(path) -> str:
    st = path.stat()
    return f"{st.st_mtime_ns}-{st.st_size}"


async def test_every_part_names_the_file_version_it_was_cut_from(ctx_job, fake_render):
    folder = ready(ctx_job, pdf=os.urandom(1_200_000))
    first = version_of(folder / "resume.pdf")
    assert [(await get(ctx_job, part=i))["result"]["version"] for i in range(2)] == [first, first]
    (folder / "resume.pdf").write_bytes(b"%PDF after a revert")              # a revert swapped the file mid-way
    r = (await get(ctx_job, part=0))["result"]
    assert r["version"] == version_of(folder / "resume.pdf") != first
    assert base64.b64decode(r["b64"]) == b"%PDF after a revert"
    r = (await get(ctx_job, original=True))["result"]                        # the original's render: the same
    assert r["version"] == version_of(ctx_job.home / "data" / "resume-original.pdf")


async def test_a_file_replaced_while_it_is_read_is_read_again(ctx_job, monkeypatch):
    folder = ready(ctx_job, pdf=b"%PDF old")
    real, reads = documents._read_b64, []

    def swapped_once(path):
        reads.append(path)
        out = real(path)
        if len(reads) == 1:                                                 # replaced just after this read
            (folder / ".new.pdf").write_bytes(b"%PDF new, longer")
            os.replace(folder / ".new.pdf", folder / "resume.pdf")
        return out
    monkeypatch.setattr(documents, "_read_b64", swapped_once)
    r = (await get(ctx_job))["result"]
    assert base64.b64decode(r["b64"]) == b"%PDF new, longer" and len(reads) == 2
    assert r["version"] == version_of(folder / "resume.pdf")


async def test_the_cache_keeps_four_files(ctx_job, fake_render):
    ready(ctx_job)
    folder = store.job_folder(ctx_job.conn, ctx_job.job_id)
    (folder / "cover-letter.pdf").write_bytes(b"%PDF cover")
    for msg in ({}, {"format": "docx"}, {"which": "cover"}, {"original": True}, {"original": True, "format": "docx"}):
        await get(ctx_job, **msg)
    assert len(documents._B64) == 4
    assert (str(ctx_job.home), ctx_job.job_id, "resume", "pdf", False) not in documents._B64   # the oldest went
