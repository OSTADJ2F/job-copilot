"""quick_values: the values a form's common boxes take without asking Claude — identity fields matched by their label
from profile.yaml, and questions whose wording exactly matches a saved factual or EEO answer in scope. Every item goes
through the fill plan's checks (options, consent, secrets, a site's own value): only one that comes out a stated fill
is quick; anything else is left for Claude, as before."""
from pathlib import Path

from jobflow import config, db, pipeline
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.helper.tasks.fill_plan import STATED, check_items

IDENTITY_KINDS = {"text", "email", "tel"}
NOT_QUICK = {"file", "password", "textarea", "contenteditable"}
# normalized label -> the profile keys whose values (joined by a space) fill it
IDENTITY = {
    **dict.fromkeys(["first name", "given name", "legal first name"], ("identity.first_name",)),
    **dict.fromkeys(["last name", "surname", "family name", "legal last name"], ("identity.last_name",)),
    **dict.fromkeys(["full name", "name", "legal name", "your name", "full legal name"],
                    ("identity.first_name", "identity.last_name")),
    **dict.fromkeys(["email", "email address", "e mail", "e mail address", "your email"], ("identity.email",)),
    **dict.fromkeys(["phone", "phone number", "mobile", "mobile number", "mobile phone", "telephone", "cell phone"],
                    ("identity.phone",)),
    **dict.fromkeys(["city", "current city", "city of residence"], ("identity.city",)),
    **dict.fromkeys(["linkedin", "linkedin profile", "linkedin url", "linkedin profile url"], ("links.linkedin",)),
    **dict.fromkeys(["github", "github profile", "github url"], ("links.github",)),
    **dict.fromkeys(["website", "personal website", "website url", "portfolio", "portfolio url", "portfolio website"],
                    ("links.portfolio",)),
}
RANK = ("job", "company", "global")   # the narrower scope wins


def _identity(prof: config.Profile, field: dict) -> dict | None:
    keys = IDENTITY.get(config.normalize_question(field.get("label") or ""))
    if not keys or field.get("kind") not in IDENTITY_KINDS:
        return None
    parts = [prof.get(k) for k in keys]
    if not all(isinstance(p, str) and p.strip() for p in parts):
        return None
    return {"id": field["id"], "action": "fill", "value": " ".join(p.strip() for p in parts), "source": "profile",
            "category": "contact"}


def _answer(rows: list[config.Answer], scopes: dict[str, str], field: dict) -> dict | None:
    key = config.normalize_question(field.get("label") or "")
    mine = [r for r in rows if r.q == key and r.scope in scopes and r.kind in ("factual", "eeo") and r.source != "inferred"]
    if not key or not mine:
        return None
    best = min(mine, key=lambda r: RANK.index(scopes[r.scope]))
    return {"id": field["id"], "action": "fill", "value": best.answer, "source": "answers",
            "category": "eeo" if best.kind == "eeo" else "other"}


def quick_values(home: Path, conn, job_id: int, fields: list[dict]) -> list[dict]:
    job = db.get_job(conn, job_id)
    if any(f.get("kind") == "password" for f in fields):
        return []   # not an application form (fill_plan refuses it too)
    data = Path(home) / "data"
    prof = config.load_profile(data / "profile.yaml")
    rows = config.load_answers(data / "answers.yaml")
    scopes = {"global": "global", f"company:{pipeline.norm_company(job['company'] or '')}": "company", f"job:{job_id}": "job"}
    out = []
    for field in fields:
        label = field.get("label") or ""
        if field.get("kind") in NOT_QUICK or config.SECRET.search(label):
            continue
        item = _identity(prof, field) or _answer(rows, scopes, field)
        if item is None:
            continue
        checked = check_items([field], [item])[0]
        if checked["action"] == "fill" and checked.get("source") in STATED:
            out.append({**checked, "category": item["category"]})
    return out


@handler("quick_values")
async def quick_values_handler(ctx: Ctx, msg: dict) -> dict:
    job_id, fields = msg.get("job_id"), msg.get("fields")
    if (not isinstance(job_id, int) or isinstance(job_id, bool) or not isinstance(fields, list)
            or not all(isinstance(f, dict) and isinstance(f.get("id"), str) for f in fields)):
        raise HelperError("quick_values needs job_id and a list of fields with ids", "bad_request")
    try:
        return {"items": quick_values(ctx.home, ctx.conn, job_id, fields)}
    except db.NotFound as e:
        raise HelperError(str(e), "bad_request") from None
