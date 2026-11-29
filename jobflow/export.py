"""tracker.csv: a read-only view of the database for Excel."""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

COLUMNS = ["id", "company", "title", "location", "status", "score", "verdict", "why", "applied_at",
           "follow_up_on", "outcome", "status_reason", "url", "first_seen"]


def export_csv(conn: sqlite3.Connection, path: Path) -> int:
    rows = conn.execute(
        "SELECT j.*, a.applied_at, a.follow_up_on, a.outcome FROM jobs j "
        "LEFT JOIN applications a ON a.job_id = j.id ORDER BY j.id").fetchall()
    tmp = Path(path).with_suffix(".csv.tmp")
    # utf-8-sig so Excel reads non-ASCII company names correctly
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for r in rows:
            w.writerow(["" if r[c] is None else r[c] for c in COLUMNS])
    try:
        tmp.replace(path)
    except PermissionError:   # open in Excel: keep the old file, drop the new one
        tmp.unlink(missing_ok=True)
        return -1
    return len(rows)
