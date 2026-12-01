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

def _word_search(pattern: str, text: str) -> bool:
    return re.search(rf"(?<!\w)(?:{pattern})(?!\w)", text, re.I) is not None


def title_matches(pattern: str, title: str) -> bool:
    """Whole-word match: plain text first (so "c++ developer" works as typed), then as a pattern.
    "intern" matches "Engineering Intern" but not "Internal Tools"."""
    t = title or ""
    if _word_search(re.escape(pattern), t):
        return True
    try:
        return _word_search(pattern, t)
    except re.error:
        return False


def _age_days(posted_at: str | None, today: date) -> int | None:
    if not posted_at:
        return None
    try:
        return (today - date.fromisoformat(posted_at[:10])).days
    except ValueError:
        return None


def _location_ok(job, prefs) -> bool:
    """Places (cities) match by name. A country ("Canada") also matches its provinces and main cities.
    Remote jobs pass when remote is allowed, unless they name only countries outside the wanted ones."""
    if not prefs.locations:
        return True
    from .forms.resolver import countries_in       # lazy: resolver imports this module
    loc = (job.location or "").casefold()
    wanted = set().union(*(countries_in(str(l)) for l in prefs.locations))
    places = [str(l) for l in prefs.locations if not countries_in(str(l))]
    if any(p.casefold() in loc for p in places):
        return True
    # ", CA" / ", DE" / ", IN" alone are US states as often as countries: they don't count as evidence here
    found = countries_in(re.sub(r",\s*(CA|DE|IN)(?![A-Za-z])", ",", job.location or ""))
    if wanted and found & wanted:
        return True
    if prefs.remote is True and job.remote == "remote":
        return not wanted or not found
    return False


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
    # only trust annual-looking figures; "$1,000 - $2,000 stipend" must not hide a job
    if prefs.min_salary and job.salary_max and PLAUSIBLE_SALARY <= job.salary_max < prefs.min_salary:
        return f"pays up to {job.salary_max}"
    return None


PLAUSIBLE_SALARY = 20000


def prescore(job, prefs, today: date | None = None) -> int:
    """0-100 among jobs that passed the hard filter: title 20, keywords 50, salary 15, recency 15.

    A title match with no keyword hits and nothing else known scores ~42, under the default
    threshold of 45, so keywords decide what reaches the model."""
    today = today or date.today()
    if not prefs.titles_include:
        title = 10
    else:
        title = 20 if any(title_matches(p, job.title) for p in prefs.titles_include) else 0
    text = f"{job.title}\n{getattr(job, 'description', '') or ''}"
    if prefs.keywords:
        hits = sum(1 for k in prefs.keywords if _word_search(re.escape(str(k)), text))
        kw = round(50 * hits / len(prefs.keywords))
    else:
        kw = 25
    top = job.salary_max or job.salary_min          # "from $65,000" gives only a floor
    known = top and top >= PLAUSIBLE_SALARY
    if known and prefs.min_salary:
        salary = 15 if top >= prefs.min_salary else 0
    else:
        salary = 15 if known else 7
    if getattr(job, "ats", None):
        recency = 10                     # open on the company's own board
    else:
        age = _age_days(job.posted_at, today)
        recency = 7 if age is None else 15 if age <= 3 else 10 if age <= 7 else 5 if age <= 14 else 2
    return max(0, min(100, title + kw + salary + recency))


# ---- duplicate detection across sources ------------------------------------

_TRACKING = re.compile(r"^(utm_\w+|ref|source|src|gh_src|lever-source|lever-origin|trk|refid|fbclid|gclid)$")


def norm_url(url: str | None) -> str:
    """Same posting, same string: drops scheme, www, fragment, tracking parameters, the apply suffix.
    Identifying parameters (e.g. HN's ?id=) are kept, sorted."""
    u = (url or "").strip().lower().split("#", 1)[0]
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    path, _, query = u.partition("?")
    path = re.sub(r"/(apply|application)$", "", path.rstrip("/"))
    params = sorted(p for p in query.split("&") if p and not _TRACKING.match(p.split("=", 1)[0]))
    return path + ("?" + "&".join(params) if params else "")


_LOC_ALIASES = [(r"\bunited states(?: of america)?\b|\busa\b|\bu\.s\.(?:a\.)?", " us "),
                (r"\bunited kingdom\b|\bu\.k\.|\bgreat britain\b", " uk "),
                (r"\bnew york city\b|\bnyc\b", " new york "),
                (r"\bsf\b|\bbay area\b", " san francisco ")]
_LOC_GENERIC = {"remote", "hybrid", "onsite", "on", "site", "friendly", "travel", "required", "hq", "and", "or",
                "the", "anywhere", "worldwide", "first", "only", "based", "in", "office", "time", "zone", "zones"}


def location_tokens(location: str | None) -> set[str]:
    loc = (location or "").lower()
    for rx, rep in _LOC_ALIASES:
        loc = re.sub(rx, rep, loc)
    return {w for w in _words(loc) if w not in _LOC_GENERIC and len(w) > 1}


def locations_overlap(a: str | None, a_remote: str | None, b: str | None, b_remote: str | None) -> bool:
    ta, tb = location_tokens(a), location_tokens(b)
    if a_remote == "remote" and b_remote == "remote":
        return not ta or not tb or bool(ta & tb)      # Remote-US vs Remote-EU stay apart
    if a_remote == "remote" or b_remote == "remote":
        return True                                    # aggregator "USA, remote" vs board city
    return bool(ta & tb)
