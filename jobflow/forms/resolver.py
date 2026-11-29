"""Fill a form's fields from the profile and the answers bank. Never guesses a fact.

Order per field: consent (never filled) -> EEO preference -> field map (profile) -> answers bank.
Whatever is left is `unresolved`: factual ones go to the user, free-text ones to the model."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .. import config, pipeline
from .schema import Field

FIELD_MAP = yaml.safe_load((Path(__file__).parent.parent / "templates" / "field_map.yaml").read_text(encoding="utf-8"))

CONSENT = re.compile(r"consent|i agree|agreement|acknowledg|terms (of|and)|privacy (policy|notice)|attest|"
                     r"certif(y|ication)|arbitrat|ai policy", re.I)
EEO = re.compile(r"gender|\brace\b|ethnic|veteran|disabilit|hispanic|latin[oax]|sexual orientation|transgender", re.I)
# only open questions are drafted; a text box asking for a fact ("High School Name") goes to the user
OPEN_QUESTION = re.compile(r"\b(why|describe|tell us|explain|elaborate|share|anything else|additional information|"
                           r"cover letter|motivat|proud|excit|interest(s|ed)? you|what (have|has|would|do|does|is|are|"
                           r"was|were|excites|interests|drew)|how (would|do|did|have|will))\b", re.I)
DECLINE = re.compile(r"decline|don.?t (wish|want)|do not (wish|want)|prefer not|not to (say|answer|disclose)|"
                     r"rather not", re.I)
US_STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
                "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())
COUNTRY_NAMES = {"US": "United States", "USA": "United States", "UK": "United Kingdom", "GB": "United Kingdom",
                 "CA": "Canada", "DE": "Germany", "IN": "India", "SG": "Singapore", "AU": "Australia",
                 "IE": "Ireland", "NL": "Netherlands", "FR": "France"}
COUNTRY_WORDS = {"US": ["united states", "u.s.", "usa", "us", "america"], "UK": ["united kingdom", "uk", "britain", "england"],
                 "CA": ["canada"], "DE": ["germany", "deutschland"], "IN": ["india"], "SG": ["singapore"],
                 "AU": ["australia"], "IE": ["ireland"], "NL": ["netherlands"], "FR": ["france"]}


@dataclass
class Value:
    value: object
    source: str            # profile | answers | eeo
    kind: str              # factual | freetext | eeo | file
    review: bool = False


@dataclass
class Resolution:
    resolved: dict = field(default_factory=dict)      # field key -> Value
    unresolved: list = field(default_factory=list)    # Fields


def classify(f: Field) -> str:
    text = f"{f.label} {' '.join(f.options)}"
    if f.type == "file":
        return "file"
    if CONSENT.search(text):
        return "consent"
    if EEO.search(f.label):
        return "eeo"
    if f.type == "textarea" and OPEN_QUESTION.search(f.label):
        return "freetext"
    return "factual"


def match_option(answer, options: list[str]) -> str | None:
    """The one option that `answer` names, or None when none or several fit."""
    if isinstance(answer, bool):
        answer = "Yes" if answer else "No"
    if not options:
        return None if answer in (None, "") else str(answer)
    a = str(answer).strip().casefold()
    exact = [o for o in options if o.strip().casefold() == a]
    if len(exact) == 1:
        return exact[0]
    lead = [o for o in options if re.match(rf"{re.escape(a)}\b", o.strip().casefold())]
    return lead[0] if len(lead) == 1 else None


def _countries_in(text: str) -> set[str]:
    t = f" {text.lower()} "
    found = {code for code, words in COUNTRY_WORDS.items()
             if any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t) for w in words)}
    if re.search(r",\s*([A-Z]{2})\b", text or "") and any(s in US_STATES for s in re.findall(r",\s*([A-Z]{2})\b", text)):
        found.add("US")
    return found


def _work_country(label: str, job_location: str, profile: config.Profile) -> dict | None:
    """The work_auth entry this question is about: named in the question, else the job's country."""
    entries = {str(w.get("country", "")).upper(): w for w in profile.get("work_auth") or []}
    for source in (label, job_location or ""):
        hits = [entries[c] for c in _countries_in(source) if c in entries]
        named = _countries_in(source)
        if named:
            return hits[0] if len(named) == 1 and hits else None   # a country we have no entry for: ask
    return None


def _computed(name: str, f: Field, profile: config.Profile, job_location: str, resume_path: str | None):
    g = profile.get
    if name == "full_name":
        return " ".join(x for x in (g("identity.first_name"), g("identity.last_name")) if x)
    if name == "location":
        return ", ".join(str(x) for x in (g("identity.city"), g("identity.region"), g("identity.country")) if x)
    exp = (g("experience") or [{}])[0] or {}
    current = str(exp.get("end", "present")).lower() in ("present", "current", "", "none")
    if name == "current_company":
        return exp.get("company") if current else None
    if name == "current_title":
        return exp.get("title") if current else None
    if name == "latest_company":
        return exp.get("company")
    if name == "latest_title":
        return exp.get("title")
    if name == "country_name":
        c = str(g("identity.country") or "")
        return COUNTRY_NAMES.get(c.upper(), c) or None
    if name == "city_state":
        return ", ".join(str(x) for x in (g("identity.city"), g("identity.region")) if x) or None
    if name == "resume":
        return resume_path
    if name == "salary":
        target, cur = g("compensation.target"), g("compensation.currency") or ""
        return f"{target:,} {cur}".strip() if isinstance(target, int) else None
    if name == "start":
        return g("availability.earliest_start") or (f"{g('availability.notice_period')} notice"
                                                     if g("availability.notice_period") else None)
    if name == "relocate":
        r = g("availability.relocate")
        return None if r is None else bool(r)
    if name in ("work_auth", "sponsorship"):
        entry = _work_country(f.label, job_location, profile)
        if entry is None:
            return None
        return bool(entry.get("authorized")) if name == "work_auth" else bool(entry.get("needs_sponsorship"))
    return None


def _from_profile(f: Field, profile, job_location, resume_path):
    label = f.label.strip().lower()
    for rule in FIELD_MAP:
        if re.search(rule["match"], label):
            v = rule["value"]
            raw = _computed(v[1:], f, profile, job_location, resume_path) if v.startswith("=") else profile.get(v)
            return raw if raw not in ("", None) else None
    return None


def _from_bank(f: Field, answers: list, company: str):
    q = config.normalize_question(f.label)
    scope_ok = {"global", f"company:{pipeline.norm_company(company)}"}
    pool = [a for a in answers if a.scope in scope_ok]
    for a in pool:
        if a.q == q:
            return a
    words = set(q.split())
    for a in pool:   # near match only when the choices are identical
        aw = set(a.q.split())
        if f.options and a.options_seen == f.options and words and len(words & aw) / len(words | aw) >= 0.75:
            return a
    return None


def resolve(fields: list[Field], profile: config.Profile, answers: list, job_location: str = "",
            company: str = "", resume_path: str | None = None) -> Resolution:
    out = Resolution()
    for f in fields:
        kind = classify(f)
        if kind == "consent":
            out.unresolved.append(f)
            continue
        value, source = None, None
        if kind == "eeo":
            key = next((k for k in ("gender", "race", "veteran", "disabilit") if k in f.label.lower()), None)
            pref = profile.get(f"eeo.{'disability' if key == 'disabilit' else key}", "decline") if key else "decline"
            if str(pref).lower() == "decline":
                value = next((o for o in f.options if DECLINE.search(o)), None)
            else:
                value = match_option(pref, f.options)
            source = "eeo"
        else:
            raw = _from_profile(f, profile, job_location, resume_path)
            if raw is not None:
                value, source = (raw if f.type == "file" else
                                 match_option(raw, f.options) if f.options else
                                 ("Yes" if raw is True else "No" if raw is False else raw)), "profile"
            if value is None:
                hit = _from_bank(f, answers, company)
                if hit is not None:
                    value = match_option(hit.answer, f.options) if f.options else hit.answer
                    source, kind = "answers", hit.kind if hit.kind in ("factual", "freetext") else kind
        if value is None:
            out.unresolved.append(f)
        else:
            out.resolved[f.key] = Value(value=value, source=source, kind=kind, review=kind == "freetext")
    return out
