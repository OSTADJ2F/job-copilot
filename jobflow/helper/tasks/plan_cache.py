"""The plan cache: what the fill plan said for a field, kept per job by the field's signature (its kind, label and
options, as the extension computes it), so a form rendered again or reloaded costs no Claude call. It holds only
while what the plan was made from is unchanged: the profile, the answers bank, the job's posting and its tailoring
state. Kept in the job's folder as plan-cache.json, written atomically."""
import hashlib
import json
import os
import tempfile
from pathlib import Path

from jobflow import db
from jobflow.helper import store as jobs
from jobflow.helper.app import Ctx

FILE = "plan-cache.json"


def _bytes(path: Path | None) -> bytes:
    try:
        return path.read_bytes() if path else b""
    except OSError:
        return b""


def inputs_hash(ctx: Ctx, job_id: int) -> str:
    """sha256 over profile.yaml, answers.yaml, the job's posting and tailor.json (a missing file counts as empty)."""
    home = Path(ctx.home)
    folder = jobs.job_folder(ctx.conn, job_id)
    jd = db.get_job(ctx.conn, job_id)["jd_path"]
    h = hashlib.sha256()
    for path in (home / "data" / "profile.yaml", home / "data" / "answers.yaml", home / jd if jd else None,
                 folder / "tailor.json"):
        data = _bytes(path)
        h.update(len(data).to_bytes(8, "big"))
        h.update(data)
    return h.hexdigest()


def load(folder: Path, inputs: str) -> dict[str, dict]:
    """sig -> item (without its id); {} when the file is missing, unreadable, or made from other inputs."""
    try:
        data = json.loads((folder / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    items = data.get("items") if isinstance(data, dict) and data.get("inputs") == inputs else None
    if not isinstance(items, dict):
        return {}
    return {sig: item for sig, item in items.items() if isinstance(sig, str) and isinstance(item, dict)}


def store(folder: Path, inputs: str, items: dict[str, dict]) -> None:
    path = folder / FILE
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{FILE}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"inputs": inputs, "items": items}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
