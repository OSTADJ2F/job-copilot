"""Application commands: form, packet, answer, fill."""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

from . import config, db, pipeline
from .cli import CommandError, args_for, command
from .commands import _read_text, job_dir, open_db, refresh_tracker
from .forms import greenhouse, resolver, schema

PRE_FORM = {"shortlisted", "approved", "prepared", "scored", "new"}


def _job(conn, job_id: int):
    try:
        return db.get_job(conn, job_id)
    except db.NotFound as e:
        raise CommandError(str(e))


def _dir(job) -> Path:
    d = job_dir(job["id"], job["company"], job["title"])
    d.mkdir(parents=True, exist_ok=True)
    return d


def _rel(p: Path) -> str:
    return str(p.relative_to(config.home())).replace("\\", "/")


def get_fields(job) -> list[schema.Field]:
    """Greenhouse: its questions API plus what its hosted form adds. Anything else: scan the page."""
    from .sources import registry
    if job["ats"] == "greenhouse" and job["ats_job_id"]:
        slug = (job["source"] or "").partition(":")[2] or (registry.detect_ats(job["url"]) or ("", ""))[1]
        with registry.make_client() as client:
            api = greenhouse.fetch_fields(slug, job["ats_job_id"], client)
        try:                     # the hosted form adds fields the API leaves out
            from .fill import apply_url_for
            from .forms.scan import inspect_url
            page, absent = inspect_url(apply_url_for(job), [f.selector for f in api])
        except Exception:
            return api
        return greenhouse.merge_page_fields(api, page, absent) if page else api
    from .forms.scan import scan_url
    return scan_url(job["apply_url"] or job["url"])


def _resume_path(profile: config.Profile) -> Path:
    return (config.data_dir() / (profile.get("resumes.default") or "resumes/resume.pdf")).resolve()


def resume_for(profile: config.Profile, title: str) -> tuple[str, Path]:
    """The résumé for a job: the first `resumes.variants` pattern matching its title, else the default."""
    for pattern, rel in (profile.get("resumes.variants") or {}).items():
        if pipeline.title_matches(pattern, title or ""):
            return pattern, (config.data_dir() / rel).resolve()
    return "default", _resume_path(profile)


def _resolve(job, fields):
    d = config.data_dir()
    profile = config.load_profile(d / "profile.yaml")
    answers = config.load_answers(d / "answers.yaml")
    _, resume = resume_for(profile, job["title"])
    res = resolver.resolve(fields, profile, answers, job_location=job["location"] or "", company=job["company"],
                           resume_path=str(resume), job_id=job["id"])
    return res, resume


def _unresolved_rows(res, job) -> list[dict]:
    return [{"key": f.key, "label": f.label, "type": f.type, "options": f.options,
             "kind": resolver.classify(f), "required": f.required,
             "scope": resolver.scope_for(f, job["company"], job["id"])} for f in res.unresolved]


# ---- form ------------------------------------------------------------------

def _id_arg(p):
    p.add_argument("id", type=int)


@command("form", "Read a job's application form and resolve what the profile can answer")
@args_for(_id_arg)
def cmd_form(a) -> dict:
    conn = open_db()
    job = _job(conn, a.id)
    if job["status"] not in PRE_FORM:
        raise CommandError(f"job {a.id} is {job['status']}; forms are read for jobs not yet applied to")
    try:
        fields = get_fields(job)
    except Exception as e:   # network, 404, browser
        raise CommandError(f"could not read the form ({type(e).__name__}: {e}); use the assisted path (/job-apply)")
    if not fields:
        raise CommandError(f"no form fields found at {job['apply_url'] or job['url']}; use the assisted path "
                           "(/job-apply)")
    d = _dir(job)
    schema.save(d / "form.json", fields)
    res, resume = _resolve(job, fields)
    variant, _ = resume_for(config.load_profile(config.data_dir() / "profile.yaml"), job["title"])
    try:
        shown = resume.relative_to(config.data_dir().resolve()).as_posix()
    except ValueError:
        shown = str(resume)
    return {"job_id": a.id, "dir": _rel(d), "fields": len(fields), "resolved": len(res.resolved),
            "unresolved": _unresolved_rows(res, job), "resume_found": resume.exists(),
            "resume_path": shown, "resume_variant": variant}


# ---- packet ----------------------------------------------------------------

def _packet_args(p):
    p.add_argument("id", type=int)
    p.add_argument("--answers", help='JSON {field key: text} with drafted answers for free-text questions')


@command("packet", "Build the fill packet for a job")
@args_for(_packet_args)
def cmd_packet(a) -> dict:
    conn = open_db()
    job = _job(conn, a.id)
    d = _dir(job)
    if not (d / "form.json").exists():
        raise CommandError(f"no form read yet; run `jobflow form {a.id}` first")
    fields = schema.load(d / "form.json")
    drafts = json.loads(_read_text(a.answers)) if a.answers else {}
    if not isinstance(drafts, dict):
        raise CommandError("--answers must hold a JSON object {field key: text}")
    res, resume = _resolve(job, fields)
    by_key = {f.key: f for f in res.unresolved}
    not_freetext = [by_key[k].label for k in drafts if k in by_key and resolver.classify(by_key[k]) != "freetext"]
    if not_freetext:
        raise CommandError("these are facts about the user, not drafts: " + "; ".join(not_freetext) +
                           ". Ask the user, save with `jobflow answer add`, then run packet again")
    secret = [f.label for f in res.unresolved if resolver.classify(f) == "secret" and f.required]
    if secret:
        raise CommandError("this form asks for a password or other secret (" + "; ".join(secret) +
                           "); use the assisted path in /job-apply and let the user type it")
    missing = [f.label for f in res.unresolved
               if f.required and resolver.classify(f) in ("factual", "eeo", "file") and f.key not in drafts]
    missing += [f.label for f in res.unresolved
                if f.required and resolver.classify(f) == "freetext" and not str(drafts.get(f.key) or "").strip()]
    if missing:
        raise CommandError("required answers missing: " + "; ".join(missing))
    rows, blank, review = [], [], 0
    for f in fields:
        v = res.resolved.get(f.key)
        kind = v.kind if v else resolver.classify(f)
        value = v.value if v else (str(drafts[f.key]).strip() or None) if f.key in drafts else None
        source = v.source if v else ("draft" if value is not None else None)
        flag = bool(v.review) if v else value is not None
        if value is None:
            blank.append(f.label)
        review += flag
        rows.append(f.to_dict() | {"value": value, "kind": kind, "source": source, "review": flag})
    packet = {"job_id": a.id, "company": job["company"], "title": job["title"], "ats": job["ats"],
              "apply_url": job["apply_url"] or job["url"], "resume_path": str(resume), "fields": rows}
    (d / "packet.json").write_text(json.dumps(packet, ensure_ascii=False, indent=1), encoding="utf-8")
    if job["status"] != "prepared":
        db.set_status(conn, a.id, "prepared")
    variant, _ = resume_for(config.load_profile(config.data_dir() / "profile.yaml"), job["title"])
    conn.execute("INSERT INTO applications(job_id, packet_path, resume_variant) VALUES(?, ?, ?) "
                 "ON CONFLICT(job_id) DO UPDATE SET packet_path=excluded.packet_path, "
                 "resume_variant=excluded.resume_variant", (a.id, _rel(d / "packet.json"), variant))
    refresh_tracker(conn)
    return {"packet": _rel(d / "packet.json"), "filled": len(rows) - len(blank), "review": review, "blank": blank}


# ---- answers bank ----------------------------------------------------------

def _answer_args(p):
    p.add_argument("action", choices=["add", "list"])
    p.add_argument("--from-json", help='JSON list [{"q", "answer", "kind"?, "options"?, "scope"?}]')


@command("answer", "Save answers to the answers bank")
@args_for(_answer_args)
def cmd_answer(a) -> dict:
    path = config.data_dir() / "answers.yaml"
    bank = config.load_answers(path)
    if a.action == "list":
        return {"answers": [{k: v for k, v in x.__dict__.items() if k != "extra"} for x in bank]}
    if not a.from_json:
        raise CommandError("give --from-json with a list of answers")
    items = json.loads(_read_text(a.from_json))
    if not isinstance(items, list):
        raise CommandError("--from-json must hold a JSON list")
    saved = 0
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict) or not it.get("q") or it.get("answer") in (None, ""):
            raise CommandError(f"entry {i} needs q and answer")
        if resolver.SECRET.search(str(it["q"])):
            raise CommandError(f"entry {i} asks for a password or other secret; those are never saved. "
                               "Use the assisted path and let the user type it")
        kind = it.get("kind", "factual")
        if kind not in config.ANSWER_KINDS:
            raise CommandError(f"entry {i}: kind must be one of {', '.join(sorted(config.ANSWER_KINDS))}")
        ans = config.Answer(q=config.normalize_question(it["q"]), answer=it["answer"], kind=kind,
                            options_seen=list(it.get("options") or []), scope=it.get("scope", "global"),
                            source=it.get("source", "user"))
        bank = [b for b in bank if not (b.q == ans.q and b.scope == ans.scope)] + [ans]
        saved += 1
    config.save_answers(path, bank)
    return {"saved": saved, "total": len(bank)}


# ---- fill ------------------------------------------------------------------

@contextmanager
def browser_session():
    """The user's own visible Chrome window, with a profile kept in data/ so sign-ins persist."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(config.data_dir() / "browser-profile"), channel="chrome", headless=False,
            no_viewport=True, args=["--start-maximized"])
        try:
            yield ctx
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def _fill_args(p):
    p.add_argument("id", type=int, nargs="?")
    p.add_argument("--queue", action="store_true", help="every prepared job, best score first")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--timeout", type=int, default=900, help="seconds to wait for you to submit each form")


@command("fill", "Fill application forms in Chrome; you review and submit")
@args_for(_fill_args)
def cmd_fill(a) -> dict:
    import sys
    from . import fill
    conn = open_db()
    if a.queue:
        ids = [r["id"] for r in conn.execute("SELECT id FROM jobs WHERE status='prepared' "
                                             "ORDER BY score IS NULL, score DESC, id LIMIT ?", (a.limit,))]
    elif a.id:
        ids = [a.id]
    else:
        raise CommandError("give a job id or --queue")
    if not ids:
        return {"results": [], "note": "nothing prepared; run /job-prepare"}
    results = []
    with browser_session() as ctx:
        if ids:
            for n, job_id in enumerate(ids, 1):
                job = _job(conn, job_id)
                print(f"[{n}/{len(ids)}] #{job_id} {job['company']} - {job['title']}: review and click Submit "
                      f"in Chrome (close the tab to skip)", file=sys.stderr, flush=True)
                try:
                    res = fill.run_fill(conn, job_id, ctx.new_page, timeout_s=a.timeout)
                except Exception as e:
                    res = fill.FillResult("error", message=f"{type(e).__name__}: {e}"[:200])
                print(f"    -> {res.status}" + (f" ({res.message})" if res.message else "") +
                      (f"; left for you: {', '.join(res.unfilled)}" if res.unfilled else ""),
                      file=sys.stderr, flush=True)
                results.append({"id": job_id, "company": job["company"], "status": res.status,
                                "unfilled": res.unfilled, "message": res.message})
    refresh_tracker(conn)
    return {"results": results}
