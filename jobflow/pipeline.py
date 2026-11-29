"""Normalize, dedupe, filter and prescore postings. Pure functions, no I/O."""
from __future__ import annotations

import re
from datetime import date

_TITLE_ABBR = {"sr": "senior", "snr": "senior", "jr": "junior", "mgr": "manager", "eng": "engineer",
               "engr": "engineer", "dev": "developer", "swe": "software engineer"}
_TITLE_NOISE = {"remote", "hybrid", "onsite", "on", "site", "m", "f", "d", "x"}
_COMPANY_SUFFIX = {"inc", "llc", "ltd", "corp", "corporation", "co", "gmbh", "plc", "limited", "sa", "ag"}


def _words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split()


_SYMBOL_WORDS = [("c++", " cpp "), ("c#", " csharp "), ("f#", " fsharp "), (".net", " dotnet ")]


def norm_title(title: str) -> str:
    t = (title or "").lower()
    for sym, word in _SYMBOL_WORDS:          # keep C++ / C# / .NET apart before punctuation is stripped
        t = t.replace(sym, word)
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", t)   # drop (Remote), [Req 123]
    t = re.sub(r"\b(?:req|job|id|r)?[-#: ]?\d{3,}\b", " ", t)          # drop requisition numbers
    out = []
    for w in _words(t):
        if w in _TITLE_NOISE:
            continue
        out.extend(_TITLE_ABBR.get(w, w).split())
    return " ".join(out)


def norm_company(company: str) -> str:
    words = _words(company)
    while len(words) > 1 and words[-1] in _COMPANY_SUFFIX:
        words.pop()
    return " ".join(words)


def norm_location(location: str | None) -> str:
    words = _words(location)
    if "remote" in words:                    # "Remote (US)" == "US - Remote" != "Remote - EU"
        return " ".join(["remote", *sorted(w for w in words if w != "remote")])
    return " ".join(words)


def dedupe_key(company: str, title: str, location: str | None) -> str:
    return f"{norm_company(company)}|{norm_title(title)}|{norm_location(location)}"


# ---- hard filter and prescore ---------------------------------------------

def title_matches(pattern: str, title: str) -> bool:
    """Plain text match first (so "c++ developer" works as typed), then regex."""
    t = title or ""
    return pattern.casefold() in t.casefold() or re.search(pattern, t, re.I) is not None


def _age_days(posted_at: str | None, today: date) -> int | None:
    if not posted_at:
        return None
    try:
        return (today - date.fromisoformat(posted_at[:10])).days
    except ValueError:
        return None


def _location_ok(job, prefs) -> bool:
    if not prefs.locations:
        return True
    loc = (job.location or "").casefold()
    if any(l.casefold() in loc for l in prefs.locations):
        return True
    return prefs.remote is True and job.remote == "remote"


def hard_filter(job, prefs, today: date | None = None) -> str | None:
    """Reason the job is out, or None if it passes. Cheap checks only; judgment is the scorer's."""
    today = today or date.today()
    if any(norm_company(b) == norm_company(job.company) for b in prefs.company_blocklist):
        return "company on blocklist"
    for pat in prefs.titles_exclude:
        if title_matches(pat, job.title):
            return f"title excludes '{pat}'"
    if prefs.titles_include and not any(title_matches(p, job.title) for p in prefs.titles_include):
        return "title not in targets"
    # ATS boards list only open roles; their publish date is often months old. Age only matters
    # for aggregators, where old posts are usually filled.
    age = None if getattr(job, "ats", None) else _age_days(job.posted_at, today)
    if age is not None and age > prefs.max_age_days:
        return f"posted {age} days ago"
    if not _location_ok(job, prefs):
        return "location not in targets"
    if prefs.min_salary and job.salary_max and job.salary_max < prefs.min_salary:
        return f"pays up to {job.salary_max}"
    return None


def prescore(job, prefs, today: date | None = None) -> int:
    """0-100: title 40, must-have keywords 30, location 15, salary 10, recency 5."""
    today = today or date.today()
    if not prefs.titles_include:
        title = 20
    else:
        title = 40 if any(title_matches(p, job.title) for p in prefs.titles_include) else 0
    text = f"{job.title}\n{getattr(job, 'description', '') or ''}".casefold()
    if prefs.must_have:
        hits = sum(1 for m in prefs.must_have if str(m).casefold() in text)
        must = round(30 * hits / len(prefs.must_have))
    else:
        must = 15
    location = 15 if _location_ok(job, prefs) else 0
    if job.salary_max and prefs.min_salary:
        salary = 10 if job.salary_max >= prefs.min_salary else 0
    else:
        salary = 10 if job.salary_max else 5
    age = _age_days(job.posted_at, today)
    recency = 2 if age is None else 5 if age <= 3 else 3 if age <= 7 else 1
    return max(0, min(100, title + must + location + salary + recency))
