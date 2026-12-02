"""SQLite tracker: jobs, applications, status history, notes."""
from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, dedupe_key TEXT UNIQUE NOT NULL, source TEXT, ats TEXT, ats_job_id TEXT,
  company TEXT NOT NULL, title TEXT NOT NULL, location TEXT, remote TEXT,
  salary_min INTEGER, salary_max INTEGER, url TEXT, apply_url TEXT, posted_at TEXT,
  first_seen TEXT, last_seen TEXT, jd_path TEXT, prescore INTEGER, score INTEGER,
  verdict TEXT, why TEXT, flags TEXT, status TEXT NOT NULL DEFAULT 'new', status_reason TEXT);
CREATE TABLE IF NOT EXISTS applications(
  job_id INTEGER PRIMARY KEY REFERENCES jobs(id), applied_at TEXT, resume_variant TEXT,
  packet_path TEXT, confirmation_path TEXT, follow_up_on TEXT, outcome TEXT);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id), at TEXT,
  from_status TEXT, to_status TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id), at TEXT, text TEXT);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
"""

PRE_APPLY = {"new", "filtered", "scored", "shortlisted", "approved", "skipped", "prepared",
             "saved", "applying"}
ALLOWED: dict[str, set[str]] = {
    "new": {"scored", "filtered", "shortlisted", "approved", "skipped", "closed", "applied"},
    "filtered": {"new", "approved", "skipped", "applied"},
    "scored": {"shortlisted", "approved", "skipped", "closed", "applied"},
    "shortlisted": {"approved", "skipped", "scored", "closed", "applied"},
    "approved": {"prepared", "skipped", "closed", "applied"},
    "skipped": {"approved", "new", "applied", "saved"},
    "saved": {"applying", "skipped", "applied", "closed"},
    "applying": {"applied", "saved", "skipped", "closed"},
    "prepared": {"applied", "approved", "skipped", "closed"},
    "applied": {"interview", "rejected", "offer", "ghosted"},
    "interview": {"offer", "rejected", "ghosted"},
    "ghosted": {"interview", "rejected", "offer"},
    "rejected": set(),
    "offer": set(),
    "closed": {"new"},
}
OUTCOMES = {"interview", "rejected", "offer", "ghosted"}


class TransitionError(ValueError):
    pass


class NotFound(LookupError):
    pass


@dataclass
class Job:
    dedupe_key: str
    company: str
    title: str
    source: str = "manual"
    ats: str | None = None
    ats_job_id: str | None = None
    location: str | None = None
    remote: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    url: str | None = None
    apply_url: str | None = None
    posted_at: str | None = None
    jd_path: str | None = None
    prescore: int | None = None
    status: str = "new"
    status_reason: str | None = None
    digest: str | None = None
    board_job_id: str | None = None


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None)  # autocommit; each write is its own unit
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    # SQLite's lower() only folds ASCII; this folds É, Ø, ß ... for company lookups
    from .pipeline import norm_url
    conn.create_function("nurl", 1, lambda u: norm_url(u) if isinstance(u, str) else u, deterministic=True)
    conn.create_function("fold", 1, lambda s: s.casefold() if isinstance(s, str) else s, deterministic=True)
    conn.executescript(SCHEMA)
    migrate(conn)
    return conn


def _add_column(conn: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    if column not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def migrate(conn: sqlite3.Connection) -> None:
    """Idempotent upgrade of an existing database for the browser extension."""
    _add_column(conn, "jobs", "digest", "TEXT")
    _add_column(conn, "jobs", "board_job_id", "TEXT")
    _add_column(conn, "applications", "cover_letter_path", "TEXT")
    conn.execute("CREATE TABLE IF NOT EXISTS digests("
                 "key TEXT PRIMARY KEY, url TEXT, digest TEXT, posting TEXT, created TEXT)")


def upsert_job(conn: sqlite3.Connection, job: Job) -> tuple[int, bool]:
    """Insert a job, or refresh last_seen if its dedupe_key is known. Returns (id, was_new)."""
    ts = now()
    row = conn.execute("SELECT id FROM jobs WHERE dedupe_key=?", (job.dedupe_key,)).fetchone()
    if row:
        conn.execute("UPDATE jobs SET last_seen=? WHERE id=?", (ts, row["id"]))
        return row["id"], False
    data = asdict(job) | {"first_seen": ts, "last_seen": ts}
    cols = ",".join(data)
    cur = conn.execute(f"INSERT INTO jobs({cols}) VALUES({','.join('?' * len(data))})", tuple(data.values()))
    _event(conn, cur.lastrowid, None, job.status, job.status_reason)
    return cur.lastrowid, True


def get_job(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        raise NotFound(f"no job with id {job_id}")
    return row


def update_job(conn: sqlite3.Connection, job_id: int, **cols) -> None:
    get_job(conn, job_id)
    sets = ",".join(f"{k}=?" for k in cols)
    conn.execute(f"UPDATE jobs SET {sets} WHERE id=?", (*cols.values(), job_id))


def set_status(conn: sqlite3.Connection, job_id: int, to: str, reason: str | None = None,
               follow_up_days: int = 7, resume_variant: str | None = None,
               cover_letter_path: str | None = None) -> None:
    """Moves the job. For `applied`, the application row is written in the same transaction, with the résumé and
    cover letter paths when given."""
    if to not in ALLOWED:
        raise TransitionError(f"unknown status '{to}'")
    cur = get_job(conn, job_id)["status"]
    if to not in ALLOWED[cur]:
        raise TransitionError(f"not allowed: {cur} -> {to}")
    if to == "skipped" and not (reason and reason.strip()):
        raise TransitionError("a reason is required to skip a job")
    ts = now()
    conn.execute("BEGIN")
    try:
        conn.execute("UPDATE jobs SET status=?, status_reason=? WHERE id=?", (to, reason, job_id))
        if to == "applied":
            follow = (datetime.fromisoformat(ts).date() + timedelta(days=follow_up_days)).isoformat()
            conn.execute(
                "INSERT INTO applications(job_id, applied_at, follow_up_on, resume_variant, cover_letter_path) "
                "VALUES(?,?,?,?,?) "
                "ON CONFLICT(job_id) DO UPDATE SET applied_at=excluded.applied_at, "
                "follow_up_on=excluded.follow_up_on, "
                "resume_variant=COALESCE(excluded.resume_variant, resume_variant), "
                "cover_letter_path=COALESCE(excluded.cover_letter_path, cover_letter_path)",
                (job_id, ts, follow, resume_variant, cover_letter_path))
        elif to in OUTCOMES:
            conn.execute("UPDATE applications SET outcome=? WHERE job_id=?", (to, job_id))
        _event(conn, job_id, cur, to, reason)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def _event(conn, job_id, from_status, to_status, note) -> None:
    conn.execute("INSERT INTO events(job_id, at, from_status, to_status, note) VALUES(?,?,?,?,?)",
                 (job_id, now(), from_status, to_status, note))


def events_for(conn: sqlite3.Connection, job_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM events WHERE job_id=? ORDER BY id", (job_id,)).fetchall()


def get_application(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM applications WHERE job_id=?", (job_id,)).fetchone()


def list_jobs(conn: sqlite3.Connection, status: str | None = None, limit: int = 50,
              company: str | None = None) -> list[sqlite3.Row]:
    conds, params = [], []
    if status:
        conds.append("status=?")
        params.append(status)
    if company:
        conds.append("instr(fold(company), ?) > 0")
        params.append(company.casefold())
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    return conn.execute(
        f"SELECT * FROM jobs {where} ORDER BY score IS NULL, score DESC, prescore DESC, first_seen DESC "
        f"LIMIT ?", (*params, limit)).fetchall()


def add_note(conn: sqlite3.Connection, job_id: int, text: str) -> int:
    get_job(conn, job_id)
    return conn.execute("INSERT INTO notes(job_id, at, text) VALUES(?,?,?)", (job_id, now(), text)).lastrowid


def notes_for(conn: sqlite3.Connection, job_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM notes WHERE job_id=? ORDER BY id", (job_id,)).fetchall()

