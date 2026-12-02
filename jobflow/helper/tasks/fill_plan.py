"""Fill plan: one Claude call decides, for each form field, fill / ask_user / leave. Code checks then
enforce the rules Claude must not decide alone: options, consent, files, empty values and maxlength."""
import asyncio
import json
import logging
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from jobflow import db
from jobflow.helper import store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.helper.claude import Runner, data_block

log = logging.getLogger("jobflow.helper")

ACTIONS = ("fill", "ask_user", "leave")
SOURCES = ("profile", "answers", "resume", "inferred", "drafted")
STATED = {"profile", "answers", "resume"}
CHOICE_KINDS = {"select", "radio", "checkbox_group", "combobox"}
# The same pattern as the extension's CONSENT (widgets.ts): consent is the user's alone.
CONSENT = re.compile(r"agree|consent|terms|privacy|acknowledge|certify", re.IGNORECASE)
CONSENT_REASON = "consent is yours to give"
FILE_REASON = "résumé/cover handled separately"

_STR = {"type": "string"}
FILL_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": _STR,
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "value": {"anyOf": [_STR, {"type": "boolean"}, {"type": "array", "items": _STR}]},
                    "source": {"type": "string", "enum": list(SOURCES)},
                    "reason": _STR,
                    "question": _STR,
                },
                "required": ["id", "action"],
            },
        },
    },
    "required": ["items"],
}

INSTRUCTIONS = """\
Plan how to fill the user's job application form. The form's fields are in the data block named \
"fields". Each field has an id, a kind, a label, and may have a section, help text, whether it is \
required, its current value (the site's résumé parser may have filled it), a maxlength and options.

The sources, each in its own data block:
- "profile": the user's profile (YAML). Its eeo and eeo_if_no_decline keys are the user's EEO \
preferences.
- "answers": the user's answers bank (YAML). Entries of kind factual are facts about the user. An \
entry scoped company:<name> or job:<id> applies only to that company or job (see the "job" block). \
Entries of kind freetext were written for earlier applications: use them as context for similar \
questions, not word for word. Never use an entry of kind consent.
- "resume": the user's master résumé. "tailored_resume", when present: the résumé tailored for this \
job.
- "cover_letter", when present: the cover letter for this job.
- "job": this job's id, company, title and location. "posting": the job posting.

Reply with exactly one item per field id, covering every field, each with one action:
- fill: give the value and its source.
  - source profile, answers or resume: the value is stated outright in that source.
  - source inferred: you worked the value out from the sources; give a one-line reason.
  - source drafted: free text you wrote for this job, such as "Why do you want to work here?". \
Make it specific to this posting and concise, and state no fact about the user that the sources \
don't support.
- ask_user: give a short question for the user. Use it only when nothing in the sources gives a \
reasonable basis for an answer.
- leave: give a short reason. Leave consent, terms, privacy, acknowledgement and certification boxes \
and questions, CAPTCHAs, and file uploads. Leave an optional field blank when the user has no \
answer for it.

Inference policy (the user's choice): infer everything, and mark it. Answer every question you can \
reasonably work out, with source inferred and a reason:
- skill and years-of-experience questions: count the years from the dates of the jobs in the \
profile and résumé where the skill appears;
- willingness and preference questions (days on site, background checks, relocation, travel): judge \
them from the profile's availability and work_auth data and from earlier answers.
Work authorization and sponsorship: when the profile's work_auth covers the job's country (from the \
"job" block and the posting), answer from it with source profile. When it doesn't, infer the answer \
and mark it inferred.
EEO questions (gender, race or ethnicity, veteran status, disability, sexual orientation): follow \
the profile's eeo preferences. When the preference is to decline and the field offers no way to \
decline, use the option texts listed for that topic in eeo_if_no_decline, tried in order.

Values:
- select, radio, and combobox with options: the exact text of one of the field's options.
- checkbox_group: a list of the exact texts of the options to tick.
- checkbox (single): true or false.
- combobox without options: the text to type.
- date: YYYY-MM-DD. Other kinds: the text to enter, in the format the label or help asks for.
- Every value is a string, except a single checkbox (true or false) and a checkbox_group (a list).
- Never longer than the field's maxlength, in characters.
- A field whose current value is right: fill it with that value. A field holding a wrong value (for \
example a résumé parser's mistake): fill it with the right one."""

SHORTEN = """\
The answer in the data block named "answer" is too long for a form field that allows at most \
{limit} characters; the field's label is in the block named "label". Rewrite the answer in at most \
{limit} characters. Keep its meaning and its most important points, and add nothing new."""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_text(path: Path) -> str:
    """The plain text of a .docx, one line per paragraph (table cells included)."""
    try:
        with zipfile.ZipFile(path) as z:
            root = ElementTree.fromstring(z.read("word/document.xml"))
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError):
        return ""
    out: list[str] = []

    def walk(el: ElementTree.Element) -> None:
        for child in el:
            if child.tag == _W + "t":
                out.append(child.text or "")
            elif child.tag == _W + "tab":
                out.append("\t")
            elif child.tag in (_W + "br", _W + "cr"):
                out.append("\n")
            else:
                walk(child)
                if child.tag == _W + "p":
                    out.append("\n")

    walk(root)
    return "\n".join(line for line in "".join(out).splitlines() if line.strip())


def _resume_text(home: Path) -> str:
    """The master résumé's text. Task 14 replaces this with resume.blocks.extract_blocks."""
    return _docx_text(Path(home) / "data" / "resumes" / "resume.docx")


def _tailor_ready(folder: Path) -> bool:
    try:
        return json.loads(_read(folder / "tailor.json")).get("state") == "ready"
    except (ValueError, AttributeError):
        return False


def build_prompt(ctx: Ctx, job_id: int, fields: list[dict]) -> str:
    job = db.get_job(ctx.conn, job_id)
    folder = store.job_folder(ctx.conn, job_id)
    data = Path(ctx.home) / "data"
    about = f"id: {job_id}\ncompany: {job['company']}\ntitle: {job['title']}\nlocation: {job['location'] or ''}"
    blocks = [
        ("fields", "[\n" + ",\n".join(json.dumps(f, ensure_ascii=False) for f in fields) + "\n]"),
        ("job", about),
        ("posting", _read(Path(ctx.home) / job["jd_path"]) if job["jd_path"] else ""),
        ("profile", _read(data / "profile.yaml")),
        ("answers", _read(data / "answers.yaml")),
        ("resume", _resume_text(ctx.home)),
    ]
    if _tailor_ready(folder):
        blocks.append(("tailored_resume", _docx_text(folder / "resume.docx")))
    if (folder / "cover-letter.md").exists():
        blocks.append(("cover_letter", _read(folder / "cover-letter.md")))
    return "\n\n".join([INSTRUCTIONS, *(data_block(name, text) for name, text in blocks)])


def _fold(s: str) -> str:
    return " ".join(s.split()).casefold()


def _option(options: list, value: object) -> str | None:
    """The option `value` names: an exact match, else the one option equal to it ignoring case and spacing."""
    if not isinstance(value, str):
        return None
    if value in options:
        return value
    hits = [o for o in options if isinstance(o, str) and _fold(o) == _fold(value)]
    return hits[0] if len(hits) == 1 else None


def _as_list(value: object) -> list:
    return value if isinstance(value, list) else [value]


def _empty(value: object) -> bool:
    if isinstance(value, list):
        return not any(isinstance(v, str) and v.strip() for v in value)
    return value is None or (isinstance(value, str) and not value.strip())


def _leave(fid: str, reason: str) -> dict:
    return {"id": fid, "action": "leave", "reason": reason}


def _ask(field: dict, question: object = None) -> dict:
    q = question.strip() if isinstance(question, str) else ""
    return {"id": field["id"], "action": "ask_user", "question": q or field.get("label") or field["id"]}


def _check_fill(field: dict, item: dict) -> dict:
    fid, kind, options = field["id"], field.get("kind"), field.get("options") or []
    value = item.get("value")
    if _empty(value):
        return _leave(fid, "no value")
    if kind == "checkbox_group" or (kind == "select" and isinstance(value, list)):
        members = [_option(options, v) for v in _as_list(value) if not _empty(v)]
        if None in members:
            return _ask(field)
        value = list(dict.fromkeys(members))
    elif kind in ("select", "radio") or (kind == "combobox" and options):
        value = _option(options, value)
        if value is None:
            return _ask(field)
    if kind in CHOICE_KINDS and any(CONSENT.search(str(v)) for v in _as_list(value)):
        return _leave(fid, CONSENT_REASON)
    source = item.get("source") if item.get("source") in SOURCES else "inferred"   # never green by default
    reason = item.get("reason").strip() if isinstance(item.get("reason"), str) else ""
    out = {"id": fid, "action": "fill", "value": value, "source": source}
    if reason or source == "inferred":
        out["reason"] = reason or "inferred"
    return out


def _check(field: dict, item: dict | None) -> dict:
    if field.get("kind") == "file":
        return _leave(field["id"], FILE_REASON)
    if field.get("kind") == "checkbox" and CONSENT.search(field.get("label") or ""):
        return _leave(field["id"], CONSENT_REASON)
    if item is None:
        return _ask(field) if field.get("required") else _leave(field["id"], "not planned")
    if item.get("action") == "fill":
        return _check_fill(field, item)
    if item.get("action") == "leave":
        reason = item.get("reason")
        return _leave(field["id"], reason.strip() if isinstance(reason, str) and reason.strip() else "left blank")
    return _ask(field, item.get("question"))


def check_items(fields: list[dict], planned: list) -> list[dict]:
    """Exactly one checked item per field, in field order. Claude's first item per id wins; unknown ids drop."""
    by_id: dict[str, dict] = {}
    for item in planned:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            by_id.setdefault(item["id"], item)
    return [_check(f, by_id.get(f["id"])) for f in fields]


def _truncate(text: str, limit: int) -> str:
    """Cut to `limit` characters at the last word boundary (mid-word only when one word is too long)."""
    cut = text[:limit]
    if len(text) > limit and not text[limit].isspace():
        m = re.match(r"(?s)(.*\S)\s", cut)
        if m:
            cut = m.group(1)
    return cut.rstrip().rstrip(",;:").rstrip()


async def _shorten(runner: Runner, field: dict, item: dict, limit: int) -> dict:
    value, source = item["value"], item["source"]
    prompt = "\n\n".join([SHORTEN.format(limit=limit), data_block("label", field.get("label") or ""),
                          data_block("answer", value)])
    # The limit is stated, not enforced: an over-long reply is cut below instead of failing validation.
    schema = {"type": "object", "required": ["value"],
              "properties": {"value": {"type": "string", "description": f"at most {limit} characters"}}}
    try:
        short = (await runner.run("fill_shorten", prompt, schema)).get("value")
    except HelperError as e:
        log.warning("fill_shorten for %s failed (%s); truncating", field["id"], e)
        short = None
    if isinstance(short, str) and short.strip():
        value = short.strip()
        if source in STATED:
            source = "drafted"   # reworded by Claude, so no longer stated outright
    if len(value) > limit:
        value = _truncate(value, limit)
    return {**item, "value": value, "source": source}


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

    return list(await asyncio.gather(*(fit(i) for i in items)))


async def fill_plan(ctx: Ctx, job_id: int, fields: list[dict], has_password: bool = False) -> list[dict]:
    if has_password or any(f.get("kind") == "password" for f in fields):
        raise HelperError("this page has a password field, so it is not an application form",
                          "not_application_form")
    if not fields:
        return []
    reply = await ctx.runner.run("fill_plan", build_prompt(ctx, job_id, fields), FILL_SCHEMA)
    items = check_items(fields, reply.get("items") or [])
    return await enforce_maxlength(ctx.runner, fields, items)


def counts(items: list[dict]) -> dict:
    out = {"fill": 0, "ask_user": 0, "leave": 0, "inferred": 0, "drafted": 0}
    for item in items:
        out[item["action"]] += 1
        if item["action"] == "fill" and item["source"] in ("inferred", "drafted"):
            out[item["source"]] += 1
    return out


@handler("fill_plan")
async def fill_plan_handler(ctx: Ctx, msg: dict) -> dict:
    job_id, fields = msg.get("job_id"), msg.get("fields")
    if (not isinstance(job_id, int) or isinstance(job_id, bool) or not isinstance(fields, list)
            or not all(isinstance(f, dict) and isinstance(f.get("id"), str) for f in fields)):
        raise HelperError("fill_plan needs job_id and a list of fields with ids", "bad_request")
    try:
        items = await fill_plan(ctx, job_id, fields, has_password=msg.get("has_password") is True)
    except db.NotFound as e:
        raise HelperError(str(e), "bad_request") from None
    return {"items": items, "counts": counts(items)}
