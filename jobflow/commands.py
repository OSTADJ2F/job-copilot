"""Tracker commands: add, list, show, set-status, note, stats, due, export."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import config, db, export, pipeline
from .cli import INIT_HOOKS, CommandError, args_for, command


def db_path() -> Path:
    return config.data_dir() / "jobs.db"


def open_db():
    if not config.data_dir().exists():
        raise CommandError("no data/ folder here; run `jobflow init` first")
    return db.connect(db_path())


INIT_HOOKS.append(lambda created: open_db().close())


def _slug(text: str, n: int = 24) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:n].strip("-")


def job_dir(job_id: int, company: str, title: str) -> Path:
    return config.home() / "applications" / f"{job_id:04d}-{_slug(company)}-{_slug(title)}"


def _prefs() -> config.Preferences:
    p = config.data_dir() / "preferences.yaml"
    return config.load_preferences(p) if p.exists() else config.Preferences()


def tracker_path() -> Path:
    return config.data_dir() / "tracker.csv"


def refresh_tracker(conn) -> int:
    return export.export_csv(conn, tracker_path())


def _read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise CommandError(f"could not read {path}: {e}")


def _row(r) -> dict:
    return {"id": r["id"], "company": r["company"], "title": r["title"], "location": r["location"],
            "status": r["status"], "score": r["score"], "why": r["why"]}


def save_description(conn, job_id: int, text: str) -> str:
    j = db.get_job(conn, job_id)
    d = job_dir(job_id, j["company"], j["title"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "jd.md").write_text(text, encoding="utf-8")
    rel = str((d / "jd.md").relative_to(config.home()))
    db.update_job(conn, job_id, jd_path=rel)
    return rel


# ---- add -------------------------------------------------------------------

def _add_args(p):
    p.add_argument("url", nargs="?")
    p.add_argument("--title")
    p.add_argument("--company")
    p.add_argument("--location")
    p.add_argument("--jd-file", help="text file with the posting description")
    p.add_argument("--from-json", help='JSON file {"url","title","company","location","description"}; '
                                       "use this for text taken from web pages (no shell quoting)")


def _add_fields(a) -> tuple[dict, str | None]:
    f = {"url": a.url, "title": a.title, "company": a.company, "location": a.location}
    desc = None
    if a.from_json:
        try:
            data = json.loads(_read_text(a.from_json))
        except json.JSONDecodeError as e:
            raise CommandError(f"{a.from_json} is not valid JSON: {e}")
        if not isinstance(data, dict):
            raise CommandError(f"{a.from_json} must hold one JSON object")
        f.update({k: str(data[k]).strip() for k in f if data.get(k)})
        desc = data.get("description") or None
    if a.jd_file:
        desc = _read_text(a.jd_file)
    if not f["url"]:
        raise CommandError("give the posting URL")
    return f, desc


@command("add", "Add one posting by URL")
@args_for(_add_args)
def cmd_add(a) -> dict:
    f, desc = _add_fields(a)          # read every input before touching the database
    conn = open_db()
    known = conn.execute("SELECT id FROM jobs WHERE url=? OR apply_url=?", (f["url"], f["url"])).fetchone()
    if known:
        job_id, was_new = known["id"], False
        db.update_job(conn, job_id, last_seen=db.now())
    else:
        if not (f["title"] and f["company"]):
            raise CommandError("could not read this URL's job board; pass --title and --company "
                               "(and --jd-file with the posting text if you have it)")
        job = db.Job(dedupe_key=pipeline.dedupe_key(f["company"], f["title"], f["location"]),
                     source="manual", company=f["company"], title=f["title"], location=f["location"],
                     url=f["url"], apply_url=f["url"])
        job_id, was_new = db.upsert_job(conn, job)
    if desc and (was_new or not db.get_job(conn, job_id)["jd_path"]):
        save_description(conn, job_id, desc)
    refresh_tracker(conn)
    return {"id": job_id, "new": was_new, "status": db.get_job(conn, job_id)["status"]}


# ---- list / show -----------------------------------------------------------

def _list_args(p):
    p.add_argument("--status")
    p.add_argument("--company", help="part of the company name")
    p.add_argument("--limit", type=int, default=50)


@command("list", "Compact rows for one status")
@args_for(_list_args)
def cmd_list(a) -> dict:
    if a.status and a.status not in db.ALLOWED:
        raise CommandError(f"unknown status '{a.status}'; one of: {', '.join(db.ALLOWED)}")
    return {"jobs": [_row(r) for r in db.list_jobs(open_db(), a.status, a.limit, company=a.company)]}


@command("check", "Validate profile, preferences and answers")
def cmd_check(a) -> dict:
    d = config.data_dir()
    prof = config.load_profile(d / "profile.yaml")
    prefs = config.load_preferences(d / "preferences.yaml")
    answers = config.load_answers(d / "answers.yaml")
    resume = prof.get("resumes.default")
    return {"ok": True, "answers": len(answers), "titles": len(prefs.titles_include),
            "resume_found": bool(resume) and (d / resume).exists()}


def _id_arg(p):
    p.add_argument("id", type=int)


@command("show", "Full posting text and history")
@args_for(_id_arg)
def cmd_show(a) -> dict:
    conn = open_db()
    try:
        j = db.get_job(conn, a.id)
    except db.NotFound as e:
        raise CommandError(str(e))
    desc = None
    if j["jd_path"] and (config.home() / j["jd_path"]).exists():
        desc = (config.home() / j["jd_path"]).read_text(encoding="utf-8")
    app = db.get_application(conn, a.id)
    return {"job": dict(j), "description": desc, "application": dict(app) if app else None,
            "events": [dict(e) for e in db.events_for(conn, a.id)],
            "notes": [dict(n) for n in db.notes_for(conn, a.id)]}


# ---- set-status / note -----------------------------------------------------

def _status_args(p):
    p.add_argument("items", nargs="+", metavar="ID... STATUS")
    p.add_argument("--reason")


@command("set-status", "Move jobs to a status")
@args_for(_status_args)
def cmd_set_status(a) -> dict:
    *ids, status = a.items
    if not ids:
        raise CommandError("give at least one job id, then the status")
    conn = open_db()
    follow = _prefs().follow_up_days
    updated, errors = [], []
    for raw in ids:
        try:
            job_id = int(raw)
            db.set_status(conn, job_id, status, reason=a.reason, follow_up_days=follow)
            updated.append(job_id)
        except (ValueError, db.NotFound, db.TransitionError) as e:
            errors.append({"id": int(raw) if raw.isdigit() else raw, "error": str(e)})
    refresh_tracker(conn)
    return {"updated": updated, "errors": errors, "_exit": 1 if errors else 0}


def _note_args(p):
    p.add_argument("id", type=int)
    p.add_argument("text")


@command("note", "Attach a note to a job")
@args_for(_note_args)
def cmd_note(a) -> dict:
    conn = open_db()
    try:
        note_id = db.add_note(conn, a.id, a.text)
    except db.NotFound as e:
        raise CommandError(str(e))
    return {"id": a.id, "note_id": note_id}


# ---- stats / due / export --------------------------------------------------

@command("stats", "Funnel counts")
def cmd_stats(a) -> dict:
    conn = open_db()
    by = {r[0]: r[1] for r in conn.execute("SELECT status, count(*) FROM jobs GROUP BY status ORDER BY status")}
    applied = conn.execute("SELECT count(*) FROM applications").fetchone()[0]
    replied = conn.execute("SELECT count(*) FROM applications WHERE outcome IN "
                           "('interview','offer','rejected')").fetchone()[0]
    return {"total": sum(by.values()), "by_status": by, "applied": applied,
            "response_rate": round(replied / applied, 2) if applied else None}


@command("due", "Applications due a follow-up")
def cmd_due(a) -> dict:
    conn = open_db()
    today = db.now()[:10]
    rows = conn.execute(
        "SELECT j.id, j.company, j.title, a.applied_at, a.follow_up_on FROM applications a "
        "JOIN jobs j ON j.id = a.job_id WHERE a.outcome IS NULL AND j.status = 'applied' "
        "AND a.follow_up_on <= ? ORDER BY a.follow_up_on", (today,)).fetchall()
    return {"due": [dict(r) for r in rows]}


@command("export", "Regenerate tracker.csv")
def cmd_export(a) -> dict:
    n = refresh_tracker(open_db())
    if n < 0:
        raise CommandError("tracker.csv is open in another program; close it and run export again")
    return {"path": str(tracker_path()), "rows": n}


# ---- fetch / companies -----------------------------------------------------

def _companies_path() -> Path:
    return config.data_dir() / "companies.yaml"


def _fetch_args(p):
    p.add_argument("--source", help="only sources whose name contains this text")


@command("fetch", "Pull all sources, dedupe, filter, prescore")
@args_for(_fetch_args)
def cmd_fetch(a) -> dict:
    from . import search
    from .sources import registry
    conn = open_db()
    prefs = _prefs()
    sources = registry.build_sources(config.load_companies(_companies_path()), prefs)
    if a.source:
        sources = [s for s in sources if a.source.lower() in s.name.lower()]
    if not sources:
        raise CommandError("no sources to fetch: add companies with `jobflow companies add <name or careers URL>` "
                           "or turn an aggregator on in preferences.yaml `sources`")
    with registry.make_client() as client:
        return search.run_fetch(conn, sources, prefs, client)


def _companies_args(p):
    p.add_argument("action", choices=["add", "list"])
    p.add_argument("target", nargs="?", help="company name or careers-page URL")
    p.add_argument("--name", help="display name when adding by URL")


@command("companies", "Manage the company watchlist")
@args_for(_companies_args)
def cmd_companies(a) -> dict:
    from .sources import registry
    open_db()
    path = _companies_path()
    watch = config.load_companies(path)
    if a.action == "list":
        return {"companies": watch}
    if not a.target:
        raise CommandError("give a company name or its careers-page URL")
    hit = registry.detect_ats(a.target)
    if hit:
        ats, slug = hit
        name = a.name or slug
    else:
        with registry.make_client() as client:
            found = registry.probe(a.target, client)
        if not found:
            raise CommandError(f"no public Greenhouse, Lever or Ashby board found for '{a.target}'; "
                               "pass its careers page URL instead")
        ats, slug, _ = found
        name = a.name or a.target
    if any((c["ats"], c["slug"]) == (ats, slug) for c in watch):
        return {"name": name, "ats": ats, "slug": slug, "added": False}
    watch.append({"name": name, "ats": ats, "slug": slug})
    config.save_companies(path, watch)
    return {"name": name, "ats": ats, "slug": slug, "added": True}
