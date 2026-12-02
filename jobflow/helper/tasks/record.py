"""What was sent, and whether it went through (spec §6.6-6.7).

`submitted`: the extension captured every filled value when the user clicked Submit. They are written to the job
folder's answers-sent.json, and the answers worth keeping go to the answers bank.
`confirm`: the page after the submit, asked of Claude: if it confirms the application, the job becomes `applied`.
`mark_applied`: the same without Claude (the panel's Mark applied button)."""
import json
import logging
import os
import tempfile
from pathlib import Path

from jobflow import commands, config, db, pipeline
from jobflow.helper import store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.helper.claude import data_block
from jobflow.helper.tasks.answers import FREE_TEXT, put_answer
from jobflow.helper.tasks.documents import COVER_PDF, _job_id
from jobflow.helper.tasks.fill_plan import CONSENT, CONSENT_QUESTION, EEO
from jobflow.resume import resume_map, tailor
from jobflow.resume import tailor_state as state

log = logging.getLogger("jobflow.helper")

SENT = "answers-sent.json"
MAX_PAGE_CHARS = 20_000
OPEN = ("saved", "applying")   # the statuses a confirmed submit moves to applied

CONFIRM_SCHEMA = {"type": "object", "properties": {"confirmed": {"type": "boolean"}}, "required": ["confirmed"]}
CONFIRM_INSTRUCTIONS = """\
A job application was just submitted from a web form. The text of the page the browser shows now is in the \
data block "page". Decide whether the page confirms that the application was submitted: a thank-you or \
"application received" message, a confirmation number, or a note that the employer will be in touch.

Reply false for anything else: an error page, a login page, the same form again with validation errors or \
missing-field messages, or a form's next step. When in doubt, reply false."""


def _consent(label: str) -> bool:
    return bool(CONSENT.search(label) or CONSENT_QUESTION.search(label))


def _text_answer(value):
    """The value as an answers-bank answer (text, or a list of texts), or None when it holds none."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        items = [v.strip() for v in value if isinstance(v, str) and v.strip()]
        return items or None
    return None


def _bank_entry(f: dict, value, company_scope: str) -> tuple[str, str, str, str] | None:
    """(answer, kind, source, scope) for a captured field the bank should learn from, else None."""
    label, kind, source, edited = f["label"], f["kind"], f.get("source"), f["user_edited"]
    if kind == "file" or _consent(label) or EEO.search(label):
        return None
    answer = _text_answer(value)
    if answer is None:
        return None
    free = kind in FREE_TEXT
    if edited:
        return answer, "freetext" if free else "factual", "user", company_scope if free else "global"
    if source == "inferred":
        return answer, "factual", "inferred", "global"
    if source == "drafted":
        return answer, "freetext", "model-approved", company_scope
    return None   # profile, answers, résumé: already facts; a value nobody filled or edited: not ours to keep


def _clean_fields(msg: dict) -> dict[str, dict]:
    values, fields = msg.get("values"), msg.get("fields")
    if not isinstance(values, dict) or not isinstance(fields, dict):
        raise HelperError("submitted needs values and fields", "bad_request")
    out = {}
    for fid, f in fields.items():
        if not (isinstance(f, dict) and isinstance(f.get("label"), str) and isinstance(f.get("kind"), str)):
            raise HelperError(f"field {fid} needs a label and a kind", "bad_request")
        opts = f.get("options")
        out[fid] = {"label": f["label"], "kind": f["kind"], "source": f["source"] if isinstance(f.get("source"), str) else None,
                    "user_edited": f.get("user_edited") is True,
                    "options": [o for o in opts if isinstance(o, str)] if isinstance(opts, list) else None}
    return out


def _write_json(path: Path, data: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


@handler("submitted")
async def submitted(ctx: Ctx, msg: dict) -> dict:
    """{job_id, url, values: {id: value}, fields: {id: {label, kind, source?, user_edited, options?}}, resume?:
    "tailored"|"original"}. Writes answers-sent.json and saves what is worth keeping; replies {saved}."""
    job_id = _job_id(ctx, msg, "submitted")
    url, resume = msg.get("url"), msg.get("resume")
    if not isinstance(url, str) or resume not in (None, "tailored", "original"):
        raise HelperError('submitted needs a url, and resume "tailored" or "original" when given', "bad_request")
    fields, values = _clean_fields(msg), msg["values"]
    sent = []
    for fid, f in fields.items():
        value = None if _consent(f["label"]) else values.get(fid)   # consent is the user's: never recorded
        sent.append({"id": fid, **f, "value": value})
    folder = store.job_folder(ctx.conn, job_id)
    record = {"at": db.now(), "url": url, "fields": sent}
    if resume:
        record["resume"] = resume
    _write_json(folder / SENT, record)
    company = pipeline.norm_company(db.get_job(ctx.conn, job_id)["company"] or "")
    path = Path(ctx.home) / "data" / "answers.yaml"
    rows = config.load_answers(path)   # one load, every change, one save: nothing else runs in between
    saved = 0
    for f in sent:
        entry = _bank_entry(f, f["value"], f"company:{company}")
        if entry is None:
            continue
        answer, kind, source, scope = entry
        old = next((r for r in rows if r.scope == scope and r.q == config.normalize_question(f["label"])), None)
        if source == "inferred" and old is not None and old.source != "inferred":
            continue   # a guess never replaces what the user said or approved
        try:
            put_answer(rows, f["label"], answer, kind, source, f["options"], scope)
        except HelperError:
            continue   # an empty question: nothing to keep
        saved += 1
    if saved:
        config.save_answers(path, rows)
    return {"saved": saved}


def _rel(path: Path, home: Path) -> str:
    try:
        return path.relative_to(home).as_posix()
    except ValueError:
        return str(path)


def _resume_variant(ctx: Ctx, folder: Path) -> str:
    """The résumé the application went with: the master when "Use original" was attached; else the tailored PDF
    (also when it is unknown, once tailoring is ready); else the master."""
    try:
        used = json.loads((folder / SENT).read_text(encoding="utf-8")).get("resume")
    except (OSError, ValueError, AttributeError):
        used = None
    ready = (state.read_state(folder) or {}).get("state") == "ready"
    if used == "tailored" or (used is None and ready):
        return _rel(folder / tailor.PDF, ctx.home)
    return _rel(resume_map.master_resume(ctx.home), ctx.home)


def _mark_applied(ctx: Ctx, job_id: int) -> dict:
    """Synchronous (one load-modify-save, nothing awaited in between)."""
    status = db.get_job(ctx.conn, job_id)["status"]
    if status not in OPEN:
        return {"confirmed": True, "status": status, "note": f"the job is {status}; left as it is"}
    folder = store.job_folder(ctx.conn, job_id)
    db.set_status(ctx.conn, job_id, "applied")   # also writes the application row (applied_at, follow-up date)
    cover = folder / COVER_PDF
    ctx.conn.execute("UPDATE applications SET resume_variant=?, cover_letter_path=? WHERE job_id=?",
                     (_resume_variant(ctx, folder), _rel(cover, ctx.home) if cover.is_file() else None, job_id))
    try:
        commands.refresh_tracker(ctx.conn)
    except Exception:   # the application is recorded; a tracker file that can't be written must not undo that
        log.warning("tracker not refreshed", exc_info=True)
    return {"confirmed": True, "status": "applied"}


@handler("confirm")
async def confirm(ctx: Ctx, msg: dict) -> dict:
    """{job_id, text}: the page after a submit. Claude decides whether it confirms the application."""
    job_id, text = _job_id(ctx, msg, "confirm"), msg.get("text")
    if not isinstance(text, str) or not text.strip():
        raise HelperError("confirm needs the page's text", "bad_request")
    prompt = "\n\n".join([CONFIRM_INSTRUCTIONS, data_block("page", text[:MAX_PAGE_CHARS])])
    reply = await ctx.runner.run("confirm", prompt, CONFIRM_SCHEMA)
    if reply.get("confirmed") is not True:
        return {"confirmed": False}
    return _mark_applied(ctx, job_id)


@handler("mark_applied")
async def mark_applied(ctx: Ctx, msg: dict) -> dict:
    return _mark_applied(ctx, _job_id(ctx, msg, "mark_applied"))
