"""fetch: pull every source in parallel, dedupe, filter, prescore, store."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date

from . import config, db, pipeline
from .sources import registry


def _fetch_one(src, client):
    try:
        return src.name, src.fetch(client), None
    except Exception as e:  # one broken board must never stop the run
        return src.name, [], f"{type(e).__name__}: {e}"[:300]


def run_fetch(conn, sources: list, prefs: config.Preferences, client, today: date | None = None) -> dict:
    from .commands import refresh_tracker, save_description   # avoid import cycle

    today = today or date.today()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda s: _fetch_one(s, client), sources))

    companies_path = config.data_dir() / "companies.yaml"
    watch = config.load_companies(companies_path) if companies_path.exists() else []
    watched = {(c["ats"], c["slug"]) for c in watch}
    added_companies: list[str] = []
    fetched = new = filtered = 0
    errors = []

    for name, jobs, err in results:
        if err:
            errors.append({"source": name, "error": err})
        for raw in jobs:
            fetched += 1
            known = conn.execute("SELECT id, status FROM jobs WHERE url=? OR apply_url=?",
                                 (raw.url, raw.apply_url or raw.url)).fetchone()
            key = pipeline.dedupe_key(raw.company, raw.title, raw.location)
            if not known:
                known = conn.execute("SELECT id, status FROM jobs WHERE dedupe_key=?", (key,)).fetchone()
            if known:
                db.update_job(conn, known["id"], last_seen=db.now())
                if known["status"] == "closed":
                    db.set_status(conn, known["id"], "new", reason="seen again")
                continue
            reason = pipeline.hard_filter(raw, prefs, today)
            score = None if reason else pipeline.prescore(raw, prefs, today)
            if score is not None and score < prefs.prescore_threshold:
                reason = f"low match (prescore {score})"
            job = db.Job(dedupe_key=key, company=raw.company, title=raw.title, source=raw.source,
                         ats=raw.ats, ats_job_id=raw.ats_job_id, location=raw.location, remote=raw.remote,
                         salary_min=raw.salary_min, salary_max=raw.salary_max, url=raw.url,
                         apply_url=raw.apply_url or raw.url, posted_at=raw.posted_at,
                         prescore=score,
                         status="filtered" if reason else "new", status_reason=reason)
            job_id, _ = db.upsert_job(conn, job)
            if reason:
                filtered += 1
            else:
                new += 1
                if not raw.ats:   # relevant aggregator job on a public ATS board: watch that company
                    hit = registry.detect_ats(raw.apply_url) or registry.detect_ats(raw.url)
                    if hit and hit not in watched:
                        watched.add(hit)
                        watch.append({"name": raw.company, "ats": hit[0], "slug": hit[1]})
                        added_companies.append(raw.company)
                if raw.description:
                    save_description(conn, job_id, raw.description)

    if added_companies:
        config.save_companies(companies_path, watch)
    refresh_tracker(conn)
    all_failed = bool(sources) and len(errors) == len(sources)
    for src in sources:   # per-item problems (bad rows in an import file) are reported, not fatal
        errors.extend(getattr(src, "item_errors", []))
    return {"fetched": fetched, "new": new, "filtered": filtered, "errors": errors,
            "companies_added": added_companies, "_exit": 1 if all_failed else 0}
