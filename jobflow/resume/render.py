"""Render a .docx to PDF and return its page count.

Word (driven through PowerShell COM) is the primary renderer: it lays the document out exactly as the
user sees it. LibreOffice headless is the fallback. Renders run one at a time (module lock). This code is
synchronous and never touches SQLite, so callers can run it in a worker thread."""
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

from pypdf import PdfReader

SOFFICE_PATHS = (
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
)
_LOCK = threading.Lock()
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Paths arrive through the environment (JC_IN, JC_OUT, JC_PIDFILE), never spliced into this text.
# Word is opened read-only with macros force-disabled and alerts off; the document is closed unsaved.
# The new WINWORD pid goes to the pid file right after Word starts, so a timeout can kill just that one.
_WORD_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$before = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
$word = $null
$doc = $null
try {
    $word = New-Object -ComObject Word.Application
    $new = @(Get-Process WINWORD -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } | ForEach-Object { $_.Id })
    if ($new.Count -eq 1) { [System.IO.File]::WriteAllText($env:JC_PIDFILE, [string]$new[0]) }
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $word.AutomationSecurity = 3
    $doc = $word.Documents.Open($env:JC_IN, $false, $true, $false)
    Write-Output ('PAGES=' + $doc.ComputeStatistics(2))
    $doc.ExportAsFixedFormat($env:JC_OUT, 17)
}
finally {
    # Windows PowerShell 5.1 needs [ref] for these optional COM parameters (0 = wdDoNotSaveChanges)
    if ($doc -ne $null) { try { $doc.Close([ref]0) } catch { [Console]::Error.WriteLine("close: $_") } ; [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($doc) }
    if ($word -ne $null) {
        $quitFailed = $false
        try { $word.Quit([ref]0) } catch { $quitFailed = $true; [Console]::Error.WriteLine("quit: $_") }
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($word)
        if ($quitFailed -and $new.Count -eq 1) { Stop-Process -Id $new[0] -Force -ErrorAction SilentlyContinue }
    }
}
"""


class RenderError(Exception):
    pass


def _nonempty(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _kill_word(pid: int) -> None:
    """Kill one WINWORD process by pid (the filter keeps a reused pid from killing something else)."""
    subprocess.run(["taskkill", "/F", "/PID", str(pid), "/FI", "IMAGENAME eq WINWORD.EXE"],
                   capture_output=True, timeout=15, creationflags=_NO_WINDOW)


def _recorded_pid(pidfile: Path) -> int | None:
    try:
        return int(pidfile.read_text().strip())
    except (OSError, ValueError):
        return None


def _word(docx: Path, pdf: Path, timeout_s: int) -> int:
    work = Path(tempfile.mkdtemp(prefix="jc-word-"))
    pidfile = work / "word.pid"
    env = dict(os.environ, JC_IN=str(docx), JC_OUT=str(pdf), JC_PIDFILE=str(pidfile))
    try:
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", _WORD_SCRIPT],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
        except OSError as e:
            raise RenderError(f"cannot start PowerShell: {e}") from e
        try:
            out, err = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.communicate(timeout=10)
            except Exception:
                pass
            pid = _recorded_pid(pidfile)
            if pid is not None:
                try:
                    _kill_word(pid)
                except Exception:
                    pass
            raise RenderError("Word timed out") from None
        if proc.returncode != 0:
            raise RenderError(f"Word failed (exit {proc.returncode}): {(err or out or '').strip()[:300]}")
        pages = None
        for line in (out or "").splitlines():
            line = line.strip()
            if line.startswith("PAGES=") and line[6:].isdigit():
                pages = int(line[6:])
                break
        if pages is None:
            raise RenderError("Word gave no page count")
        if not _nonempty(pdf):
            raise RenderError("Word produced no PDF")
        return pages
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _find_soffice() -> str | None:
    found = shutil.which("soffice")
    if found:
        return found
    for path in SOFFICE_PATHS:
        if Path(path).is_file():
            return path
    return None


def _libreoffice(docx: Path, pdf: Path, timeout_s: int) -> int:
    soffice = _find_soffice()
    if soffice is None:
        raise RenderError("LibreOffice is not installed")
    work = Path(tempfile.mkdtemp(prefix="jc-office-"))
    try:
        outdir = work / "out"
        outdir.mkdir()
        profile = (work / "profile").resolve().as_uri()
        cmd = [soffice, "--headless", "--norestore", f"-env:UserInstallation={profile}",
               "--convert-to", "pdf", "--outdir", str(outdir), str(docx)]
        try:
            done = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                                  timeout=timeout_s, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise RenderError("LibreOffice timed out") from None
        except OSError as e:
            raise RenderError(f"cannot start LibreOffice: {e}") from e
        made = outdir / (Path(docx).stem + ".pdf")
        if done.returncode != 0 or not _nonempty(made):
            raise RenderError(f"LibreOffice failed (exit {done.returncode}): {(done.stderr or '').strip()[:300]}")
        try:
            pages = len(PdfReader(str(made)).pages)
        except Exception as e:
            raise RenderError(f"LibreOffice produced an unreadable PDF: {e}") from e
        os.replace(made, pdf)
        return pages
    finally:
        shutil.rmtree(work, ignore_errors=True)


def render_pdf(docx: Path, pdf: Path, timeout_s: int = 60, word=_word, office=_libreoffice) -> int:
    """Render `docx` to `pdf`; return the page count. Tries Word, then LibreOffice. The PDF appears
    atomically: it is rendered beside `pdf` and renamed, so a failed render never leaves a partial one."""
    docx, pdf = Path(docx), Path(pdf)
    with _LOCK:
        pdf.parent.mkdir(parents=True, exist_ok=True)
        tmp = pdf.with_name(f".{pdf.stem}.{uuid.uuid4().hex[:8]}.tmp.pdf")
        errors = []
        try:
            for name, render in (("Word", word), ("LibreOffice", office)):
                try:
                    pages = render(docx, tmp, timeout_s)
                    if not _nonempty(tmp):
                        raise RenderError(f"{name} produced no PDF")
                except RenderError as e:
                    errors.append(f"{name}: {e}")
                    tmp.unlink(missing_ok=True)
                    continue
                os.replace(tmp, pdf)
                return pages
            raise RenderError("could not render the PDF. " + "; ".join(errors))
        finally:
            tmp.unlink(missing_ok=True)
