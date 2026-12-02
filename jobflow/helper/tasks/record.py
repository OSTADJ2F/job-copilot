"""What was sent, and whether it went through (spec §6.6-6.7).

`submitted`: the extension captured every filled value when the user clicked Submit. They are written to the job
folder's answers-sent.json, and the answers worth keeping go to the answers bank.
`confirm`: the page after the submit, asked of Claude: if it confirms the application, the job becomes `applied`.
`mark_applied`: the same without Claude (the panel's Mark applied button)."""
import json
import logging
import os
import re
import tempfile
from collections import Counter
from pathlib import Path

from jobflow import commands, config, db, pipeline
from jobflow.helper import store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.helper.claude import data_block
from jobflow.helper.tasks.answers import FREE_TEXT, put_answer
from jobflow.helper.tasks.documents import COVER_PDF, _job_id
from jobflow.helper.tasks.fill_plan import CHOICE_KINDS, CONSENT, CONSENT_QUESTION, EEO
from jobflow.resume import resume_map, tailor
from jobflow.resume.cover import LETTER
from jobflow.resume import tailor_state as state

log = logging.getLogger("jobflow.helper")

SENT = "answers-sent.json"
NOT_RECORDED = "[not recorded]"   # what answers-sent.json holds for a secret field's value
MAX_PAGE_CHARS = 20_000
OPEN = ("saved", "applying")   # the statuses a confirmed submit moves to applied

CONFIRM_SCHEMA = {"type": "object", "properties": {"confirmed": {"type": "boolean"}}, "required": ["confirmed"]}
CONFIRM_INSTRUCTIONS = """\
A job application was just submitted from a web form. The text of the page the browser shows now is in the \
data block "page". Decide whether the page clearly says that a job application was submitted or received: \
for example "Thank you for applying", "Your application has been submitted" or "We received your application", \
or a confirmation number for the application.

Reply false for anything else: a newsletter or job-alert sign-up, a search page, a login page, an error page, \
the same form again with validation errors or missing-field messages, a next step of a form, or a page that only \
says something general such as "we'll be in touch" without saying an application was submitted or received. \
When in doubt, reply false."""

# Labels of answers that belong to one job or one moment: the fill plan works them out each time from the profile.
JOB_SPECIFIC = re.compile(r"\b(salary|compensation|pay|rate|start date|available|availability|notice)\b"
                          r"|how did you (hear|find)|\breferr|please specify|^other\b|^source\??$|cover letter|message to", re.IGNORECASE)


def _consent(f: dict, value) -> bool:
    """Consent, by the fill plan's rule: a checkbox whose label says so, a question that asks for consent (any kind), or
    a choice whose value says so."""
    label, kind = f["label"], f["kind"]
    if (kind == "checkbox" and CONSENT.search(label)) or CONSENT_QUESTION.search(label):
        return True
    chosen = value if isinstance(value, list) else [value]
    return kind in CHOICE_KINDS and any(isinstance(v, str) and CONSENT.search(v) for v in chosen)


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
    if (kind == "file" or config.SECRET.search(label) or _consent(f, value) or EEO.search(label)
            or JOB_SPECIFIC.search(label)):
        return None
    answer = _text_answer(value)
    if answer is None:
        return None
    free = kind in FREE_TEXT or source == "drafted"   # a drafted answer is written for this job, in any kind of field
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
    if db.get_job(ctx.conn, job_id)["status"] not in OPEN:   # applied (in another tab, say), closed...: nothing to record
        return {"saved": 0, "ignored": "not open"}
    url, resume, cover = msg.get("url"), msg.get("resume"), msg.get("cover")
    if not isinstance(url, str) or resume not in (None, "tailored", "original") or cover not in (None, "pdf", "text"):
        raise HelperError('submitted needs a url; resume is "tailored" or "original", cover "pdf" or "text", when given',
                          "bad_request")
    fields, values = _clean_fields(msg), msg["values"]
    if not fields:   # nothing captured: it must not replace what an earlier submit recorded
        return {"saved": 0, "ignored": "empty"}
    sent = []
    for fid, f in fields.items():
        value = values.get(fid)
        if _consent(f, value):   # consent is never recorded
            value = None
        elif config.SECRET.search(f["label"]):   # nor a password, an ID number, bank or card details
            value = NOT_RECORDED
        sent.append({"id": fid, **f, "value": value})
    folder = store.job_folder(ctx.conn, job_id)
    record = {"at": db.now(), "url": url, "fields": sent, "cover": cover}
    if resume:
        record["resume"] = resume
    _write_json(folder / SENT, record)
    repeated = {q for q, n in Counter(config.normalize_question(f["label"]) for f in sent).items() if n > 1}
    company = pipeline.norm_company(db.get_job(ctx.conn, job_id)["company"] or "")
    path = Path(ctx.home) / "data" / "answers.yaml"
    rows = config.load_answers(path)   # one load, every change, one save: nothing else runs in between
    saved = 0
    for f in sent:
        entry = _bank_entry(f, f["value"], f"company:{company}")
        if entry is None or config.normalize_question(f["label"]) in repeated:   # a label twice: a work-history block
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


def _sent(folder: Path) -> dict:
    try:
        data = json.loads((folder / SENT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _resume_variant(ctx: Ctx, folder: Path, used) -> str:
    """The résumé the application went with: the master when "Use original" was attached; else the tailored PDF
    (also when it is unknown, once tailoring is ready); else the master."""
    ready = (state.read_state(folder) or {}).get("state") == "ready"
    if used == "tailored" or (used is None and ready):
        return _rel(folder / tailor.PDF, ctx.home)
    return _rel(resume_map.master_resume(ctx.home), ctx.home)


def _cover_path(ctx: Ctx, folder: Path, delivered) -> str | None:
    """The cover letter file the form got (the PDF attached, or the letter's text), when it was delivered and exists."""
    name = {"pdf": COVER_PDF, "text": LETTER}.get(delivered)
    return _rel(folder / name, ctx.home) if name and (folder / name).is_file() else None


def _mark_applied(ctx: Ctx, job_id: int) -> dict:
    """Synchronous (one load-modify-save, nothing awaited in between)."""
    status = db.get_job(ctx.conn, job_id)["status"]
    if status not in OPEN:
        return {"confirmed": True, "status": status, "note": f"the job is {status}; left as it is"}
    folder = store.job_folder(ctx.conn, job_id)
    sent = _sent(folder)
    # the status and the application row (applied_at, follow-up date, résumé and cover letter) in one transaction
    db.set_status(ctx.conn, job_id, "applied", resume_variant=_resume_variant(ctx, folder, sent.get("resume")),
                  cover_letter_path=_cover_path(ctx, folder, sent.get("cover")))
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


# ---- My jobs and per-site settings (spec §6.8, §6.6)

LISTED = ("saved", "applying", "applied", *sorted(db.OUTCOMES))   # what My jobs shows
MAX_JOBS = 200
MAX_HOST = 253
SITE_SETTINGS = "site-settings.json"


def _row(r) -> dict:
    return {"id": r["id"], "key": r["dedupe_key"], "company": r["company"], "title": r["title"], "status": r["status"],
            "applied_at": r["applied_at"], "url": r["url"] or r["apply_url"]}


def _job_row(ctx: Ctx, job_id: int) -> dict:
    return _row(ctx.conn.execute(
        "SELECT j.*, a.applied_at FROM jobs j LEFT JOIN applications a ON a.job_id = j.id WHERE j.id=?", (job_id,)).fetchone())


@handler("jobs_list")
async def jobs_list(ctx: Ctx, msg: dict) -> dict:
    """{status?}: the saved, applying and applied-or-later jobs, newest status change first, at most 200."""
    status = msg.get("status")
    if status is not None and status not in LISTED:
        raise HelperError(f"status must be one of {', '.join(LISTED)}", "bad_request")
    wanted = (status,) if status else LISTED
    rows = ctx.conn.execute(
        "SELECT j.*, a.applied_at FROM jobs j LEFT JOIN applications a ON a.job_id = j.id "
        f"WHERE j.status IN ({','.join('?' * len(wanted))}) "
        "ORDER BY COALESCE((SELECT MAX(id) FROM events WHERE job_id = j.id), 0) DESC, j.id DESC LIMIT ?",
        (*wanted, MAX_JOBS)).fetchall()
    return {"jobs": [_row(r) for r in rows]}


@handler("job_update")
async def job_update(ctx: Ctx, msg: dict) -> dict:
    """{job_id, status?, note?}: the status first (a refused move writes nothing), then the note; replies the row.
    The status is an outcome only (db.OUTCOMES): applied goes through mark_applied, which records the application."""
    job_id = _job_id(ctx, msg, "job_update")
    status, note = msg.get("status"), msg.get("note")
    if status is not None and (not isinstance(status, str) or status not in db.OUTCOMES):
        raise HelperError(f"status must be one of {', '.join(sorted(db.OUTCOMES))}", "bad_request")
    if note is not None and not isinstance(note, str):
        raise HelperError("note must be text", "bad_request")
    note = note.strip() if note else None
    if not status and not note:
        raise HelperError("job_update needs a status or a note", "bad_request")
    if status:
        try:
            db.set_status(ctx.conn, job_id, status)
        except db.TransitionError as e:
            raise HelperError(str(e), "bad_request") from None
    if note:
        db.add_note(ctx.conn, job_id, note)
    try:
        commands.refresh_tracker(ctx.conn)
    except Exception:   # the change is saved; a tracker file that can't be written must not undo it
        log.warning("tracker not refreshed", exc_info=True)
    return _job_row(ctx, job_id)


def _site_settings(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _both(entry) -> dict:
    entry = entry if isinstance(entry, dict) else {}
    return {"auto_digest": entry.get("auto_digest") is not False, "auto_fill": entry.get("auto_fill") is not False}


@handler("site_settings")
async def site_settings(ctx: Ctx, msg: dict) -> dict:
    """{get: true} -> {settings: {host: {auto_digest, auto_fill}}}; {host, auto_digest?, auto_fill?} sets them (both
    default to true) and replies {host, auto_digest, auto_fill}."""
    path = Path(ctx.home) / "data" / SITE_SETTINGS
    if msg.get("get") is True:
        return {"settings": {h: _both(e) for h, e in _site_settings(path).items()}}
    host = msg.get("host")
    host = host.strip().lower() if isinstance(host, str) else ""
    if not host or len(host) > MAX_HOST:
        raise HelperError(f"site_settings needs a host of 1-{MAX_HOST} characters", "bad_request")
    given = {k: msg[k] for k in ("auto_digest", "auto_fill") if k in msg}
    if any(not isinstance(v, bool) for v in given.values()):
        raise HelperError("auto_digest and auto_fill must be true or false", "bad_request")
    settings = _site_settings(path)
    merged = {**_both(settings.get(host)), **given}
    settings[host] = merged
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(path, settings)
    return {"host": host, **merged}
