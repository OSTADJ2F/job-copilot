"""Load and validate the user's YAML files: profile, preferences, answers bank."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

ANSWER_KINDS = {"factual", "freetext", "eeo", "consent"}
ANSWER_SOURCES = {"user", "profile", "model-approved", "inferred"}
PROFILE_REQUIRED = ("identity.first_name", "identity.last_name", "identity.email")


class ConfigError(ValueError):
    """A config file is missing, malformed, or has a bad key. Message names the key."""


def home() -> Path:
    """Workspace root. JOBFLOW_HOME overrides the current directory (used by tests)."""
    return Path(os.environ.get("JOBFLOW_HOME") or Path.cwd())


def data_dir() -> Path:
    return home() / "data"


def normalize_question(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _read_yaml(path: Path) -> Any:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"{path.name}: file not found at {path}")
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"{path.name}: invalid YAML ({e})") from e


@dataclass
class Profile:
    data: dict

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur


def load_profile(path: Path) -> Profile:
    raw = _read_yaml(path) or {}
    if not isinstance(raw, dict):
        raise ConfigError("profile.yaml: top level must be a mapping")
    prof = Profile(raw)
    for key in PROFILE_REQUIRED:
        val = prof.get(key)
        if val is None or (isinstance(val, str) and not val.strip()):
            raise ConfigError(f"profile.yaml: required key '{key}' is missing or empty")
    fallback = prof.get("eeo_if_no_decline")
    if fallback is not None:
        if not isinstance(fallback, dict) or not all(isinstance(v, list) for v in fallback.values()):
            raise ConfigError("profile.yaml: eeo_if_no_decline must map a topic to a list of option texts")
    variants = prof.get("resumes.variants")
    if variants is not None:
        if not isinstance(variants, dict):
            raise ConfigError("profile.yaml: resumes.variants must map a title pattern to a file")
        for pattern, rel in variants.items():
            try:
                re.compile(str(pattern))
            except re.error as e:
                raise ConfigError(f"profile.yaml: resumes.variants pattern '{pattern}' is not valid ({e})")
            if not isinstance(rel, str) or not rel.strip():
                raise ConfigError(f"profile.yaml: resumes.variants '{pattern}' needs a file path")
    return prof


@dataclass
class Preferences:
    titles_include: list = field(default_factory=list)
    titles_exclude: list = field(default_factory=list)
    locations: list = field(default_factory=list)
    remote: Any = True
    min_salary: int | None = None
    max_age_days: int = 14
    keywords: list = field(default_factory=list)
    must_have: list = field(default_factory=list)
    nice_to_have: list = field(default_factory=list)
    dealbreakers: list = field(default_factory=list)
    company_blocklist: list = field(default_factory=list)
    prescore_threshold: int = 45
    shortlist_size: int = 15
    sources: dict = field(default_factory=dict)
    follow_up_days: int = 7


def load_preferences(path: Path) -> Preferences:
    raw = _read_yaml(path) or {}
    if not isinstance(raw, dict):
        raise ConfigError("preferences.yaml: top level must be a mapping")
    defaults = Preferences()
    known = {f.name for f in fields(Preferences)}
    for key, val in raw.items():
        if key not in known:
            raise ConfigError(f"preferences.yaml: unknown key '{key}'")
        expected = getattr(defaults, key)
        if val is None:
            continue
        if isinstance(expected, list) and not isinstance(val, list):
            raise ConfigError(f"preferences.yaml: '{key}' must be a list")
        numeric = key == "min_salary" or (isinstance(expected, int) and not isinstance(expected, bool))
        if numeric and not (isinstance(val, int) and not isinstance(val, bool)):
            raise ConfigError(f"preferences.yaml: '{key}' must be a whole number")
    prefs = Preferences(**{k: v for k, v in raw.items() if v is not None})
    for key in ("titles_include", "titles_exclude"):
        for pat in getattr(prefs, key):
            try:
                re.compile(str(pat))
            except re.error as e:
                raise ConfigError(f"preferences.yaml: {key} entry '{pat}' is not a valid pattern ({e}); "
                                  "write it as plain text or escape symbols like ( + .")
    if prefs.remote not in (True, False, "hybrid"):
        raise ConfigError("preferences.yaml: 'remote' must be true, false or hybrid")
    if not isinstance(prefs.sources, dict):
        raise ConfigError("preferences.yaml: 'sources' must be a mapping like {remotive: false}")
    return prefs


@dataclass
class Answer:
    q: str
    answer: Any
    kind: str = "factual"
    options_seen: list = field(default_factory=list)
    scope: str = "global"
    source: str = "user"
    extra: dict = field(default_factory=dict, repr=False)   # keys of the YAML entry this tool does not know: kept


_ANSWER_KEYS = tuple(f.name for f in fields(Answer) if f.name != "extra")   # in file order


def load_answers(path: Path) -> list[Answer]:
    raw = _read_yaml(path) or []
    if not isinstance(raw, list):
        raise ConfigError("answers.yaml: top level must be a list")
    out = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict) or "q" not in item or "answer" not in item:
            raise ConfigError(f"answers.yaml: entry {i + 1} needs 'q' and 'answer'")
        a = Answer(**{k: v for k, v in item.items() if k in _ANSWER_KEYS},
                   extra={k: v for k, v in item.items() if k not in _ANSWER_KEYS})
        if a.kind not in ANSWER_KINDS:
            raise ConfigError(f"answers.yaml: entry {i + 1} has bad kind '{a.kind}'")
        if a.source not in ANSWER_SOURCES:
            raise ConfigError(f"answers.yaml: entry {i + 1} has bad source '{a.source}'")
        a.q = normalize_question(a.q)
        out.append(a)
    return out


def save_answers(path: Path, answers: list[Answer]) -> None:
    """Writes the bank through a temp file in the same folder and a rename, so a crash never leaves it half
    written. Unknown keys of an entry are written back; YAML comments and formatting are not kept."""
    rows = [{**{k: getattr(a, k) for k in _ANSWER_KEYS}, **{k: v for k, v in a.extra.items() if k not in _ANSWER_KEYS}}
            for a in answers]
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(yaml.safe_dump(rows, sort_keys=False, allow_unicode=True), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


ATS_NAMES = {"greenhouse", "lever", "ashby"}


def load_companies(path: Path) -> list[dict]:
    raw = _read_yaml(path) or []
    if not isinstance(raw, list):
        raise ConfigError("companies.yaml: top level must be a list")
    for i, c in enumerate(raw):
        if not isinstance(c, dict) or not c.get("slug") or c.get("ats") not in ATS_NAMES:
            raise ConfigError(f"companies.yaml: entry {i + 1} needs name, ats ({', '.join(sorted(ATS_NAMES))}) "
                              "and slug")
        c.setdefault("name", c["slug"])
    return raw


def save_companies(path: Path, companies: list[dict]) -> None:
    header = "# Watchlist of companies whose job boards are fetched directly.\n"
    body = yaml.safe_dump(companies, sort_keys=False, allow_unicode=True, default_flow_style=None)
    Path(path).write_text(header + body, encoding="utf-8")
