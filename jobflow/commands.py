"""Tracker commands: add, list, show, set-status, note, stats, due, export."""
from __future__ import annotations

import json
import re
import sys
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


def dashboard_path() -> Path:
    return config.data_dir() / "dashboard.html"


def refresh_tracker(conn) -> int:
    """Rewrite tracker.csv and dashboard.html. Returns the CSV row count, -1 if the CSV is locked."""
    from . import dashboard
    n = export.export_csv(conn, tracker_path())
    try:
        dashboard.write(conn, dashboard_path(), db.now()[:10])
    except Exception as e:     # the change is already saved; a page that can't be written must not fail it
        print(f"warning: dashboard.html not updated ({type(e).__name__}: {e})", file=sys.stderr)
    return n


def _resolve(path: str) -> Path:
    """Paths printed by jobflow are relative to the workspace root; accept them from any folder."""
    p = Path(path)
    if not p.is_absolute() and not p.exists() and (config.home() / p).exists():
        return config.home() / p
    return p


def _read_text(path: str) -> str:
    try:
        return _resolve(path).read_text(encoding="utf-8-sig")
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


def _from_json_items(path: str) -> list[dict] | dict:
    try:
        data = json.loads(_read_text(path))
    except json.JSONDecodeError as e:
        raise CommandError(f"{path} is not valid JSON: {e}")
    if not isinstance(data, (dict, list)):
        raise CommandError(f"{path} must hold a JSON object or a list of objects")
    return data


def _fields_from(base: dict, data: dict) -> tuple[dict, str | None]:
    f = dict(base)
    f.update({k: str(data[k]).strip() for k in f if data.get(k)})
    return f, (data.get("description") or None)


def _add_one(conn, f: dict, desc: str | None, source: str = "manual") -> dict:
    if not f["url"]:
        raise CommandError("give the posting URL")
    nu = pipeline.norm_url(f["url"])
    known = conn.execute("SELECT id FROM jobs WHERE nurl(url)=? OR nurl(apply_url)=?", (nu, nu)).fetchone()
    if known:
        job_id, was_new = known["id"], False
        db.update_job(conn, job_id, last_seen=db.now())
    else:
        if not (f["title"] and f["company"]):
            raise CommandError("could not read this URL's job board; pass --title and --company "
                               "(and --jd-file with the posting text if you have it)")
        job = db.Job(dedupe_key=pipeline.dedupe_key(f["company"], f["title"], f["location"]),
                     source=source, company=f["company"], title=f["title"], location=f["location"],
                     url=f["url"], apply_url=f["url"])
        job_id, was_new = db.upsert_job(conn, job)
    if desc and (was_new or not db.get_job(conn, job_id)["jd_path"]):
        save_description(conn, job_id, desc)
    return {"id": job_id, "new": was_new, "status": db.get_job(conn, job_id)["status"]}


@command("add", "Add one posting by URL (or a list from --from-json)")
@args_for(_add_args)
def cmd_add(a) -> dict:
    base = {"url": a.url, "title": a.title, "company": a.company, "location": a.location}
    data = _from_json_items(a.from_json) if a.from_json else {}
    jd = _read_text(a.jd_file) if a.jd_file else None     # read every input before touching the database
    if isinstance(data, list):
        conn = open_db()
        added, errors = [], []
        for i, item in enumerate(data, 1):
            try:
                if not isinstance(item, dict):
                    raise CommandError("entry is not a JSON object")
                added.append(_add_one(conn, *_fields_from(base, item), source=str(item.get("source") or "manual")))
            except CommandError as e:
                errors.append({"index": i, "error": str(e)})
        refresh_tracker(conn)
        return {"added": added, "errors": errors, "_exit": 1 if errors else 0}
    f, desc = _fields_from(base, data)
    if not f["url"]:
        raise CommandError("give the posting URL")
    conn = open_db()
    result = _add_one(conn, f, jd or desc)
    refresh_tracker(conn)
    return result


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
    missing = [p for p, rel in (prof.get("resumes.variants") or {}).items() if not (d / rel).exists()]
    return {"ok": True, "answers": len(answers), "titles": len(prefs.titles_include),
            "resume_found": bool(resume) and (d / resume).exists(), "variants_missing": missing}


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
    applied = conn.execute("SELECT count(*) FROM applications WHERE applied_at IS NOT NULL").fetchone()[0]
    replied = conn.execute("SELECT count(*) FROM applications WHERE outcome IN "
                           "('interview','offer','rejected')").fetchone()[0]
    return {"total": sum(by.values()), "by_status": by, "applied": applied,
            "response_rate": round(replied / applied, 2) if applied else None,
            "by_verdict": calibration(conn), "skip_reasons": skip_reasons(conn)}


def _due_args(p):
    p.add_argument("--all", action="store_true", help="every open application, due or not")


@command("due", "Applications due a follow-up")
@args_for(_due_args)
def cmd_due(a) -> dict:
    conn = open_db()
    if a.all:
        return {"due": [dict(r) for r in conn.execute(
            "SELECT j.id, j.company, j.title, j.status, j.url, a.applied_at, a.follow_up_on FROM applications a "
            "JOIN jobs j ON j.id = a.job_id WHERE a.applied_at IS NOT NULL "
            "AND j.status IN ('applied','interview','ghosted') ORDER BY a.applied_at")]}
    today = db.now()[:10]
    rows = conn.execute(
        "SELECT j.id, j.company, j.title, a.applied_at, a.follow_up_on FROM applications a "
        "JOIN jobs j ON j.id = a.job_id WHERE a.outcome IS NULL AND j.status = 'applied' "
        "AND a.follow_up_on <= ? ORDER BY a.follow_up_on", (today,)).fetchall()
    return {"due": [dict(r) for r in rows]}


@command("dashboard", "Regenerate dashboard.html and print its path")
def cmd_dashboard(a) -> dict:
    from . import dashboard
    dashboard.write(open_db(), dashboard_path(), db.now()[:10])
    return {"path": str(dashboard_path())}


@command("export", "Regenerate tracker.csv and dashboard.html")
def cmd_export(a) -> dict:
    n = refresh_tracker(open_db())
    if n < 0:
        raise CommandError("tracker.csv is open in another program; close it and run export again")
    return {"path": str(tracker_path()), "rows": n}


# ---- answers bank ----------------------------------------------------------

SECRET = re.compile(r"passw(or)?d|passcode|\bpin\b|security (code|question|answer)|social security|\bssn\b|"
                    r"national insurance|passport (no|number)|bank account|routing number|card number|\bcvv\b", re.I)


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
        if SECRET.search(str(it["q"])):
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


# ---- scorer-vs-decisions numbers (the dashboard's calibration table) -------

DECISIONS = "('approved','skipped','applied')"     # applying straight from the shortlist is an approval


def _decisions(conn):
    """Each job's latest approve/skip decision: rows of job fields + decision + reason + event id."""
    return conn.execute(
        "SELECT j.id, j.company, j.title, j.score, j.verdict, "
        "CASE e.to_status WHEN 'skipped' THEN 'skipped' ELSE 'approved' END AS decision, "
        "e.note AS reason, e.id AS event_id FROM events e JOIN jobs j ON j.id = e.job_id "
        f"WHERE e.id IN (SELECT max(id) FROM events WHERE to_status IN {DECISIONS} GROUP BY job_id) "
        "ORDER BY e.id DESC").fetchall()


def calibration(conn) -> dict:
    """How often you approved jobs the scorer called apply / maybe / skip, and what came of them."""
    decided = {r["id"]: r["decision"] for r in _decisions(conn)}
    out = {}
    for v in ("apply", "maybe", "skip"):
        # an interview counts even if it later ended in a rejection: outcome only keeps the latest
        rows = conn.execute("SELECT j.id, a.applied_at, EXISTS(SELECT 1 FROM events e WHERE e.job_id = j.id "
                            "AND e.to_status IN ('interview','offer')) AS interviewed FROM jobs j "
                            "LEFT JOIN applications a ON a.job_id = j.id WHERE j.verdict=?", (v,)).fetchall()
        approved = sum(decided.get(r["id"]) == "approved" for r in rows)
        skipped = sum(decided.get(r["id"]) == "skipped" for r in rows)
        out[v] = {"decided": approved + skipped, "approved": approved, "skipped": skipped,
                  "approval_rate": round(approved / (approved + skipped), 2) if approved + skipped else None,
                  "applied": sum(bool(r["applied_at"]) for r in rows),
                  "interviews": sum(r["interviewed"] for r in rows)}
    return out


def skip_reasons(conn, n: int = 5) -> list[dict]:
    counts: dict[str, int] = {}
    for r in _decisions(conn):
        if r["decision"] == "skipped" and r["reason"]:
            key = " ".join(r["reason"].split()).casefold()
            counts[key] = counts.get(key, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n]
    return [{"reason": k, "count": c} for k, c in top]
