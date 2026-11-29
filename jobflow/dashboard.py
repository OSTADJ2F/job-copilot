"""dashboard.html: one static local page of the tracker. No scripts, no network.

Every job field comes from third-party postings, so all of it is escaped, and only http(s) links are
written. The page's CSP forbids scripts and remote loads even if something slipped through.
"""
from __future__ import annotations

import html
import os
import sqlite3
import tempfile
from pathlib import Path

STAGES = ["shortlisted", "approved", "prepared", "applied", "interview", "offer"]     # drawn as bars
OTHER = ["new", "scored", "rejected", "ghosted", "skipped", "filtered", "closed"]       # one line of counts
OPEN = ("shortlisted", "approved", "prepared", "applied", "interview")

CSS = """
:root{--surface:#fcfcfb;--panel:#ffffff;--ink:#0b0b0b;--ink2:#52514e;--muted:#898781;--grid:#e1e0d9;
--bar:#2a78d6;--track:#f0efec}
@media (prefers-color-scheme:dark){:root{--surface:#1a1a19;--panel:#222220;--ink:#f0efec;--ink2:#c3c2b7;
--muted:#898781;--grid:#2c2c2a;--bar:#3987e5;--track:#2c2c2a}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1100px;margin:0 auto;padding:28px 24px 60px}
header{display:flex;justify-content:space-between;align-items:baseline;gap:16px;margin-bottom:20px}
h1{font-size:22px;margin:0}
h2{font-size:15px;margin:0 0 10px}
.sub,.empty{color:var(--ink2)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:20px}
.tile,section{background:var(--panel);border:1px solid var(--grid);border-radius:8px;padding:14px 16px}
section{margin-bottom:16px;overflow-x:auto}
.tile .v{font-size:26px;font-weight:600}
.tile .k{color:var(--ink2);font-size:12px}
.bars{display:grid;grid-template-columns:110px 1fr 40px;gap:6px 10px;align-items:center}
.bars .name{color:var(--ink2)}
.track{height:12px;background:var(--track);border-radius:0 4px 4px 0}
.fill{height:12px;background:var(--bar);border-radius:0 4px 4px 0}
.other{color:var(--ink2);margin:12px 0 0}
.bars .n{text-align:right;font-variant-numeric:tabular-nums}
table{border-collapse:collapse;width:100%}
th{text-align:left;font-weight:600;color:var(--ink2);font-size:12px;border-bottom:1px solid var(--grid);padding:6px 8px}
td{border-bottom:1px solid var(--grid);padding:6px 8px;vertical-align:top}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.why{color:var(--ink2);max-width:360px}
a{color:inherit}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}
"""


def esc(v) -> str:
    return "" if v is None else html.escape(str(v), quote=True)


def link(url, text) -> str:
    u = (url or "").strip()
    if u.lower().startswith(("http://", "https://")):
        return f'<a href="{esc(u)}" target="_blank" rel="noopener noreferrer">{esc(text)}</a>'
    return esc(text)


def pct(x) -> str:
    return "n/a" if x is None else f"{round(x * 100)}%"


def table(cols: list[str], rows: list[list[str]], empty: str, num: set[int] = frozenset()) -> str:
    if not rows:
        return f'<p class="empty">{esc(empty)}</p>'
    head = "".join(f'<th class="num">{esc(c)}</th>' if i in num else f"<th>{esc(c)}</th>" for i, c in enumerate(cols))
    body = "".join("<tr>" + "".join(f'<td class="num">{c}</td>' if i in num else
                                    (f'<td class="why">{c}</td>' if cols[i] == "why" else f"<td>{c}</td>")
                                    for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render(conn: sqlite3.Connection, today: str) -> str:
    from .commands import calibration, skip_reasons      # avoid import cycle
    by = {r[0]: r[1] for r in conn.execute("SELECT status, count(*) FROM jobs GROUP BY status")}
    total = sum(by.values())
    applied = conn.execute("SELECT count(*) FROM applications WHERE applied_at IS NOT NULL").fetchone()[0]
    replied = conn.execute("SELECT count(*) FROM applications WHERE outcome IN "
                           "('interview','offer','rejected')").fetchone()[0]
    due = conn.execute(
        "SELECT j.id, j.company, j.title, j.url, a.applied_at, a.follow_up_on FROM applications a "
        "JOIN jobs j ON j.id = a.job_id WHERE a.outcome IS NULL AND j.status='applied' "
        "AND a.follow_up_on <= ? ORDER BY a.follow_up_on", (today,)).fetchall()
    marks = ",".join("?" * len(OPEN))
    open_rows = conn.execute(
        f"SELECT * FROM jobs WHERE status IN ({marks}) ORDER BY "
        f"CASE status WHEN 'interview' THEN 0 WHEN 'applied' THEN 1 WHEN 'prepared' THEN 2 "
        f"WHEN 'approved' THEN 3 ELSE 4 END, score IS NULL, score DESC LIMIT 200", OPEN).fetchall()
    recent = conn.execute(
        "SELECT j.id, j.company, j.title, j.url, a.applied_at, a.outcome FROM applications a "
        "JOIN jobs j ON j.id = a.job_id WHERE a.applied_at IS NOT NULL ORDER BY a.applied_at DESC LIMIT 25").fetchall()
    cal, reasons = calibration(conn), skip_reasons(conn)

    tiles = "".join(f'<div class="tile"><div class="v">{esc(v)}</div><div class="k">{esc(k)}</div></div>' for k, v in [
        ("jobs tracked", total), ("applied", applied),
        ("response rate", pct(replied / applied) if applied else "n/a"), ("follow-ups due", len(due))])

    peak = max([by.get(s, 0) for s in STAGES] + [1])
    bars = "".join(
        f'<div class="name">{s}</div><div class="track" title="{s}: {by.get(s, 0)}">'
        f'<div class="fill" style="width:{by.get(s, 0) / peak * 100:.1f}%"></div></div>'
        f'<div class="n" data-stage="{s}">{by.get(s, 0)}</div>' for s in STAGES)
    other = " · ".join(f'<span data-stage="{s}">{by.get(s, 0)}</span> {s}' for s in OTHER)

    due_t = table(["#", "company", "title", "applied", "follow up since"],
                  [[esc(r["id"]), esc(r["company"]), link(r["url"], r["title"]), esc((r["applied_at"] or "")[:10]),
                    esc(r["follow_up_on"])] for r in due], "Nothing due.", {0})
    open_t = table(["#", "status", "company", "title", "location", "score", "why"],
                   [[esc(r["id"]), esc(r["status"]), esc(r["company"]), link(r["url"], r["title"]),
                     esc(r["location"]), esc(r["score"]), esc(r["why"])] for r in open_rows],
                   "Nothing in progress. Run /job-search.", {0, 5})
    recent_t = table(["applied", "company", "title", "outcome"],
                     [[esc((r["applied_at"] or "")[:10]), esc(r["company"]), link(r["url"], r["title"]),
                       esc(r["outcome"] or "waiting")] for r in recent], "No applications yet.")
    cal_t = table(["scorer said", "you decided", "approved", "applied", "interviews"],
                  [[v, esc(c["decided"]), pct(c["approval_rate"]), esc(c["applied"]), esc(c["interviews"])]
                   for v, c in cal.items()], "", {1, 2, 3, 4})
    reasons_t = table(["skip reason", "times"], [[esc(r["reason"]), esc(r["count"])] for r in reasons],
                      "No skips yet.", {1})

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Job search</title><style>{CSS}</style></head>
<body><main>
<header><h1>Job search</h1><span class="sub">updated {esc(today)} · refreshes after every jobflow change</span></header>
<div class="tiles">{tiles}</div>
<section id="due"><h2>Follow-ups due</h2>{due_t}</section>
<section id="pipeline"><h2>Where your jobs are now</h2><div class="bars">{bars}</div><p class="other">Also: {other}</p></section>
<section id="open"><h2>In progress</h2>{open_t}</section>
<div class="cols">
<section id="recent"><h2>Recent applications</h2>{recent_t}</section>
<section id="calibration"><h2>Scorer vs. your decisions</h2>{cal_t}<br>{reasons_t}</section>
</div>
</main></body></html>
"""


def write(conn: sqlite3.Connection, path: Path, today: str) -> None:
    """Atomic: a unique temp file, then replace (two jobflow processes may write at once)."""
    path = Path(path)
    page = render(conn, today)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".dashboard-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(page)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
