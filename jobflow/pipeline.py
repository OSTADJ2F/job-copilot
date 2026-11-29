"""Normalize, dedupe, filter and prescore postings. Pure functions, no I/O."""
from __future__ import annotations

import re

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
