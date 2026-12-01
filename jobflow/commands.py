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


_REQ_HEADING = re.compile(r"requirements|qualifications|what you.?ll need|what we.?re looking for|you have|"
                          r"about you|who you are|must have|minimum|experience you", re.I)


def excerpt(text: str, limit: int = 3000, head: int = 1000) -> str:
    """Cut a long posting to `limit` chars, keeping the requirements section when it starts late."""
    if len(text) <= limit:
        return text
    m = _REQ_HEADING.search(text, head)
    if not m or m.start() < limit - 500:
        return text[:limit]
    marker = "\n[...]\n"
    return text[:head] + marker + text[m.start():m.start() + limit - head - len(marker)]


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


# ---- fetch / companies -----------------------------------------------------

def require_setup() -> config.Preferences:
    """fetch and batch refuse to run on the template files."""
    try:
        config.load_profile(config.data_dir() / "profile.yaml")
    except config.ConfigError as e:
        raise CommandError(f"setup not finished ({e}); run /job-setup first")
    prefs = _prefs()
    if not prefs.titles_include:
        raise CommandError("no target titles in preferences.yaml (titles_include); run /job-setup first")
    return prefs


def _companies_path() -> Path:
    return config.data_dir() / "companies.yaml"


def _fetch_args(p):
    p.add_argument("--source", help="only sources whose name contains this text")
    p.add_argument("--import", dest="import_file",
                   help="JSON list of postings (url, title, company, location, remote, salary_min, "
                        "salary_max, posted_at, description, source) to run through the same pipeline")


@command("fetch", "Pull all sources, dedupe, filter, prescore")
@args_for(_fetch_args)
def cmd_fetch(a) -> dict:
    from . import search
    from .sources import registry
    conn = open_db()
    prefs = require_setup()
    if a.import_file:
        from .sources.importfile import ImportSource
        path = _resolve(a.import_file)
        if not path.exists():
            raise CommandError(f"{a.import_file} not found")
        return search.run_fetch(conn, [ImportSource(path)], prefs, client=None)
    sources = registry.build_sources(config.load_companies(_companies_path()), prefs)
    if a.source:
        sources = [s for s in sources if a.source.lower() in s.name.lower()]
    if not sources:
        raise CommandError("no sources to fetch: add companies with `jobflow companies add <name or careers URL>` "
                           "or turn an aggregator on in preferences.yaml `sources`")
    with registry.make_client() as client:
        return search.run_fetch(conn, sources, prefs, client)


def _triage_args(p):
    p.add_argument("file", help="JSON list of connector search results (url, title, company, location)")


@command("triage", "Which connector results are new and pass the filters (worth a details call)")
@args_for(_triage_args)
def cmd_triage(a) -> dict:
    """Connector searches return titles only; full descriptions cost one call each. Fetch details only
    for results that are not already tracked and pass the title/location filters."""
    from . import search
    from .sources.importfile import ImportSource
    conn = open_db()
    prefs = require_setup()
    path = _resolve(a.file)
    if not path.exists():
        raise CommandError(f"{a.file} not found")
    src = ImportSource(path)
    index = search.JobIndex(conn)
    worth, known, filtered = [], 0, 0
    for raw in src.fetch():
        row, _ = index.find(raw, pipeline.dedupe_key(raw.company, raw.title, raw.location))
        if row:
            known += 1
        elif pipeline.hard_filter(raw, prefs):
            filtered += 1
        else:
            worth.append(raw.url)
    return {"fetch_details": worth, "known": known, "filtered": filtered, "errors": src.item_errors}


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


# ---- scoring ---------------------------------------------------------------

VERDICTS = {"apply", "maybe", "skip"}
DESC_LIMIT = 3000


def _scoring_dir() -> Path:
    d = config.data_dir() / "scoring"
    d.mkdir(parents=True, exist_ok=True)
    return d


DECISIONS = "('approved','skipped','applied')"     # applying straight from the shortlist is an approval


def _decisions(conn):
    """Each job's latest approve/skip decision: rows of job fields + decision + reason + event id."""
    return conn.execute(
        "SELECT j.id, j.company, j.title, j.score, j.verdict, "
        "CASE e.to_status WHEN 'skipped' THEN 'skipped' ELSE 'approved' END AS decision, "
        "e.note AS reason, e.id AS event_id FROM events e JOIN jobs j ON j.id = e.job_id "
        f"WHERE e.id IN (SELECT max(id) FROM events WHERE to_status IN {DECISIONS} GROUP BY job_id) "
        "ORDER BY e.id DESC").fetchall()


def _feedback(conn, n: int) -> list[dict]:
    """One row per job: its latest decision, with the score and verdict the scorer gave it."""
    return [{k: r[k] for k in ("id", "company", "title", "score", "verdict", "decision", "reason")}
            for r in _decisions(conn)[:n]]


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


def _feedback_args(p):
    p.add_argument("--last", type=int, default=20)


@command("feedback", "Recent approve/skip decisions, for the scorer")
@args_for(_feedback_args)
def cmd_feedback(a) -> dict:
    return {"feedback": _feedback(open_db(), a.last)}


def _batch_args(p):
    p.add_argument("--size", type=int, default=15, help="jobs per batch file")
    p.add_argument("--max", type=int, default=60, help="jobs in total")
    p.add_argument("--rescore", action="store_true",
                   help="also re-score undecided jobs (scored, shortlisted) after a profile or preference change")


@command("batch", "Write scoring batches for new jobs")
@args_for(_batch_args)
def cmd_batch(a) -> dict:
    conn = open_db()
    prefs = require_setup()
    # jobs added by hand (no prescore) first: the user picked those
    statuses = "('new','scored','shortlisted')" if a.rescore else "('new')"
    rows = conn.execute(f"SELECT * FROM jobs WHERE status IN {statuses} "
                        "ORDER BY prescore IS NOT NULL, prescore DESC, id LIMIT ?", (a.max,)).fetchall()
    d = _scoring_dir()
    for old in d.glob("batch-*"):
        old.unlink()
    if not rows:
        return {"jobs": 0, "batches": []}
    rubric = {k: getattr(prefs, k) for k in ("titles_include", "titles_exclude", "must_have", "nice_to_have",
                                             "dealbreakers", "locations", "remote", "min_salary")}
    feedback = _feedback(conn, 20)
    paths = []
    for n, start in enumerate(range(0, len(rows), a.size), 1):
        jobs = []
        for r in rows[start:start + a.size]:
            desc = ""
            if r["jd_path"] and (config.home() / r["jd_path"]).exists():
                desc = excerpt((config.home() / r["jd_path"]).read_text(encoding="utf-8"), DESC_LIMIT)
            jobs.append({k: r[k] for k in ("id", "company", "title", "location", "remote", "salary_min",
                                           "salary_max", "posted_at", "prescore")} | {"description": desc})
        path = (d / f"batch-{n}.json").resolve()
        scores = (d / f"batch-{n}.scores.jsonl").resolve()
        path.write_text(json.dumps({"scores_file": str(scores), "rubric": rubric, "feedback": feedback,
                                    "jobs": jobs}, ensure_ascii=False, indent=1), encoding="utf-8")
        paths.append(str(path))
    return {"jobs": len(rows), "batches": paths}


def _check_score(item) -> dict:
    if not isinstance(item, dict):
        raise ValueError("each line must be a JSON object")
    if not isinstance(item.get("id"), int):
        raise ValueError("'id' must be a job id number")
    s = item.get("score")
    if not isinstance(s, int) or isinstance(s, bool) or not 0 <= s <= 100:
        raise ValueError("'score' must be a whole number 0-100")
    flags = item.get("flags") or []
    if not isinstance(flags, list):
        raise ValueError("'flags' must be a list")
    # the verdict follows from the score, so a posting cannot talk its way onto the shortlist
    verdict = "apply" if s >= 70 else "maybe" if s >= 50 else "skip"
    return {"id": item["id"], "score": s, "verdict": verdict,
            "why": str(item.get("why") or "")[:120], "flags": [str(f) for f in flags]}


def _score_args(p):
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", help="JSONL file of scores")
    src.add_argument("--stdin", action="store_true", help="read JSONL from stdin")
    p.add_argument("--batch", help="batch file the scores belong to; ids outside it are rejected")


@command("score", "Store scorer output (JSONL)")
@args_for(_score_args)
def cmd_score(a) -> dict:
    import sys
    text = sys.stdin.read() if a.stdin else _read_text(a.file)
    allowed = None
    if a.batch:
        allowed = {j["id"] for j in json.loads(_read_text(a.batch))["jobs"]}
    conn = open_db()
    stored, errors = 0, []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = _check_score(json.loads(line))
            if allowed is not None and item["id"] not in allowed:
                raise ValueError(f"job {item['id']} is not in this batch")
            job = db.get_job(conn, item["id"])
            db.update_job(conn, item["id"], score=item["score"], verdict=item["verdict"], why=item["why"],
                          flags=json.dumps(item["flags"]))
            if job["status"] == "new":
                db.set_status(conn, item["id"], "scored")
            stored += 1
        except (ValueError, db.NotFound, db.TransitionError) as e:
            errors.append({"line": n, "error": str(e)})
    refresh_tracker(conn)
    return {"stored": stored, "errors": errors, "_exit": 1 if errors else 0}


@command("shortlist", "Keep the best scored jobs on the shortlist")
def cmd_shortlist(a) -> dict:
    """Top N over scored + shortlisted; a better new job displaces the weakest one."""
    conn = open_db()
    size = _prefs().shortlist_size
    top = [r["id"] for r in conn.execute(
        "SELECT id FROM jobs WHERE status IN ('scored','shortlisted') AND verdict IN ('apply','maybe') "
        "ORDER BY score DESC, id LIMIT ?", (size,))]
    current = [r["id"] for r in conn.execute("SELECT id FROM jobs WHERE status='shortlisted' ORDER BY id")]
    dropped = [i for i in current if i not in top]
    added = [i for i in top if i not in current]
    for job_id in dropped:
        db.set_status(conn, job_id, "scored")
    for job_id in added:
        db.set_status(conn, job_id, "shortlisted")
    refresh_tracker(conn)
    return {"shortlisted": added, "dropped": dropped, "total_shortlisted": len(top)}
