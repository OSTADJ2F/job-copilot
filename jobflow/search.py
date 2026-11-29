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


class JobIndex:
    """In-memory lookup of known jobs, so each posting is matched without a table scan.

    A posting is the same job as a known row when, in order:
      1. either of its URLs equals either URL of the row (normalized), or
      2. it points at the same ATS posting id, or
      3. its dedupe key (company + title + location) is identical, or
      4. company and title match, the locations overlap, and the two are not different
         postings on the same ATS board."""

    COLS = "id, status, ats, ats_job_id, company, title, location, remote, url, apply_url, dedupe_key"

    def __init__(self, conn):
        self.by_url, self.by_ats, self.by_key, self.by_name = {}, {}, {}, {}
        for r in conn.execute(f"SELECT {self.COLS} FROM jobs"):
            self.add(dict(r))

    def add(self, row: dict) -> None:
        for u in (row["url"], row["apply_url"]):
            if u:
                self.by_url[pipeline.norm_url(u)] = row
        for ref in self._ats_refs(row["ats"], row["ats_job_id"], row["url"], row["apply_url"]):
            self.by_ats[ref] = row
        self.by_key[row["dedupe_key"]] = row
        name = (pipeline.norm_company(row["company"]), pipeline.norm_title(row["title"]))
        if row not in self.by_name.setdefault(name, []):
            self.by_name[name].append(row)

    @staticmethod
    def _ats_refs(ats, ats_job_id, *urls) -> set:
        refs = {(ats, str(ats_job_id).lower())} if ats and ats_job_id else set()
        for u in urls:
            hit = registry.detect_ats_job(u)
            if hit:
                refs.add((hit[0], hit[2]))
        return refs

    def find(self, raw, key: str) -> tuple[dict | None, str]:
        for u in (raw.url, raw.apply_url):
            if u and pipeline.norm_url(u) in self.by_url:
                return self.by_url[pipeline.norm_url(u)], "url"
        for ref in self._ats_refs(raw.ats, raw.ats_job_id, raw.url, raw.apply_url):
            if ref in self.by_ats:
                return self.by_ats[ref], "ats"
        if key in self.by_key:
            return self.by_key[key], "key"
        name = (pipeline.norm_company(raw.company), pipeline.norm_title(raw.title))
        for row in self.by_name.get(name, []):
            different_postings = bool(raw.ats and raw.ats == row["ats"] and raw.ats_job_id and row["ats_job_id"]
                                      and str(raw.ats_job_id) != str(row["ats_job_id"]))
            if not different_postings and pipeline.locations_overlap(raw.location, raw.remote,
                                                                     row["location"], row["remote"]):
                return row, "similar"
        return None, ""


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
    index = JobIndex(conn)

    def evaluate(raw):
        reason = pipeline.hard_filter(raw, prefs, today)
        score = None if reason else pipeline.prescore(raw, prefs, today)
        if score is not None and score < prefs.prescore_threshold:
            reason = f"low match (prescore {score})"
        return reason, score

    for name, jobs, err in results:
        if err:
            errors.append({"source": name, "error": err})
        for raw in jobs:
            fetched += 1
            key = pipeline.dedupe_key(raw.company, raw.title, raw.location)
            row, how = index.find(raw, key)
            if row:
                updates = {"last_seen": db.now()}
                if how == "key" and raw.ats and raw.ats == row["ats"] and raw.ats_job_id \
                        and str(raw.ats_job_id) != str(row["ats_job_id"]):
                    # same board reposted the job under a new id: follow the live posting
                    updates |= {"url": raw.url, "apply_url": raw.apply_url or raw.url,
                                "ats_job_id": raw.ats_job_id, "posted_at": raw.posted_at}
                    row.update(url=updates["url"], apply_url=updates["apply_url"], ats_job_id=raw.ats_job_id)
                    index.add(row)
                db.update_job(conn, row["id"], **updates)
                if row["status"] == "closed":
                    db.set_status(conn, row["id"], "new", reason="seen again")
                    row["status"] = "new"
                elif row["status"] == "filtered":
                    reason, score = evaluate(raw)          # preferences may have changed
                    if not reason:
                        db.update_job(conn, row["id"], prescore=score)
                        db.set_status(conn, row["id"], "new", reason="matches current preferences")
                        row["status"] = "new"
                        new += 1
                        if raw.description:
                            save_description(conn, row["id"], raw.description)
                continue
            reason, score = evaluate(raw)
            job = db.Job(dedupe_key=key, company=raw.company, title=raw.title, source=raw.source,
                         ats=raw.ats, ats_job_id=raw.ats_job_id, location=raw.location, remote=raw.remote,
                         salary_min=raw.salary_min, salary_max=raw.salary_max, url=raw.url,
                         apply_url=raw.apply_url or raw.url, posted_at=raw.posted_at, prescore=score,
                         status="filtered" if reason else "new", status_reason=reason)
            job_id, _ = db.upsert_job(conn, job)
            index.add({"id": job_id, "status": job.status, "ats": job.ats, "ats_job_id": job.ats_job_id,
                       "company": job.company, "title": job.title, "location": job.location,
                       "remote": job.remote, "url": job.url, "apply_url": job.apply_url, "dedupe_key": key})
            if reason:
                filtered += 1
                continue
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
    for src in sources:   # per-item problems (a malformed posting) are reported, not fatal
        errors.extend(getattr(src, "item_errors", []))
    return {"fetched": fetched, "new": new, "filtered": filtered, "errors": errors,
            "companies_added": added_companies, "_exit": 1 if all_failed else 0}
