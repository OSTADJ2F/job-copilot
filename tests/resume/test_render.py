"""PDF rendering: Word first, LibreOffice as the fallback. Page count comes back from the renderer."""
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from jobflow.resume import render
from jobflow.resume.render import RenderError

WORD = Path(r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE")


def word_installed() -> bool:
    return WORD.exists()


def soffice_installed() -> bool:
    return render._find_soffice() is not None


def test_render_falls_back_when_word_fails(tmp_path, docx):
    def bad_word(*a):
        raise RenderError("Word timed out")
    calls = []

    def fake_office(d, p, t):
        calls.append(d)
        p.write_bytes(b"%PDF")
        return 1
    out = tmp_path / "o.pdf"
    assert render.render_pdf(docx, out, word=bad_word, office=fake_office) == 1 and calls
    assert out.read_bytes() == b"%PDF"
    assert sorted(p.name for p in tmp_path.glob("*.pdf")) == ["o.pdf"]


def test_render_raises_when_both_fail(tmp_path, docx):
    def bad(*a):
        raise RenderError("nope")
    out = tmp_path / "o.pdf"
    with pytest.raises(RenderError):
        render.render_pdf(docx, out, word=bad, office=bad)
    assert not out.exists()
    assert list(tmp_path.glob("*.pdf")) == []


def test_failed_render_leaves_existing_pdf_untouched(tmp_path, docx):
    out = tmp_path / "o.pdf"
    out.write_bytes(b"old")

    def bad(*a):
        raise RenderError("nope")
    with pytest.raises(RenderError):
        render.render_pdf(docx, out, word=bad, office=bad)
    assert out.read_bytes() == b"old"


def test_word_success_does_not_call_office(tmp_path, docx):
    def word(d, p, t):
        p.write_bytes(b"%PDF-word")
        return 2

    def office(*a):
        raise AssertionError("fallback must not run")
    out = tmp_path / "o.pdf"
    assert render.render_pdf(docx, out, word=word, office=office) == 2
    assert out.read_bytes() == b"%PDF-word"


def test_empty_output_is_an_error_and_falls_back(tmp_path, docx):
    def word(d, p, t):
        p.write_bytes(b"")
        return 1

    def office(d, p, t):
        p.write_bytes(b"%PDF-office")
        return 3
    out = tmp_path / "o.pdf"
    assert render.render_pdf(docx, out, word=word, office=office) == 3
    assert out.read_bytes() == b"%PDF-office"


def fake_engine(body: bytes, pages: int):
    def run(d, p, t):
        p.write_bytes(body)
        return pages
    return run


def bad_engine(*a):
    raise RenderError("nope")


def test_render_with_engine_names_the_renderer(tmp_path, docx):
    out = tmp_path / "o.pdf"
    word, office = fake_engine(b"%PDF-word", 2), fake_engine(b"%PDF-office", 3)
    assert render.render_with_engine(docx, out, word=word, office=office) == (2, "word")
    assert render.render_with_engine(docx, out, word=bad_engine, office=office) == (3, "libreoffice")
    assert out.read_bytes() == b"%PDF-office"


def test_render_with_engine_can_use_one_renderer_only(tmp_path, docx):
    out = tmp_path / "o.pdf"
    word, office = fake_engine(b"%PDF-word", 2), fake_engine(b"%PDF-office", 3)
    assert render.render_with_engine(docx, out, word=None, office=office) == (3, "libreoffice")
    assert render.render_with_engine(docx, out, word=word, office=None) == (2, "word")
    with pytest.raises(RenderError):
        render.render_with_engine(docx, out, word=bad_engine, office=None)   # no fallback when Word alone fails
    assert out.read_bytes() == b"%PDF-word"


def test_renders_are_serialized(tmp_path, docx):
    active, peak, lock = 0, 0, threading.Lock()

    def word(d, p, t):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        p.write_bytes(b"%PDF")
        with lock:
            active -= 1
        return 1
    threads = [threading.Thread(target=render.render_pdf, args=(docx, tmp_path / f"{i}.pdf"),
                                kwargs={"word": word}) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert peak == 1


class FakeProc:
    def __init__(self, stdout="", returncode=0, hang=False, on_run=None):
        self.stdout_text, self.returncode, self.hang, self.killed = stdout, returncode, hang, False
        self.on_run = on_run

    def communicate(self, timeout=None):
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired("powershell", timeout)
        if self.on_run:
            self.on_run()
        return self.stdout_text, ""

    def kill(self):
        self.killed = True


def patch_popen(monkeypatch, proc):
    seen = {}

    def popen(args, **kw):
        seen["args"], seen["env"] = args, kw["env"]
        return proc
    monkeypatch.setattr(render.subprocess, "Popen", popen)
    return seen


def test_word_parses_only_the_marker_line_and_passes_paths_by_env(tmp_path, monkeypatch, docx):
    out = tmp_path / "o ünï.pdf"
    proc = FakeProc("noise 99\nPAGES=2\nPAGES=bogus trailing\n", on_run=lambda: out.write_bytes(b"%PDF"))
    seen = patch_popen(monkeypatch, proc)
    assert render._word(docx, out, 5) == 2
    assert seen["env"]["JC_IN"] == str(docx) and seen["env"]["JC_OUT"] == str(out)
    assert "JC_PIDFILE" in seen["env"]
    script = seen["args"][-1]
    assert str(docx) not in script and str(out) not in script
    assert seen["args"][:4] == ["powershell", "-NoProfile", "-NonInteractive", "-Command"]


def test_word_missing_or_empty_pdf_is_an_error(tmp_path, monkeypatch, docx):
    patch_popen(monkeypatch, FakeProc("PAGES=1\n"))
    with pytest.raises(RenderError):
        render._word(docx, tmp_path / "o.pdf", 5)


def test_word_missing_marker_is_an_error(tmp_path, monkeypatch, docx):
    out = tmp_path / "o.pdf"
    patch_popen(monkeypatch, FakeProc("hello\n", on_run=lambda: out.write_bytes(b"%PDF")))
    with pytest.raises(RenderError):
        render._word(docx, out, 5)


def test_word_nonzero_exit_is_an_error(tmp_path, monkeypatch, docx):
    patch_popen(monkeypatch, FakeProc("PAGES=1\n", returncode=1))
    with pytest.raises(RenderError):
        render._word(docx, tmp_path / "o.pdf", 5)


def test_word_timeout_kills_powershell_and_only_the_recorded_word(tmp_path, monkeypatch, docx):
    proc = FakeProc(hang=True)
    patch_popen(monkeypatch, proc)
    killed = []
    monkeypatch.setattr(render, "_kill_word", lambda pid: killed.append(pid))
    real_mkdtemp = render.tempfile.mkdtemp

    def fake_mkdtemp(*a, **k):
        d = real_mkdtemp(*a, **k)
        (Path(d) / "word.pid").write_text("4242")   # what the script writes right after creating Word
        return d
    monkeypatch.setattr(render.tempfile, "mkdtemp", fake_mkdtemp)
    with pytest.raises(RenderError, match="Word timed out"):
        render._word(docx, tmp_path / "o.pdf", 1)
    assert proc.killed and killed == [4242]


def test_word_timeout_without_pidfile_kills_no_word(tmp_path, monkeypatch, docx):
    proc = FakeProc(hang=True)
    patch_popen(monkeypatch, proc)
    killed = []
    monkeypatch.setattr(render, "_kill_word", lambda pid: killed.append(pid))
    with pytest.raises(RenderError, match="Word timed out"):
        render._word(docx, tmp_path / "o.pdf", 1)
    assert proc.killed and killed == []


def test_find_soffice_prefers_path_then_standard_locations(monkeypatch, tmp_path):
    monkeypatch.setattr(render.shutil, "which", lambda n: r"X:\soffice.exe")
    assert render._find_soffice() == r"X:\soffice.exe"
    fake = tmp_path / "soffice.exe"
    fake.write_bytes(b"")
    monkeypatch.setattr(render.shutil, "which", lambda n: None)
    monkeypatch.setattr(render, "SOFFICE_PATHS", (str(tmp_path / "missing.exe"), str(fake)))
    assert render._find_soffice() == str(fake)
    monkeypatch.setattr(render, "SOFFICE_PATHS", (str(tmp_path / "missing.exe"),))
    assert render._find_soffice() is None


def test_word_script_never_quits_a_word_it_did_not_start():
    s = render._WORD_SCRIPT
    guard = s.index("if ($new.Count -eq 1) {\n            $quitFailed")
    assert s.index("$word.Quit([ref]0)") > guard
    assert s.count("$word.Quit") == 1 and "$doc.Close([ref]0)" in s
    assert s.count("Stop-Process") == 1 and s.index("Stop-Process") > guard


def test_word_page_marker_accepts_ascii_digits_only(tmp_path, monkeypatch, docx):
    out = tmp_path / "o.pdf"
    patch_popen(monkeypatch, FakeProc("PAGES=²\n", on_run=lambda: out.write_bytes(b"%PDF")))
    with pytest.raises(RenderError):
        render._word(docx, out, 5)


def test_replace_failure_becomes_render_error(tmp_path, monkeypatch, docx):
    def word(d, p, t):
        p.write_bytes(b"%PDF")
        return 1

    def locked(src, dst):
        raise PermissionError("in use by a viewer")
    monkeypatch.setattr(render.os, "replace", locked)
    with pytest.raises(RenderError, match=r"could not write o\.pdf"):
        render.render_pdf(docx, tmp_path / "o.pdf", word=word)


def test_unlink_failure_does_not_block_the_fallback(tmp_path, monkeypatch, docx):
    monkeypatch.setattr(render.time, "sleep", lambda s: None)
    real_unlink = Path.unlink

    def stubborn(self, *a, **k):
        if self.name.endswith(".tmp.pdf"):
            raise PermissionError("held by a timed-out Word")
        return real_unlink(self, *a, **k)
    monkeypatch.setattr(Path, "unlink", stubborn)

    def word(d, p, t):
        raise RenderError("Word timed out")

    def office(d, p, t):
        p.write_bytes(b"%PDF")
        return 1
    assert render.render_pdf(docx, tmp_path / "o.pdf", word=word, office=office) == 1


class OfficeProc:
    def __init__(self, cmd, outcome="ok", returncode=0):
        self.cmd, self.outcome, self.returncode, self.pid, self.killed = cmd, outcome, returncode, 777, False

    def communicate(self, timeout=None):
        if self.outcome == "hang" and not self.killed:
            raise subprocess.TimeoutExpired("soffice", timeout)
        if self.outcome == "ok" and not self.killed:
            outdir = Path(self.cmd[self.cmd.index("--outdir") + 1])
            (outdir / (Path(self.cmd[-1]).stem + ".pdf")).write_bytes(PDF_ONE_PAGE)
        return "", "boom"

    def kill(self):
        self.killed = True


def _one_page_pdf() -> bytes:
    import io
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(100, 100)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


PDF_ONE_PAGE = _one_page_pdf()


def patch_office(monkeypatch, outcome="ok", returncode=0):
    seen = {"run": []}
    monkeypatch.setattr(render, "_find_soffice", lambda: "soffice")

    def popen(cmd, **kw):
        seen["proc"] = OfficeProc(cmd, outcome, returncode)
        return seen["proc"]
    monkeypatch.setattr(render.subprocess, "Popen", popen)
    monkeypatch.setattr(render.subprocess, "run", lambda cmd, **kw: seen["run"].append(cmd))
    return seen


def test_libreoffice_command_line_and_temp_cleanup(tmp_path, monkeypatch, docx):
    seen = patch_office(monkeypatch)
    out_dir = tmp_path / "pdfs"
    out_dir.mkdir()
    assert render._libreoffice(docx, out_dir / "o.pdf", 5) == 1
    cmd = seen["proc"].cmd
    assert cmd[:3] == ["soffice", "--headless", "--norestore"]
    assert any(a.startswith("-env:UserInstallation=file:///") for a in cmd)
    outdir = Path(cmd[cmd.index("--outdir") + 1])
    assert outdir.parent.parent == out_dir          # on the PDF's own volume
    assert cmd[-1] == str(docx)
    assert [p.name for p in out_dir.iterdir()] == ["o.pdf"]    # work folder removed


def test_libreoffice_timeout_tree_kills_and_cleans_up(tmp_path, monkeypatch, docx):
    seen = patch_office(monkeypatch, "hang")
    with pytest.raises(RenderError, match="timed out"):
        render._libreoffice(docx, tmp_path / "o.pdf", 1)
    assert seen["run"] == [["taskkill", "/T", "/F", "/PID", "777"]]
    assert not any(p.name.startswith(".jc-office-") for p in tmp_path.iterdir())


def test_libreoffice_missing_output_is_an_error(tmp_path, monkeypatch, docx):
    patch_office(monkeypatch, "nothing")
    with pytest.raises(RenderError):
        render._libreoffice(docx, tmp_path / "o.pdf", 5)
    assert not (tmp_path / "o.pdf").exists()
    assert not any(p.name.startswith(".jc-office-") for p in tmp_path.iterdir())


@pytest.mark.skipif(not shutil.which("powershell") or not word_installed(), reason="needs Word")
def test_word_renders_fixture_one_page(tmp_path, docx):
    def word_pids():
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                               "(Get-Process WINWORD -ErrorAction SilentlyContinue).Id -join ','"],
                              capture_output=True, text=True)
        return set(done.stdout.strip().split(",")) - {""}
    before = word_pids()
    out = tmp_path / "o.pdf"
    assert render.render_pdf(docx, out) == 1
    assert out.read_bytes().startswith(b"%PDF")
    time.sleep(2)
    assert word_pids() <= before, "the Word instance we started must exit"


@pytest.mark.skipif(not soffice_installed(), reason="needs LibreOffice")
def test_libreoffice_renders_fixture_one_page(tmp_path, docx):
    out = tmp_path / "o.pdf"
    assert render._libreoffice(docx, out, 120) == 1
    assert out.read_bytes().startswith(b"%PDF")
