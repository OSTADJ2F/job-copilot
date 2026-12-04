"""Fill plan: one Claude call decides, for each form field, fill / ask_user / leave. Code checks then
enforce the rules Claude must not decide alone: options, consent, EEO, secrets, files, empty values, maxlength,
and amber marking for any value that isn't stated outright."""
import asyncio
import json
import logging
import re
import zipfile
from pathlib import Path

from docx.opc.exceptions import PackageNotFoundError
from lxml import etree

from jobflow import db
from jobflow.config import SECRET
from jobflow.helper import store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.helper.claude import ClaudeTaskError, Runner, data_block
from jobflow.helper.tasks import plan_cache
from jobflow.helper.tasks.fill_prompts import (CATEGORIES, FILL_SCHEMA, FIX_INSTRUCTIONS, FIX_SCHEMA, INSTRUCTIONS, SHORTEN,
                                               SOURCES, shorten_schema)
from jobflow.resume import resume_map
from jobflow.resume import tailor_state as state
from jobflow.resume.blocks import plain_text
from jobflow.resume.tailor import DOCX as TAILORED_DOCX

log = logging.getLogger("jobflow.helper")

STATED = {"profile", "answers", "resume"}
STRICT_KINDS = {"select", "radio", "checkbox_group"}
CHOICE_KINDS = STRICT_KINDS | {"combobox"}
# The same pattern as the extension's CONSENT (widgets.ts): consent is the user's alone.
CONSENT = re.compile(r"agree|consent|terms|privacy|acknowledge|certify", re.IGNORECASE)
# EEO and Canadian employment-equity questions: never inferred (nor drafted), never banked.
EEO = re.compile(r"\b(?:gender|sex|race|racial|racializ(?:ed|ation)|racialis(?:ed|ation)|ethnic(?:ity)?|hispanic"
                 r"|latin[oax]|veterans?|disabilit(?:y|ies)|disabled|sexual\s+orientation|transgender|pronouns?"
                 r"|(?:2s)?lgbt\w*|two[\s-]+spirit(?:ed)?|indigenous|aboriginal|first\s+nations?|m[ée]tis|inuit|inuk"
                 r"|visible\s+minorit(?:y|ies))\b", re.IGNORECASE)
# A question that asks for consent, whatever its kind; the same pattern as CONSENT_QUESTION in the
# extension's widgets.ts.
CONSENT_QUESTION = re.compile(r"\bI (?:hereby )?(?:agree|accept|consent|acknowledge|certify|confirm|understand)\b"
                              r"|\b(?:do|will) you (?:hereby )?(?:agree|accept|consent|acknowledge|certify|confirm)\b"
                              r"|\bconsent\b|privacy (?:policy|notice|statement)|terms (?:of|and) (?:use|service|conditions)"
                              r"|data (?:processing|retention) (?:consent|policy|agreement|notice)"
                              r"|\bprivacy acknowledg(?:e|ement)\b|\backnowledg(?:e|ement) (?:of|that)\b", re.IGNORECASE)
CONSENT_REASON = "consent is yours to give"
FILE_REASON = "résumé/cover handled separately"
SECRET_REASON = "ID, bank and card details are yours to enter"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


# What reading a missing or broken .docx raises.
_UNREADABLE = (OSError, KeyError, ValueError, zipfile.BadZipFile, PackageNotFoundError, etree.LxmlError)


def _docx_text(path: Path) -> str:
    """A .docx's plain text; "" when it is missing or can't be read, since the plan can go without it."""
    try:
        return plain_text(path)
    except _UNREADABLE as e:
        if path.exists():
            log.warning("fill_plan: can't read %s (%s)", path.name, e)
        return ""


def _resume_texts(home: Path, folder: Path) -> tuple[str, str | None]:
    """The master résumé's text, and the tailored résumé's when tailoring is ready for the master as it is now
    (else None). Blocking: run it in a worker thread."""
    master = _docx_text(resume_map.master_resume(home))
    ready = state.is_ready(state.read_state(folder), home)
    return master, _docx_text(folder / TAILORED_DOCX) if ready else None


TARGETS = ('Plan only the fields in "fields". The fields in "context_fields" are the rest of the form, for context; '
           "never return an item for them.")


def _fields_text(fields: list[dict]) -> str:
    return "[\n" + ",\n".join(json.dumps(f, ensure_ascii=False) for f in fields) + "\n]"


async def build_prompt(ctx: Ctx, job_id: int, fields: list[dict], context: list[dict] | None = None) -> str:
    """The plan's prompt for `fields`; `context`, when given, is the rest of the form, which is never planned."""
    job = db.get_job(ctx.conn, job_id)
    folder = store.job_folder(ctx.conn, job_id)
    data = Path(ctx.home) / "data"
    master, tailored = await asyncio.to_thread(_resume_texts, Path(ctx.home), folder)
    about = f"id: {job_id}\ncompany: {job['company']}\ntitle: {job['title']}\nlocation: {job['location'] or ''}"
    blocks = [("fields", _fields_text(fields))]
    if context:
        blocks.append(("context_fields", _fields_text(context)))
    blocks += [
        ("job", about),
        ("posting", _read(Path(ctx.home) / job["jd_path"]) if job["jd_path"] else ""),
        ("profile", _read(data / "profile.yaml")),
        ("answers", _read(data / "answers.yaml")),
        ("resume", master),
    ]
    if tailored is not None:
        blocks.append(("tailored_resume", tailored))
    if (folder / "cover-letter.md").exists():
        blocks.append(("cover_letter", _read(folder / "cover-letter.md")))
    head = [INSTRUCTIONS, TARGETS] if context else [INSTRUCTIONS]
    return "\n\n".join([*head, *(data_block(name, text) for name, text in blocks)])


def _fold(s: str) -> str:
    return " ".join(s.split()).casefold()


def _as_list(value: object) -> list:
    return value if isinstance(value, list) else [value]


def _show(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)


def _key(value: object) -> list[str]:
    return sorted(_fold(_show(v)) for v in _as_list(value))


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n - 1] + "…"


def _number_text(value: object) -> object:
    """A number becomes the text to enter (5.0 as "5"); anything else is returned unchanged."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(int(value)) if float(value).is_integer() else str(value)
    return value


def _option(options: list, value: object) -> str | None:
    """The option `value` names: an exact match, else the one option equal to it ignoring case and spacing."""
    if not isinstance(value, str):
        return None
    if value in options:
        return value
    hits = [o for o in options if isinstance(o, str) and _fold(o) == _fold(value)]
    return hits[0] if len(hits) == 1 else None


def _empty(value: object) -> bool:
    if isinstance(value, list):
        return not any(isinstance(v, str) and v.strip() for v in value)
    return value is None or (isinstance(value, str) and not value.strip())


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _leave(fid: str, reason: str) -> dict:
    return {"id": fid, "action": "leave", "reason": reason}


def _ask(field: dict, question: object = None) -> dict:
    q = _text(question) or field.get("label") or field["id"]
    return {"id": field["id"], "action": "ask_user", "question": q}


def _fill(fid: str, value: object, source: str, reason: str) -> dict:
    out = {"id": fid, "action": "fill", "value": value, "source": source}
    if reason or source == "inferred":
        out["reason"] = reason or "inferred"
    return out


def _check_fill(field: dict, item: dict) -> dict:
    fid, kind, options = field["id"], field.get("kind"), field.get("options") or []
    value = _number_text(item.get("value"))
    if _empty(value):
        return _leave(fid, "no value")
    if kind == "checkbox_group" or (kind == "select" and isinstance(value, list)):
        members = [_option(options, v) for v in _as_list(value) if not _empty(v)]
        if None in members:
            return _ask(field)
        value = list(dict.fromkeys(members))
    elif kind in STRICT_KINDS:
        value = _option(options, value)
        if value is None:
            return _ask(field)
    elif kind == "combobox":
        value = _option(options, value) or value   # options may be partial: an unlisted value is typed
    if kind in CHOICE_KINDS and any(CONSENT.search(str(v)) for v in _as_list(value)):
        return _leave(fid, CONSENT_REASON)
    source = item.get("source") if item.get("source") in SOURCES else "inferred"   # never green by default
    if source not in STATED and EEO.search(field.get("label") or ""):
        return _ask(field)   # EEO answers are never inferred (nor drafted)
    reason = _text(item.get("reason"))
    current = field.get("value")   # an unticked box (False) is not a value the site set
    if source in STATED and current is not False and not _empty(current) and _key(current) != _key(value):
        source, reason = "inferred", f"replaced the site's value: {_clip(_show(current), 40)}"
    return _fill(fid, value, source, reason)


def _check(field: dict, item: dict | None) -> dict:
    if field.get("kind") == "file":
        return _leave(field["id"], FILE_REASON)
    label = field.get("label") or ""
    if SECRET.search(label):   # whatever the plan says: never filled, inferred or asked for (and so never saved)
        return _leave(field["id"], SECRET_REASON)
    if (field.get("kind") == "checkbox" and CONSENT.search(label)) or CONSENT_QUESTION.search(label):
        return _leave(field["id"], CONSENT_REASON)
    if item is None:
        return _ask(field) if field.get("required") else _leave(field["id"], "not planned")
    if item.get("action") == "fill":
        return _check_fill(field, item)
    if item.get("action") == "leave":
        return _leave(field["id"], _text(item.get("reason")) or "left blank")
    return _ask(field, item.get("question"))


def _category(item: dict | None) -> str:
    c = item.get("category") if item else None
    return c if c in CATEGORIES else "other"


def check_items(fields: list[dict], planned: list) -> list[dict]:
    """Exactly one checked item per field, in field order, each with its category (anything Claude did not name as one
    of the ten is other). Claude's first item per id wins; unknown ids (a context field's included) drop."""
    ids = {f["id"] for f in fields}
    by_id: dict[str, dict] = {}
    duplicate = misnamed = 0
    for item in planned:
        fid = item.get("id") if isinstance(item, dict) else None
        if not isinstance(fid, str) or fid not in ids:
            misnamed += 1
        elif fid in by_id:
            duplicate += 1
        else:
            by_id[fid] = item
    if duplicate or misnamed or len(by_id) < len(ids):
        log.warning("fill_plan: Claude's items omit %d, duplicate %d and misname %d field ids",
                    len(ids) - len(by_id), duplicate, misnamed)
    return [{**_check(f, by_id.get(f["id"])), "category": _category(by_id.get(f["id"]))} for f in fields]


def _truncate(text: str, limit: int) -> str:
    """Cut to `limit` characters at the last word boundary (mid-word only when one word is too long)."""
    cut = text[:limit]
    if len(text) > limit and not text[limit].isspace():
        m = re.match(r"(?s)(.*\S)\s", cut)
        if m:
            cut = m.group(1)
    return cut.rstrip().rstrip(",;:").rstrip()


async def _shorten(runner: Runner, field: dict, item: dict, limit: int) -> dict:
    value = item["value"]
    prompt = "\n\n".join([SHORTEN.format(limit=limit), data_block("label", field.get("label") or ""),
                          data_block("answer", value)])
    try:
        short = (await runner.run("fill_shorten", prompt, shorten_schema(limit))).get("value")
    except ClaudeTaskError as e:   # a usage limit is not caught: the panel must show it
        log.warning("fill_shorten for %s failed (%s); truncating", field["id"], e)
        short = None
    if isinstance(short, str) and short.strip():
        value = short.strip()
    if len(value) > limit:
        value = _truncate(value, limit)
    if item["source"] in STATED:   # no longer stated outright
        return {**item, "value": value, "source": "inferred", "reason": f"shortened to fit {limit} characters"}
    return {**item, "value": value}


async def enforce_maxlength(runner: Runner, fields: list[dict], items: list[dict]) -> list[dict]:
    """A text value over its field's maxlength gets one shorten request, then a word-boundary cut."""
    by_id = {f["id"]: f for f in fields}

    async def fit(item: dict) -> dict:
        field = by_id[item["id"]]
        limit = field.get("maxlength")
        if (item["action"] != "fill" or not isinstance(item["value"], str) or not isinstance(limit, int)
                or isinstance(limit, bool) or limit <= 0 or len(item["value"]) <= limit):
            return item
        return await _shorten(runner, field, item, limit)

    # Let every request finish before raising, so no task is left running unobserved.
    results = await asyncio.gather(*(fit(i) for i in items), return_exceptions=True)
    for r in results:
        if isinstance(r, BaseException):
            raise r
    return results


async def fill_plan(ctx: Ctx, job_id: int, fields: list[dict], has_password: bool = False,
                    targets: list[str] | None = None) -> list[dict]:
    """One item per target field (every field when `targets` is None); the other fields go along as context."""
    if has_password or any(f.get("kind") == "password" for f in fields):
        raise HelperError("this page has a password field, so it is not an application form",
                          "not_application_form")
    wanted = set(targets) if targets is not None else None
    planned = [f for f in fields if wanted is None or f["id"] in wanted]
    context = [f for f in fields if wanted is not None and f["id"] not in wanted]
    if not planned:
        return []
    reply = await ctx.runner.run("fill_plan", await build_prompt(ctx, job_id, planned, context), FILL_SCHEMA)
    items = check_items(planned, reply.get("items") or [])
    return await enforce_maxlength(ctx.runner, planned, items)


def counts(items: list[dict]) -> dict:
    out = {"fill": 0, "ask_user": 0, "leave": 0, "inferred": 0, "drafted": 0}
    for item in items:
        out[item["action"]] += 1
        if item["action"] == "fill" and item["source"] in ("inferred", "drafted"):
            out[item["source"]] += 1
    return out


def _reuse(field: dict, item: dict) -> dict | None:
    """A cached item, checked again against the field as sent now: None when the check changes it (an option gone,
    another kind) or its value no longer fits the field's maxlength."""
    checked = _check(field, {**item, "id": field["id"]})
    if checked["action"] != item.get("action"):
        return None
    if checked["action"] == "fill":
        limit = field.get("maxlength")
        if _key(checked["value"]) != _key(item.get("value")):
            return None
        if isinstance(checked["value"], str) and isinstance(limit, int) and not isinstance(limit, bool) and 0 < limit < len(checked["value"]):
            return None
    return {**checked, "category": _category(item)}


async def plan_with_cache(ctx: Ctx, job_id: int, fields: list[dict], sigs: dict[str, str], has_password: bool,
                          targets: list[str] | None) -> tuple[list[dict], list[str]]:
    """fill_plan for the targets, reusing what the job's plan cache holds for a field's sig; what Claude plans now
    (fill and leave, never ask_user) goes into the cache. Returns the items in field order and the ids reused."""
    if has_password or any(f.get("kind") == "password" for f in fields):
        return await fill_plan(ctx, job_id, fields, has_password, targets), []   # refused there
    wanted = set(targets) if targets is not None else {f["id"] for f in fields}
    planned = [f for f in fields if f["id"] in wanted]
    folder = store.job_folder(ctx.conn, job_id)
    inputs = plan_cache.inputs_hash(ctx, job_id)   # small files; the database stays on its own thread
    cache = await asyncio.to_thread(plan_cache.load, folder, inputs)
    reused: dict[str, dict] = {}
    for f in planned:
        hit = cache.get(sigs.get(f["id"], ""))
        item = _reuse(f, hit) if hit else None
        if item:
            reused[f["id"]] = item
    rest = [f["id"] for f in planned if f["id"] not in reused]
    fresh = await fill_plan(ctx, job_id, fields, targets=rest if reused or targets is not None else None) if rest else []
    by_id = {**reused, **{i["id"]: i for i in fresh}}
    new = {sigs[i["id"]]: {k: v for k, v in i.items() if k != "id"} for i in fresh
           if i["action"] in ("fill", "leave") and isinstance(sigs.get(i["id"]), str)}
    if new:
        await asyncio.to_thread(plan_cache.store, folder, inputs, {**cache, **new})
    return [by_id[f["id"]] for f in planned if f["id"] in by_id], [f["id"] for f in planned if f["id"] in reused]


@handler("fill_plan")
async def fill_plan_handler(ctx: Ctx, msg: dict) -> dict:
    job_id, fields, targets, sigs = msg.get("job_id"), msg.get("fields"), msg.get("targets"), msg.get("sigs")
    if (not isinstance(job_id, int) or isinstance(job_id, bool) or not isinstance(fields, list)
            or not all(isinstance(f, dict) and isinstance(f.get("id"), str) for f in fields)
            or (targets is not None and (not isinstance(targets, list) or not all(isinstance(t, str) for t in targets)))
            or (sigs is not None and (not isinstance(sigs, dict) or not all(isinstance(v, str) for v in sigs.values())))):
        raise HelperError("fill_plan needs job_id, a list of fields with ids, targets as a list of ids and sigs as "
                          "{id: sig}", "bad_request")
    has_password = msg.get("has_password") is True
    try:
        if sigs:
            items, cached = await plan_with_cache(ctx, job_id, fields, sigs, has_password, targets)
        else:
            items, cached = await fill_plan(ctx, job_id, fields, has_password=has_password, targets=targets), []
    except db.NotFound as e:
        raise HelperError(str(e), "bad_request") from None
    return {"items": items, "counts": counts(items), "cached": cached}


FIX_HTML_LIMIT = 8000


@handler("field_fix")
async def field_fix_handler(ctx: Ctx, msg: dict) -> dict:
    """Claude's action list for one field whose value did not stick (run by the extension's content script)."""
    job_id, field, html = msg.get("job_id"), msg.get("field"), msg.get("html")
    target, attempts = msg.get("target"), msg.get("attempts", [])
    label = field.get("label") if isinstance(field, dict) else field
    if (not isinstance(job_id, int) or isinstance(job_id, bool) or not isinstance(label, str)
            or not isinstance(html, str)
            or not (isinstance(target, (str, bool)) or (isinstance(target, list) and all(isinstance(t, str) for t in target)))
            or not isinstance(attempts, list) or not all(isinstance(a, str) for a in attempts)):
        raise HelperError("field_fix needs job_id, a field, html, a target and a list of attempts", "bad_request")
    try:
        db.get_job(ctx.conn, job_id)
    except db.NotFound as e:
        raise HelperError(str(e), "bad_request") from None
    wanted = json.dumps(target) if isinstance(target, (bool, list)) else target
    prompt = "\n\n".join([FIX_INSTRUCTIONS, data_block("field_label", label), data_block("target", wanted),
                          data_block("attempts", "\n".join(attempts) or "(none)"),
                          data_block("field_html", html[:FIX_HTML_LIMIT])])
    reply = await ctx.runner.run("field_fix", prompt, FIX_SCHEMA)
    return {"actions": reply.get("actions") or []}
