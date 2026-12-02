"""tailor.json, one job's tailoring state ("running", "ready" or "failed", written atomically), and the failures a
run records there and in its resume_status event."""
import json
import logging
import os
import tempfile
from pathlib import Path

from jobflow import db
from jobflow.helper.app import HelperError
from jobflow.helper.claude import UsageLimitError
from jobflow.resume import resume_map
from jobflow.resume.blocks import file_sha256

log = logging.getLogger("jobflow.helper")

STATE = "tailor.json"


class StaleMapError(Exception):
    """The résumé map is missing, unreadable, or made for another version of the résumé."""

    def __init__(self, message: str = "run `jf resume-map` to confirm which parts of your résumé can change"):
        super().__init__(message)


class NoResumeError(FileNotFoundError):
    """There is no master résumé to tailor."""


class PageCountError(Exception):
    """No set of the edits keeps the original page count."""

    def __init__(self, message: str = "couldn't keep the page count; using your original résumé is safest"):
        super().__init__(message)


class RevertError(Exception):
    """A revert the saved state does not allow."""


class RevertIncompleteError(Exception):
    """A revert replaced resume.docx but could not finish (the PDF or tailor.json)."""

    def __init__(self, message: str = "Undo didn't finish; re-run tailoring"):
        super().__init__(message)


CODES = ((StaleMapError, "stale_map"), (NoResumeError, "no_resume"), (PageCountError, "page_count"),
         (RevertIncompleteError, "revert_incomplete"))


def read_state(folder: Path) -> dict | None:
    """tailor.json, or None when it is missing or unreadable."""
    try:
        data = json.loads((Path(folder) / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("state"), str) else None


def write_state(folder: Path, data: dict) -> None:
    """Write tailor.json atomically: a temp file in the same folder, then os.replace."""
    folder = Path(folder)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{STATE}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, folder / STATE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def failure(e: BaseException) -> dict:
    """What a failed run adds to tailor.json and to its resume_status event."""
    if isinstance(e, UsageLimitError):
        return {"error": str(e), "code": "usage_limit", "reset_at": e.reset_at}
    for kind, code in CODES:
        if isinstance(e, kind):
            return {"error": str(e), "code": code}
    if isinstance(e, HelperError):
        return {"error": str(e), "code": e.code}
    return {"error": str(e) or type(e).__name__}


def mark_failed(folder: Path, e: BaseException, started: str | None = None) -> None:
    """Write tailor.json "failed" for `e`, best effort: a write error is logged, never raised."""
    record = {"state": "failed", **failure(e), **({"started": started} if started else {}), "finished": db.now()}
    try:
        write_state(folder, record)
    except OSError as err:
        log.warning("could not record the failure in %s: %s", Path(folder) / STATE, err)


def changes(record: dict) -> int:
    """The kept edits not reverted."""
    return sum(1 for e in record.get("edits") or [] if isinstance(e, dict) and not e.get("reverted"))


def is_ready(record: dict | None, home: Path) -> bool:
    """The state is "ready" and was made from the master résumé as it is now."""
    master = resume_map.master_resume(home)
    return (bool(record) and record.get("state") == "ready" and master.is_file()
            and record.get("resume_sha256") == file_sha256(master))
