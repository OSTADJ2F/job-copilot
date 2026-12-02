"""Digest cache and tracker bridge for the extension helper."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import commands, db
from ..pipeline import norm_url

BOARDS = ("linkedin", "indeed", "glassdoor")


def digest_key(url: str) -> str:
    p = urlparse(url)
    q = parse_qs(p.query)
    host = (p.hostname or "").lower()
    if "linkedin." in host:
        m = re.search(r"/jobs/view/(?:[^/?#]*-)?(\d+)", p.path)
        jid = m.group(1) if m else (q.get("currentJobId") or [None])[0]
        if jid:
            return f"linkedin:{jid}"
    elif "indeed." in host:
        jid = (q.get("jk") or q.get("vjk") or [None])[0]
        if jid:
            return f"indeed:{jid}"
    elif "glassdoor." in host:
        jid = (q.get("jl") or [None])[0]
        if jid:
            return f"glassdoor:{jid}"
    return "url:" + norm_url(url)


def get_digest(conn: sqlite3.Connection, key: str) -> dict | None:
    row = conn.execute("SELECT url, digest, posting FROM digests WHERE key=?", (key,)).fetchone()
    if row is None:
        return None
    return {"digest": json.loads(row["digest"]), "posting": row["posting"], "url": row["url"]}


def put_digest(conn: sqlite3.Connection, key: str, url: str, digest: dict, posting: str) -> None:
    conn.execute("INSERT OR REPLACE INTO digests(key, url, digest, posting, created) VALUES(?,?,?,?,?)",
                 (key, url, json.dumps(digest), posting, db.now()))


def ensure_job(conn: sqlite3.Connection, key: str, status: str) -> int:
    """Return the tracker job id for a cached digest, creating or repairing the job.

    `status` is "saved" or "applying". A new job is created in that status. For an existing job:
    "applying" moves a `saved` job to `applying` and a `skipped` job through `saved` to `applying`;
    every other existing status (applying or later, closed, new/scored/approved...) is returned
    unchanged, and "saved" never changes an existing job. Missing digest, board_job_id, jd.md and
    digest.json are filled in, so a half-created job heals on the next call.
    Raises KeyError when the job is missing and no digest is cached.
    """
    row = conn.execute("SELECT id, status FROM jobs WHERE dedupe_key=?", (key,)).fetchone()
    cached = get_digest(conn, key)
    if row is None:
        if cached is None:
            raise KeyError(key)
        d = cached["digest"]
        board, _, bid = key.partition(":")
        job_id, _ = db.upsert_job(conn, db.Job(
            dedupe_key=key, company=d.get("company") or "Unknown", title=d.get("title") or "Unknown",
            source="extension", location=d.get("location"), url=cached["url"], apply_url=cached["url"],
            status=status, digest=json.dumps(d), board_job_id=bid if board in BOARDS else None))
    else:
        job_id = row["id"]
        if status == "applying":
            if row["status"] == "skipped":
                db.set_status(conn, job_id, "saved")
            if db.get_job(conn, job_id)["status"] == "saved":
                db.set_status(conn, job_id, "applying")
    if cached is not None:
        _fill_missing(conn, job_id, key, cached)
    return job_id


def _fill_missing(conn: sqlite3.Connection, job_id: int, key: str, cached: dict) -> None:
    j = db.get_job(conn, job_id)
    board, _, bid = key.partition(":")
    fix = {}
    if not j["digest"]:
        fix["digest"] = json.dumps(cached["digest"])
    if not j["board_job_id"] and board in BOARDS:
        fix["board_job_id"] = bid
    if fix:
        db.update_job(conn, job_id, **fix)
    if not j["jd_path"]:
        commands.save_description(conn, job_id, cached["posting"] or "")
    dj = job_folder(conn, job_id) / "digest.json"
    if not dj.exists():
        dj.write_text(json.dumps(cached["digest"], indent=2), encoding="utf-8")


LINKABLE = ("saved", "applying")
PLACEHOLDER = "unknown"   # what ensure_job stores for a digest without a company or title


def fold(s: str | None) -> str:
    return " ".join((s or "").split()).casefold()


def _says(text: str, words: str) -> bool:
    """`words` appear in `text` (both folded) as whole words."""
    return bool(words) and re.search(rf"(?<!\w){re.escape(words)}(?!\w)", text) is not None


def _tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[\W_]+", fold(s)) if t]


# Job boards and applicant-tracking systems: their host and their site-name title suffix name the board, never the
# employer (on their hosts only the URL path counts).
ATS_HOST = re.compile(r"(^|\.)((linkedin|indeed|glassdoor)\.[a-z.]+|greenhouse\.io|lever\.co|ashbyhq\.com"
                      r"|myworkdayjobs\.com|workable\.com|smartrecruiters\.com|icims\.com)$", re.IGNORECASE)
SITE_SUFFIX = re.compile(r"\s*[|\-–—·:]\s*(linkedin|indeed(\.com)?|glassdoor|greenhouse|lever|ashby|workday|workable"
                         r"|smartrecruiters|icims)\s*$", re.IGNORECASE)


def _in_url(url: str, company: str) -> bool:
    """The company names the URL's host (unless the host is a board's or an ATS's) or path: its words as
    consecutive parts ("blue-origin"), or run together as one part ("blueorigin")."""
    p = urlparse(url)
    host = p.hostname or ""
    parts, words = _tokens(f"{'' if ATS_HOST.search(host) else host} {p.path}"), _tokens(company)
    if not words:
        return False
    return "".join(words) in parts or any(parts[i:i + len(words)] == words for i in range(len(parts)))


def link_job(conn: sqlite3.Connection, url: str, text: str, title: str = "",
             headings: list[str] | tuple[str, ...] = ()) -> dict | None:
    """The saved or applying job an application page belongs to, or None.

    A job whose posting or apply URL is this page's URL (normalized, so /apply and /application drop) wins.
    Otherwise its company must be named where a page names its employer, as whole words: the URL's host or path,
    the page title or a heading (never the form's own text, where "LinkedIn URL" or "Check this box" sit; never a
    board's or ATS's host, nor a site-name suffix of the title such as " | LinkedIn"), and
    its title must appear as whole words in the page title, a heading or the page text. Of several, the longest
    title wins, then the newest job.
    """
    rows = conn.execute(f"SELECT id, dedupe_key, company, title, url, apply_url FROM jobs "
                        f"WHERE status IN ({','.join('?' * len(LINKABLE))}) ORDER BY id DESC", LINKABLE).fetchall()
    page = norm_url(url)
    hit = next((r for r in rows if page and page in (norm_url(r["url"]), norm_url(r["apply_url"]))), None)
    if hit is None:
        title = SITE_SUFFIX.sub("", title)   # "Software Engineer | Stripe | LinkedIn": LinkedIn is the site
        named = fold("\n".join([title, *headings]))
        body = fold("\n".join([title, *headings, text]))
        found = [r for r in rows if PLACEHOLDER not in (fold(r["company"]), fold(r["title"]))
                 and (_in_url(url, r["company"]) or _says(named, fold(r["company"])))
                 and _says(body, fold(r["title"]))]
        hit = max(found, key=lambda r: len(fold(r["title"])), default=None)   # max keeps the first (newest) of a tie
    if hit is None:
        return None
    return {"job_id": hit["id"], "key": hit["dedupe_key"], "title": hit["title"], "company": hit["company"]}


def job_folder(conn: sqlite3.Connection, job_id: int) -> Path:
    j = db.get_job(conn, job_id)
    d = commands.job_dir(job_id, j["company"], j["title"])
    d.mkdir(parents=True, exist_ok=True)
    return d
