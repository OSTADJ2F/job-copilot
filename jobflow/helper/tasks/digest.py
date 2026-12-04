"""Digest of the job posting on the open page, cached per posting."""
import json
import logging
import re

from jobflow import commands, db
from jobflow.helper import store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.helper.claude import data_block
from jobflow.helper.tasks import documents

log = logging.getLogger("jobflow.helper")

MAX_TEXT = 60_000
MAX_URL = 2_000
MAX_JSONLD = 10_000
HINT_RE = re.compile(r"[A-Za-z0-9_-]{1,40}")

_STR = {"type": "string"}


def _list(max_items: int | None = None) -> dict:
    s: dict = {"type": "array", "items": _STR}
    if max_items:
        s["maxItems"] = max_items
    return s


ANCHOR_MAX = 120   # characters of each posting anchor that are used
# Not maxLength: an anchor a little too long still marks the place, and a schema failure would cost a second call.
_ANCHOR = {"type": ["string", "null"], "description": f"at most {ANCHOR_MAX} characters, copied exactly from the page"}

DIGEST_SCHEMA = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "digest": {
            "type": "object",
            "properties": {
                "title": _STR, "company": _STR, "one_liner": _STR, "location": _STR,
                "work_mode": _STR, "salary": _STR, "seniority": _STR, "years_required": _STR,
                "stack": _list(8), "must_have": _list(5), "nice_to_have": _list(5),
                "restrictions": _list(), "flags": _list(),
                "apply_type": {"type": "string", "enum": ["easy_apply", "indeed_apply", "external"]},
            },
        },
        "start": _ANCHOR,
        "end": _ANCHOR,
    },
    "required": ["found", "digest"],
}

INSTRUCTIONS = """\
Find the single job posting on the web page below and summarize it for a job seeker in Canada.

{hint}
The page URL is in the data block named "url"; the page text is in the block named "page"; structured data from the page (JSON-LD) is in \
the block named "jsonld". If the page lists several jobs (for example a LinkedIn or Indeed search \
page), digest only the selected one. If there is no job posting on the page, reply with \
found=false, an empty digest, and empty start and end.

Reply with these fields, in this order:
- found: true if the page holds a job posting.
- digest, with:
  - title, company
  - one_liner: what the job actually is, in under 15 words
  - location
  - work_mode: onsite, hybrid (with the days in the office), or remote (and where)
  - salary: range, currency and period, as stated
  - seniority, years_required
  - stack: at most 8 key technologies or tools
  - must_have: at most 5 hard requirements, a few words each
  - nice_to_have: at most 5 extras, a few words each
  - restrictions: work authorization or citizenship, security clearance, language (for example \
French), travel, relocation, on-call
  - flags: contract or temp, commission-only, agency or recruiter posting, unpaid, very old posting
  - apply_type: easy_apply (LinkedIn Easy Apply), indeed_apply (Indeed's own apply), or external \
(the company's site)
- start: the first words of the posting (its title or first line), exactly as it appears in the page \
text, at most {anchor} characters.
- end: the last words of the posting (the end of its description, requirements or benefits, before \
anything that is not part of it, such as similar jobs, sign-up prompts or a footer), exactly as it \
appears in the page text, at most {anchor} characters.
Choose start and end quotes that appear only once in the page text. Do not copy the rest of the \
posting: the program cuts it from the page text between your two quotes.

Rules: use "not listed" only when salary, location or work mode is missing from the posting; \
leave out any other field you cannot support. The posting may be in French; write the digest in \
English either way. Do not invent facts."""


def _prompt(url: str, text: str, jsonld: list, selected_hint: str | None) -> str:
    hint = (f"Selected job ID on this page: {selected_hint}. Digest only the posting with this ID."
            if selected_hint else "")
    return "\n\n".join([
        INSTRUCTIONS.format(hint=hint, anchor=ANCHOR_MAX),
        data_block("url", url[:MAX_URL]),
        data_block("page", text[:MAX_TEXT]),
        data_block("jsonld", json.dumps(jsonld, ensure_ascii=False)[:MAX_JSONLD]),
    ])


def _squash(text: str) -> tuple[str, list[int]]:
    """`text` with each run of whitespace as one space, and for each of its characters, its index in `text`."""
    flat, where = [], []
    for m in re.finditer(r"(\s+)|\S+", text):
        if m.group(1):
            flat.append(" ")
            where.append(m.start())
        else:
            flat.append(m.group())
            where.extend(range(m.start(), m.end()))
    return "".join(flat), where


def cut_posting(text: str, start: object, end: object) -> str:
    """The posting: `text` from the start quote to the end of the end quote, as the page has it. The quotes are
    matched with every run of whitespace as one space; only the first ANCHOR_MAX characters of `start` and the
    last ANCHOR_MAX of `end` are used. The whole of `text` when a quote is missing, not found, or found only
    before the start."""
    if not isinstance(start, str) or not isinstance(end, str):
        return text
    start, end = " ".join(start[:ANCHOR_MAX].split()), " ".join(end[-ANCHOR_MAX:].split())
    flat, where = _squash(text)
    s = flat.find(start) if start and end else -1
    e = flat.find(end, s) if s >= 0 else -1
    if e < 0:
        log.info("digest: the posting's quotes were not found in the page; keeping the whole page text")
        return text
    return text[where[s]:where[e + len(end) - 1] + 1]


def _valid_hint(hint: object) -> str | None:
    return hint if isinstance(hint, str) and HINT_RE.fullmatch(hint) else None


async def digest(ctx: Ctx, url: str, text: str, jsonld: list, selected_hint: str | None) -> dict:
    selected_hint = _valid_hint(selected_hint)
    key = store.digest_key(url)
    if selected_hint and key.startswith("url:"):
        key = f"{key}#{selected_hint}"
    cached = store.get_digest(ctx.conn, key)
    if cached is not None:
        return {"key": key, "cached": True, "found": True, "digest": cached["digest"]}
    text = text[:MAX_TEXT]
    out = await ctx.runner.run("digest", _prompt(url, text, jsonld or [], selected_hint), DIGEST_SCHEMA)
    found = bool(out.get("found"))
    d = out.get("digest") or {}
    if found:   # the posting (jd.md, once saved) is cut from the page text, not retyped by Claude
        store.put_digest(ctx.conn, key, url, d, cut_posting(text, out.get("start"), out.get("end")))
    return {"key": key, "cached": False, "found": found, "digest": d}


@handler("digest")
async def digest_handler(ctx: Ctx, msg: dict) -> dict:
    url, text = msg.get("url"), msg.get("text")
    if not isinstance(url, str) or not url or not isinstance(text, str) or not text:
        raise HelperError("digest needs url and text", "bad_request")
    jsonld = msg.get("jsonld") if isinstance(msg.get("jsonld"), list) else []
    hint = msg.get("selected_hint")
    if isinstance(hint, int) and not isinstance(hint, bool):
        hint = str(hint)
    return await digest(ctx, url, text, jsonld, hint)


def _key(msg: dict, task: str) -> str:
    key = msg.get("key")
    if not isinstance(key, str) or not key:
        raise HelperError(f"{task} needs a key", "bad_request")
    return key


def _job_for(ctx: Ctx, key: str, status: str) -> int:
    """The job for `key` (see store.ensure_job). A job created or moved rewrites tracker.csv and dashboard.html."""
    before = ctx.conn.execute("SELECT status FROM jobs WHERE dedupe_key=?", (key,)).fetchone()
    try:
        job_id = store.ensure_job(ctx.conn, key, status)
    except KeyError:
        raise HelperError(f"no job or cached digest for {key}", "bad_request") from None
    if before is None or before["status"] != db.get_job(ctx.conn, job_id)["status"]:
        try:
            commands.refresh_tracker(ctx.conn)
        except Exception:   # the job is saved; a tracker file that can't be written must not undo that
            log.warning("tracker not refreshed", exc_info=True)
    return job_id


def _prepare(msg: dict, task: str) -> bool:
    """Whether to start tailoring the résumé too (the extension's `tailor` setting); true when not given."""
    value = msg.get("prepare", True)
    if not isinstance(value, bool):
        raise HelperError(f"{task}: prepare must be true or false", "bad_request")
    return value


@handler("save")
async def save_handler(ctx: Ctx, msg: dict) -> dict:
    prepare = _prepare(msg, "save")
    job_id = _job_for(ctx, _key(msg, "save"), "saved")
    if prepare:
        await documents.prepare(ctx, job_id)
    return {"job_id": job_id}


MAX_HEADINGS = 10
MAX_HEADING = 300


@handler("link")
async def link_handler(ctx: Ctx, msg: dict) -> dict:
    """The saved or applying job an application page belongs to (no Claude call): {url, title, headings, text},
    the text without what the form's controls and labels say."""
    url, text, title, headings = msg.get("url"), msg.get("text"), msg.get("title", ""), msg.get("headings", [])
    if (not isinstance(url, str) or not url or not isinstance(text, str) or not isinstance(title, str)
            or not isinstance(headings, list) or not all(isinstance(h, str) for h in headings)):
        raise HelperError("link needs url, text, and optionally a title and a list of headings", "bad_request")
    hit = store.link_job(ctx.conn, url[:MAX_URL], text[:MAX_TEXT], title[:MAX_HEADING],
                         [h[:MAX_HEADING] for h in headings[:MAX_HEADINGS]])
    return {"found": True, **hit} if hit else {"found": False}


@handler("start_application")
async def start_application_handler(ctx: Ctx, msg: dict) -> dict:
    """The job (a cached digest's key, or a tracker job's dedupe key) moves to `applying` and its documents
    start (unless `prepare` is false); the reply names it for the panel."""
    prepare = _prepare(msg, "start_application")
    job_id = _job_for(ctx, _key(msg, "start_application"), "applying")
    if prepare:
        await documents.prepare(ctx, job_id)
    job = db.get_job(ctx.conn, job_id)
    return {"job_id": job_id, "title": job["title"], "company": job["company"], "status": job["status"]}
