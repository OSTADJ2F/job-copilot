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
