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
    row = conn.execute("SELECT id, status FROM jobs WHERE dedupe_key=?", (key,)).fetchone()
    if row:
        if status == "applying" and row["status"] == "saved":
            db.set_status(conn, row["id"], "applying")
        return row["id"]
    cached = get_digest(conn, key)
    if cached is None:
        raise KeyError(key)
    d = cached["digest"]
    inner = d.get("digest") if isinstance(d.get("digest"), dict) else {}
    board, _, bid = key.partition(":")
    job = db.Job(dedupe_key=key, company=inner.get("company") or "Unknown",
                 title=inner.get("title") or "Unknown", source="extension",
                 location=inner.get("location"), url=cached["url"], apply_url=cached["url"],
                 status=status)
    job_id, _ = db.upsert_job(conn, job)
    db.update_job(conn, job_id, digest=json.dumps(d), board_job_id=bid if board in BOARDS else None)
    commands.save_description(conn, job_id, cached["posting"] or "")
    (job_folder(conn, job_id) / "digest.json").write_text(json.dumps(d, indent=2), encoding="utf-8")
    return job_id


def job_folder(conn: sqlite3.Connection, job_id: int) -> Path:
    j = db.get_job(conn, job_id)
    d = commands.job_dir(job_id, j["company"], j["title"])
    d.mkdir(parents=True, exist_ok=True)
    return d
