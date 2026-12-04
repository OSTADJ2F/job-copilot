"""The upload shelf (helper/tasks/shelf.py): the base résumé, the job's tailored résumé and its cover letter kept as
upload-ready PDFs in data/upload, their states for the Documents dock, and Explorer opened on one of them. Every
render is faked; no test starts Word."""
import asyncio
import os

import pytest
import yaml

from jobflow.helper import app, store
from jobflow.helper.tasks import documents, shelf
from jobflow.resume import cover, render, tailor
from tests.helper.conftest import ctx, ctx_job, events  # noqa: F401  (fixtures)

JOB_DIR = "Acme - Backend Developer"


@pytest.fixture(autouse=True)
def fake_pdf(monkeypatch):
    """Every render writes a small PDF naming its source, so a test can tell the files apart."""
    def fake(docx, pdf, **kw):
        pdf.write_bytes(b"%PDF-1.4 " + docx.name.encode())
        return 1
    monkeypatch.setattr(render, "render_pdf", fake)
    documents._B64.clear()


def upload(c):
    return c.home / "data" / "upload"


def ready(c, pdf=b"%PDF-1.4 tailored", edits=2):
    folder = store.job_folder(c.conn, c.job_id)
    tailor.write_state(folder, {"state": "ready", "edits": [{"block_id": f"b{i}"} for i in range(edits)]})
    (folder / "resume.pdf").write_bytes(pdf)
    return folder


async def test_base_is_exported_under_upload_name(ctx_job, monkeypatch):
    monkeypatch.setattr(render, "render_pdf", lambda docx, pdf, **kw: (pdf.write_bytes(b"%PDF-1.4 base"), 1)[1])
    out = await shelf.sync(ctx_job, None)
    path = upload(ctx_job) / "Base" / "Sam Rivera - Resume.pdf"
    assert out["base"] == {"state": "ready", "name": "Sam Rivera - Resume.pdf", "path": str(path),
                           "version": out["base"]["version"], "bytes": 13}
    assert path.read_bytes() == b"%PDF-1.4 base" and out["tailored"] == {"state": "none"} == out["cover"]
    assert out["folder"] == str(upload(ctx_job))


@pytest.mark.parametrize("company, title, want", [
    ("A/B: C?", "Dev <Sr>", "A-B- C- - Dev -Sr-"), ("Zoë Núñez Inc.", "Développeur", "Zoë Núñez Inc. - Développeur"),
    ("", "", "job-7"), ("x" * 200, "y", ("x" * 80)), ("Acme.", "Dev. ", "Acme. - Dev"),
    (None, "Dev", "Dev"), ("CON", "", "CON-7"), ("...", " ", "job-7"), ("Tab\there", "line\nbreak", "Tab-here - line-break")])
def test_folder_names_are_safe(company, title, want):                      # Review Focus 5
    assert shelf.job_dirname(company, title, 7) == want


async def test_tailored_and_cover_follow_the_job(ctx_job):
    ready(ctx_job)
    folder = store.job_folder(ctx_job.conn, ctx_job.job_id)
    cover.save_letter(folder, "Dear Acme,\n\nI build payment systems.\n\nSam")
    out = await shelf.sync(ctx_job, ctx_job.job_id)
    job = upload(ctx_job) / JOB_DIR
    assert out["tailored"]["state"] == "ready" and out["tailored"]["path"] == str(job / "Sam Rivera - Resume.pdf")
    assert out["tailored"]["note"] == "2 changes" and out["tailored"]["bytes"] == len(b"%PDF-1.4 tailored")
    assert (job / "Sam Rivera - Resume.pdf").read_bytes() == b"%PDF-1.4 tailored"
    assert out["cover"]["state"] == "ready" and out["cover"]["name"] == "Sam Rivera - Cover Letter.pdf"
    assert out["cover"]["note"] == "7 words"
    assert (job / "Sam Rivera - Cover Letter.pdf").read_bytes() == (folder / "cover-letter.pdf").read_bytes()
    assert cover.pdf_is_current(ctx_job.home, folder)                     # built from the saved letter


async def test_states_before_and_during_tailoring(ctx_job):
    folder = store.job_folder(ctx_job.conn, ctx_job.job_id)
    assert (await shelf.sync(ctx_job, ctx_job.job_id))["tailored"] == {"state": "none"}
    tailor.write_state(folder, {"state": "running"})
    never = asyncio.get_running_loop().create_future()

    async def run():
        await never
    task = documents._track(ctx_job, ctx_job.job_id, run())             # a run in progress
    try:
        assert (await shelf.sync(ctx_job, ctx_job.job_id))["tailored"] == {"state": "running"}
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    # running, but no run: the helper stopped during it
    assert (await shelf.sync(ctx_job, ctx_job.job_id))["tailored"]["state"] == "failed"
    tailor.write_state(folder, {"state": "failed", "error": "Claude said no"})
    assert (await shelf.sync(ctx_job, ctx_job.job_id))["tailored"] == {"state": "failed", "error": "Claude said no"}
    ready(ctx_job, edits=1)
    t = (await shelf.sync(ctx_job, ctx_job.job_id))["tailored"]
    assert t["state"] == "ready" and t["note"] == "1 change"


async def test_changed_file_is_copied_again(ctx_job):
    folder = ready(ctx_job)
    first = (await shelf.sync(ctx_job, ctx_job.job_id))["tailored"]
    (folder / "resume.pdf").write_bytes(b"%PDF-1.4 tailored again, longer")
    st = (folder / "resume.pdf").stat()
    os.utime(folder / "resume.pdf", ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
    second = (await shelf.sync(ctx_job, ctx_job.job_id))["tailored"]
    assert second["version"] != first["version"] and second["bytes"] == len(b"%PDF-1.4 tailored again, longer")
    assert (upload(ctx_job) / JOB_DIR / "Sam Rivera - Resume.pdf").read_bytes() == b"%PDF-1.4 tailored again, longer"


async def test_only_20_job_folders_are_kept(ctx_job):
    old = []
    for i in range(25):
        d = upload(ctx_job) / f"Old {i:02d}"
        d.mkdir(parents=True)
        (d / "x.pdf").write_bytes(b"x")
        os.utime(d, (1_000_000 + i, 1_000_000 + i))
        old.append(d)
    ready(ctx_job)
    await shelf.sync(ctx_job, ctx_job.job_id)
    kept = sorted(p.name for p in upload(ctx_job).iterdir())
    assert "Base" in kept and JOB_DIR in kept and len(kept) == shelf.KEEP_JOBS + 1
    assert all(not d.exists() for d in old[:6]) and all(d.exists() for d in old[6:])


async def test_base_folder_is_never_removed(ctx_job):
    await shelf.sync(ctx_job, None)
    os.utime(upload(ctx_job) / "Base", (1, 1))
    for i in range(25):
        (upload(ctx_job) / f"Job {i:02d}").mkdir()
    ready(ctx_job)
    await shelf.sync(ctx_job, ctx_job.job_id)
    assert (upload(ctx_job) / "Base" / "Sam Rivera - Resume.pdf").exists()


async def test_reveal_uses_helper_path_only(ctx_job):
    calls = []
    ctx_job.launch = calls.append
    ready(ctx_job)
    reply = await app.dispatch(ctx_job, {"id": 1, "type": "reveal", "which": "tailored", "job_id": ctx_job.job_id,
                                         "path": "C:\\Windows\\System32\\calc.exe"})
    assert reply["ok"] is True and reply["result"] == {"ok": True}
    assert calls == [["explorer.exe", f"/select,{upload(ctx_job) / JOB_DIR / 'Sam Rivera - Resume.pdf'}"]]
    reply = await app.dispatch(ctx_job, {"id": 2, "type": "reveal", "which": "cover", "job_id": ctx_job.job_id})
    assert reply["ok"] is False and reply["code"] == "bad_request" and len(calls) == 1          # no letter yet
    reply = await app.dispatch(ctx_job, {"id": 3, "type": "reveal", "which": "../../x"})
    assert reply["ok"] is False and reply["code"] == "bad_request"


async def test_documents_handler(ctx_job):
    reply = await app.dispatch(ctx_job, {"id": 1, "type": "documents"})
    assert reply["ok"] is True and reply["result"]["base"]["state"] == "ready"
    assert reply["result"]["tailored"] == {"state": "none"}
    reply = await app.dispatch(ctx_job, {"id": 2, "type": "documents", "job_id": 999})
    assert reply["ok"] is False and reply["code"] == "bad_request"


async def test_base_render_failure_is_failed(ctx_job, monkeypatch):
    def broken(docx, pdf, **kw):
        raise render.RenderError("Word: timed out")
    monkeypatch.setattr(render, "render_pdf", broken)
    base = (await shelf.sync(ctx_job, None))["base"]
    assert base["state"] == "failed" and "Word: timed out" in base["error"]


async def test_no_master_resume_is_none(ctx_job):
    (ctx_job.home / "data" / "resumes" / "resume.docx").unlink()
    assert (await shelf.sync(ctx_job, None))["base"] == {"state": "none"}


async def test_file_base_needs_no_job(ctx_job):
    reply = await app.dispatch(ctx_job, {"id": 1, "type": "file", "which": "base", "part": 0})
    assert reply["ok"] is True, reply
    assert (reply["result"]["name"], reply["result"]["mime"]) == ("Sam Rivera - Resume.pdf", "application/pdf")
    reply = await app.dispatch(ctx_job, {"id": 2, "type": "file", "which": "resume", "part": 0})
    assert reply["ok"] is False and reply["code"] == "bad_request"           # a job's résumé still needs the job


async def test_profile_name_with_accents_in_file_name(ctx_job):            # Review Focus 5
    p = ctx_job.home / "data" / "profile.yaml"
    profile = yaml.safe_load(p.read_text(encoding="utf-8"))
    profile["identity"].update(first_name="Zoë", last_name="Núñez")
    p.write_text(yaml.safe_dump(profile, sort_keys=False, allow_unicode=True), encoding="utf-8")
    out = await shelf.sync(ctx_job, None)
    assert out["base"]["name"] == "Zoë Núñez - Resume.pdf"
    assert (upload(ctx_job) / "Base" / "Zoë Núñez - Resume.pdf").is_file()


async def test_a_slow_render_reports_running_then_says_when_done(ctx_job, monkeypatch, events):
    import threading
    go = threading.Event()

    def slow(docx, pdf, **kw):
        go.wait(5)
        pdf.write_bytes(b"%PDF-1.4 slow")
        return 1
    monkeypatch.setattr(render, "render_pdf", slow)
    monkeypatch.setattr(shelf, "WAIT_S", 0.05)
    assert (await shelf.sync(ctx_job, None))["base"] == {"state": "running"}
    assert {"event": "documents_changed"} not in events
    go.set()
    for _ in range(100):
        if {"event": "documents_changed"} in events:
            break
        await asyncio.sleep(0.02)
    assert {"event": "documents_changed"} in events
    assert (await shelf.sync(ctx_job, None))["base"]["state"] == "ready"
