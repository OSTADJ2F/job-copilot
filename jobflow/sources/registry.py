"""Which sources to fetch: the company watchlist plus enabled aggregators."""
from __future__ import annotations

import re

import httpx

from .arbeitnow import ArbeitnowSource
from .ashby import AshbySource
from .greenhouse import GreenhouseSource
from .hn import HNSource
from .lever import LeverSource
from .remotive import RemotiveSource

ATS_CLASSES = {"greenhouse": GreenhouseSource, "lever": LeverSource, "ashby": AshbySource}

_ATS_URLS = [
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_app\?(?:[^#]*&)?for=([\w-]+)", re.I)),
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?!embed\b)([\w-]+)", re.I)),
    ("lever", re.compile(r"jobs\.(?:eu\.)?lever\.co/([\w-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([\w.%-]+)", re.I)),
]

# name -> (factory(prefs) -> Source, on by default). Override in preferences.yaml, e.g.
# `sources: {hn: false, arbeitnow: true}`.
AGGREGATORS: dict = {
    "remotive": (RemotiveSource, True),
    "hn": (HNSource, True),
    "arbeitnow": (ArbeitnowSource, False),
}


def make_client() -> httpx.Client:
    return httpx.Client(timeout=25, follow_redirects=True, headers={"User-Agent": "jobflow/0.1"})


def detect_ats(url: str | None) -> tuple[str, str] | None:
    for ats, rx in _ATS_URLS:
        m = rx.search(url or "")
        if m:
            return ats, m.group(1).lower()
    return None


def build_sources(companies: list[dict], prefs) -> list:
    out = [ATS_CLASSES[c["ats"]](c["name"], c["slug"]) for c in companies]
    for name, (factory, default_on) in AGGREGATORS.items():
        if prefs.sources.get(name, default_on):
            out.append(factory(prefs))
    return out


def slug_candidates(name: str) -> list[str]:
    words = re.sub(r"[^a-z0-9 ]+", "", name.lower()).split()
    while len(words) > 1 and words[-1] in {"inc", "llc", "ltd", "corp", "co", "technologies", "labs"}:
        words.pop()
    cands = ["".join(words), "-".join(words), words[0] if words else ""]
    return [c for i, c in enumerate(cands) if c and c not in cands[:i]]


def probe(name: str, client: httpx.Client) -> tuple[str, str, int] | None:
    """Find a company's public board by trying likely slugs on each ATS. Returns (ats, slug, jobs).

    Several boards can answer for one slug (a stale or unrelated board); the largest wins."""
    for slug in slug_candidates(name):
        hits = []
        for ats, cls in ATS_CLASSES.items():
            try:
                jobs = cls(name, slug).fetch(client)
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                continue
            if jobs:
                hits.append((len(jobs), ats))
        if hits:
            count, ats = max(hits)
            return ats, slug, count
    return None


_ATS_JOB_URLS = [
    ("greenhouse", re.compile(r"greenhouse\.io/([\w-]+)/jobs/(\d+)", re.I)),
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_app\?(?=[^#]*for=([\w-]+))(?=[^#]*token=(\d+))", re.I)),
    ("lever", re.compile(r"lever\.co/([\w-]+)/([0-9a-f]{8}-[0-9a-f-]{27})", re.I)),
    ("ashby", re.compile(r"ashbyhq\.com/([\w.%-]+)/([0-9a-f]{8}-[0-9a-f-]{27})", re.I)),
]


def detect_ats_job(url: str | None) -> tuple[str, str, str] | None:
    """(ats, slug, posting id) for a link to one posting on a public ATS board."""
    for ats, rx in _ATS_JOB_URLS:
        m = rx.search(url or "")
        if m:
            return ats, m.group(1).lower(), m.group(2).lower()
    return None
