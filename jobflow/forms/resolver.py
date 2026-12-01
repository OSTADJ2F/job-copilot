"""Fill a form's fields from the profile and the answers bank. Never guesses a fact.

Per field: secret/consent (never filled) -> EEO preference -> field map (profile) -> answers bank
(exact question, right scope). Whatever is left is `unresolved`: factual ones go to the user,
open free-text questions to the model."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .. import config, pipeline
from .schema import Field

FIELD_MAP = yaml.safe_load((Path(__file__).parent.parent / "templates" / "field_map.yaml").read_text(encoding="utf-8"))

SECRET = re.compile(r"passw(or)?d|passcode|\bpin\b|security (code|question|answer)|social security|\bssn\b|"
                    r"national insurance|passport (no|number)|bank account|routing number|card number|\bcvv\b", re.I)
CONSENT = re.compile(r"consent|i agree|agreement|acknowledg|terms (of|and)|privacy (policy|notice|statement)|"
                     r"attest|certif(y|ication)|arbitrat|ai policy|\baccept\b|i confirm|i understand|have read|"
                     r"permission|personal data|gdpr|data protection|retain my", re.I)
EEO = re.compile(r"gender|\brace\b|ethnic|veteran|disabilit|hispanic|latin[oax]|sexual orientation|transgender|lgbt", re.I)
DECLINE = re.compile(r"decline|don.?t (wish|want)|do not (wish|want)|prefer not|not to (say|answer|disclose)|"
                     r"rather not", re.I)
# drafted by the model only when the box asks an open question and no fact is being asked for
OPEN_QUESTION = re.compile(r"\b(why|describe|tell us|explain|elaborate|share|anything else|additional information|"
                           r"cover letter|motivat|proud|excit|interest(s|ed)? you|what (have you|would you|excites|"
                           r"interests|drew)|how (would you|will you|have you))\b", re.I)
FACT_WORDS = re.compile(r"salary|compensation|\bpay\b|notice|hear about|how many|years|visa|sponsor|language|"
                        r"location|pronoun|address|phone|e-?mail|\bname\b|school|university|degree|gpa|graduat|"
                        r"\bdate\b|citizen|clearance|authori[sz]", re.I)
# questions whose answer depends on the company asking: never reused at another company
COMPANY_RELATIVE = re.compile(r"\b(this|our) (company|organi[sz]ation|team|firm)\b|\b(work|worked|works) (for|with|at) "
                              r"us\b|\bhere\b|referr|previously (worked|applied|interviewed|employed)|"
                              r"ever (worked|been employed|applied|interviewed)|employed by|affiliate|know anyone|"
                              r"interviewed (at|with)|applied (to|at|with) ", re.I)
WORK_AUTH = re.compile(r"authori[sz]ed to work|legally (able|eligible) to work|right to work|work authori[sz]ation|"
                       r"sponsor", re.I)
# fields about someone else: the user's own email/phone must not land in them
OTHER_PERSON = re.compile(r"referr|reference|employee who|recruiter|manager|emergency|extension|spouse|parent", re.I)

US_STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
                "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())
# state codes that are also common country codes: "Toronto, CA", "Berlin, DE", "Bangalore, IN"
AMBIGUOUS_STATES = {"CA", "DE", "IN"}
COUNTRY_NAMES = {"US": "United States", "USA": "United States", "UK": "United Kingdom", "GB": "United Kingdom",
                 "CA": "Canada", "DE": "Germany", "IN": "India", "SG": "Singapore", "AU": "Australia",
                 "IE": "Ireland", "NL": "Netherlands", "FR": "France", "IL": "Israel"}
COUNTRY_WORDS = {"US": ["united states", "u.s.", "u.s.a.", "usa"], "UK": ["united kingdom", "britain", "england"],
                 "CA": ["canada", "ontario", "quebec", "british columbia", "alberta", "manitoba", "saskatchewan",
                        "nova scotia", "new brunswick", "newfoundland", "prince edward island", "yukon", "nunavut",
                        "northwest territories", "toronto", "vancouver", "montreal", "montréal", "ottawa",
                        "calgary", "edmonton", "kitchener", "halifax", "winnipeg", "mississauga", "markham",
                        "burnaby", "saskatoon", "regina", "gatineau", "quebec city"], "DE": ["germany", "deutschland"], "IN": ["india"], "SG": ["singapore"],
                 "AU": ["australia"], "IE": ["ireland"], "NL": ["netherlands"], "FR": ["france"], "IL": ["israel"]}
COUNTRY_CODES_AFTER_COMMA = {"UK", "GB", "SG", "AU", "IE", "NL", "FR"}
# Canadian province codes ("Toronto, ON"); none is also a US state code
PROVINCES = set("ON QC BC AB MB SK NS NB NL PE YT NT NU".split())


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
    if SECRET.search(f.label):
        return "secret"
    if f.type == "file":
        return "file"
    if CONSENT.search(text) or (f.type == "checkbox" and len(f.options) <= 1):
        return "consent"          # single tick boxes are agreements or opt-ins: the user ticks them
    if EEO.search(f.label):
        return "eeo"
    if f.type == "textarea" and OPEN_QUESTION.search(f.label) and not FACT_WORDS.search(f.label):
        return "freetext"
    return "factual"


def _norm_opt(s: str) -> str:
    return re.sub(r"^[\W_]+|[\W_]+$", "", str(s).strip().casefold())


def match_option(answer, options: list[str]) -> str | None:
    """The one option equal to `answer` (ignoring case and surrounding punctuation), else None.
    "No" never picks "No, but I will require sponsorship later"."""
    if isinstance(answer, bool):
        answer = "Yes" if answer else "No"
    if not options:
        return None if answer in (None, "") else str(answer)
    a = _norm_opt(answer)
    hits = [o for o in options if _norm_opt(o) == a]
    return hits[0] if len(hits) == 1 else None


def countries_in(text: str | None) -> set[str]:
    text = text or ""
    low = f" {text.lower()} "
    found = {code for code, words in COUNTRY_WORDS.items()
             if any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", low) for w in words)}
    if re.search(r"(?<![A-Za-z])US(?![A-Za-z])", text):         # "US", never the pronoun "us"
        found.add("US")
    if re.search(r"(?<![A-Za-z])UK(?![A-Za-z])", text):
        found.add("UK")
    codes = re.findall(r",\s*([A-Z]{2})(?![A-Za-z])", text)
    found |= {c for c in codes if c in COUNTRY_CODES_AFTER_COMMA}
    if any(c in PROVINCES for c in codes):
        found.add("CA")
    states = [c for c in codes if c in US_STATES]
    if any(s not in AMBIGUOUS_STATES for s in states):
        found.add("US")
    elif states:                                                   # only CA/DE/IN: could be either
        found |= {"US"} | {s for s in states if s in AMBIGUOUS_STATES}
    return found


def _work_entry(label: str, job_location: str, profile: config.Profile) -> dict | None:
    """The work_auth entry this question is about: the country it names, else the job's country.
    None when that is unknown, ambiguous, or a country the profile says nothing about."""
    entries = {str(w.get("country", "")).upper(): w for w in profile.get("work_auth") or []}
    for source in (label, job_location):
        named = countries_in(source)
        if named:
            code = next(iter(named)) if len(named) == 1 else None
            return entries.get(code) if code else None
    return None


def scope_for(f: Field, company: str, job_id: int | None = None) -> str:
    """Where a user's answer to this question may be reused."""
    if WORK_AUTH.search(f.label) and not countries_in(f.label):
        return f"job:{job_id}"                       # depends on where this job is
    if COMPANY_RELATIVE.search(f.label) or re.search(r"\bus\b", f.label):
        return f"company:{pipeline.norm_company(company)}"
    return "global"


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
DEGREE_LEVELS = [(r"ph\.?\s?d|doctor of philosophy|doctorate", "Doctor of Philosophy (Ph.D.)", "PhD"),
                 (r"m\.?b\.?a", "Master of Business Administration (M.B.A.)", "MBA"),
                 (r"master|^m\.?s|^m\.?a|^msc|^m\.?eng", "Master's Degree", "Master's"),
                 (r"bachelor|^b\.?s|^b\.?a|^bsc|^b\.?eng|^b\.?comm?", "Bachelor's Degree", "Bachelor's"),
                 (r"associate", "Associate's Degree", "Associate's")]


def _education(f: Field, profile: config.Profile) -> dict | None:
    """The education entry a field belongs to ("school--1" -> the second); None for employment fields."""
    if re.search(r"employ|company|job|work|position", f.key or "", re.I):
        return None
    m = re.search(r"--(\d+)$", f.key or "")
    entries = profile.get("education") or []
    i = int(m.group(1)) if m else 0
    return entries[i] if i < len(entries) and isinstance(entries[i], dict) else None


def _edu_value(name: str, f: Field, profile: config.Profile):
    e = _education(f, profile)
    if e is None:
        return None
    if name == "edu_school":
        return e.get("school")
    if name == "edu_field":
        return e.get("field")
    if name == "edu_degree":
        raw = str(e.get("degree") or "")
        for pattern, long, short in DEGREE_LEVELS:
            if re.search(pattern, raw, re.I):
                if not f.options:
                    return long
                return next((o for o in (match_option(c, f.options) for c in (long, short, raw)) if o), None)
        return raw or None
    if name == "edu_date":
        label = f.label.lower()
        date = str(e.get("start" if label.startswith("start") else "end") or "")
        m = re.match(r"(\d{4})(?:-(\d{1,2}))?", date)
        if not m:
            return None
        if label.endswith("year"):
            return m.group(1)
        return MONTHS[int(m.group(2)) - 1] if m.group(2) and 1 <= int(m.group(2)) <= 12 else None
    return None


def _computed(name: str, f: Field, profile: config.Profile, job_location: str, resume_path: str | None):
    g = profile.get
    if name.startswith("edu_"):
        return _edu_value(name, f, profile)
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
        return g("availability.earliest_start") or None
    if name == "notice":
        return g("availability.notice_period") or None
    if name == "relocate":
        r = g("availability.relocate")
        return None if r is None or not f.options else bool(r)
    if name in ("work_auth", "sponsorship"):
        if not f.options:
            return None                              # only yes/no style questions; never free text
        entry = _work_entry(f.label, job_location, profile)
        if entry is None:
            return None
        authorized, needs = bool(entry.get("authorized")), bool(entry.get("needs_sponsorship"))
        if name == "work_auth":
            # "authorized to work ... without sponsorship" asks both things at once
            return (authorized and not needs) if re.search(r"sponsor", f.label, re.I) else authorized
        return needs
    return None


def _from_profile(f: Field, profile, job_location, resume_path):
    if OTHER_PERSON.search(f.label):
        return None
    label = f.label.strip().lower()
    for rule in FIELD_MAP:
        if re.search(rule["match"], label):
            v = rule["value"]
            raw = _computed(v[1:], f, profile, job_location, resume_path) if v.startswith("=") else profile.get(v)
            return raw if raw not in ("", None) else None
    return None


def _from_bank(f: Field, answers: list, company: str, job_id):
    q = config.normalize_question(f.label)
    own = scope_for(f, company, job_id)
    allowed = {own} if own.startswith("job:") else \
        {own, f"job:{job_id}"} if own.startswith("company:") else \
        {"global", f"company:{pipeline.norm_company(company)}", f"job:{job_id}"}
    rank = lambda a: 0 if a.scope.startswith("job:") else 1 if a.scope.startswith("company:") else 2
    hits = sorted((a for a in answers if a.q == q and a.scope in allowed), key=rank)
    if f.options:   # the same question saved in different wordings ("He/him/his", "He/him"): use one on offer
        for a in hits:
            if match_option(str(a.answer), f.options) is not None:
                return a
    return hits[0] if hits else None


def _eeo_fallback(f: Field, profile: config.Profile) -> str | None:
    """`eeo_if_no_decline` in the profile: per topic, the option texts the user accepts, in order."""
    label = f.label.lower()
    topic = ("orientation" if "orientation" in label else
             "hispanic" if ("hispanic" in label or "latin" in label) else
             "gender" if "gender" in label else
             "race" if ("race" in label or "ethnic" in label) else
             "veteran" if "veteran" in label else
             "disability" if "disabilit" in label else None)
    for candidate in (profile.get(f"eeo_if_no_decline.{topic}") or []) if topic else []:
        hit = match_option(str(candidate), f.options)
        if hit is not None:
            return hit
    return None


def resolve(fields: list[Field], profile: config.Profile, answers: list, job_location: str = "",
            company: str = "", resume_path: str | None = None, job_id: int | None = None) -> Resolution:
    out = Resolution()
    for f in fields:
        kind = classify(f)
        if kind in ("consent", "secret"):
            out.unresolved.append(f)
            continue
        value, source = None, None
        if kind == "eeo":
            key = next((k for k in ("gender", "race", "hispanic", "latin", "veteran", "disabilit")
                        if k in f.label.lower()), None)
            key = {"disabilit": "disability", "hispanic": "race", "latin": "race"}.get(key, key)
            pref = profile.get(f"eeo.{key}", "decline") if key else "decline"
            if str(pref).lower() == "decline":
                value = next((o for o in f.options if DECLINE.search(o)), None)
                if value is None:             # no way to decline: the user's own fallback answers, if any
                    value = _eeo_fallback(f, profile)
            else:
                value = match_option(pref, f.options)
            source = "eeo"
            if value is None:
                hit = _from_bank(f, answers, company, job_id)
                if hit is not None:
                    value, source = match_option(hit.answer, f.options) if f.options else hit.answer, "answers"
        else:
            raw = _from_profile(f, profile, job_location, resume_path)
            if raw is not None:
                value, source = (raw if f.type == "file" else
                                 match_option(raw, f.options) if f.options else
                                 ("Yes" if raw is True else "No" if raw is False else raw)), "profile"
            if value is None:
                hit = _from_bank(f, answers, company, job_id)
                if hit is not None:
                    value = match_option(hit.answer, f.options) if f.options else hit.answer
                    source, kind = "answers", hit.kind if hit.kind in ("factual", "freetext") else kind
        if value is None:
            out.unresolved.append(f)
        else:
            out.resolved[f.key] = Value(value=value, source=source, kind=kind, review=kind == "freetext")
    return out
