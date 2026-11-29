"""Open an application page, fill it from the packet, and wait for the user to submit.

This module never clicks a submit button, never ticks a consent box, never handles a CAPTCHA.
It detects the confirmation page after the user submits, then logs the application."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

from . import config, db, pipeline
from .commands import job_dir

GREEN, AMBER, RED = "#16a34a", "#f59e0b", "#dc2626"
CONFIRM_TEXT = re.compile(r"thank(s| you) for (applying|your application)|application (was |has been )?"
                          r"(successfully )?(submitted|received)|we.?ve received your application|"
                          r"successfully submitted", re.I)
CONFIRM_URL = re.compile(r"/(thanks|thank-you|thank_you|confirmation|submitted|application-submitted)(/|\?|$)", re.I)
CLOSED_TEXT = re.compile(r"no longer accepting applications|(this|the) (job|position|posting|role|opening|vacancy) "
                         r"(is|has been) (no longer (available|open|accepting)|closed|filled|removed)|"
                         r"position has been filled|job (is )?not found|page not found", re.I)
APPLIED_LIKE = ("applied", "interview", "rejected", "offer", "ghosted")
BANNER = ("jobflow filled this form. Green = filled, amber = drafted text to read, red = left for you "
          "(consent boxes, anything it could not fill). Review, then click Submit yourself. "
          "Close the tab to skip this job.")


@dataclass
class FillResult:
    status: str                       # applied | abandoned | timeout | closed | no_form | duplicate | error
    unfilled: list = field(default_factory=list)
    message: str = ""


def _mark(loc, color: str) -> None:
    try:
        loc.evaluate("(e, c) => { const t = ['radio','checkbox','file'].includes(e.type) || "
                     "e.getAttribute('role') === 'combobox' ? (e.closest('label, li, .select-shell, "
                     "[class*=select__control], div') || e) : e; t.style.outline = '3px solid ' + c; "
                     "t.style.outlineOffset = '2px'; }", color)
    except Exception:
        pass


def _locate(page, f: dict):
    if f.get("selector"):
        try:
            loc = page.locator(f["selector"])
            # a valid selector that matches nothing means the field is not on this page; guessing by
            # label could type into an unrelated box (a newsletter "Email"), so stop here
            return loc if loc.count() else None
        except Exception:
            pass   # selector the page rejects: find the field by its label instead
    if f.get("label"):
        loc = page.get_by_label(f["label"], exact=True)
        if loc.count() == 1 or (f.get("type") in ("radio", "checkbox") and loc.count()):
            return loc
    return None


def _label_of(el) -> str:
    return " ".join((el.evaluate("e => (e.labels && e.labels[0] ? e.labels[0].innerText : e.value) || ''")
                     or "").split())


def _tick(el) -> None:
    """Check a radio/checkbox, including styled ones whose real input is hidden."""
    try:
        el.check(force=True, timeout=3000)
    except Exception:
        el.evaluate("e => { if (!e.checked) e.click(); }")
    if not el.is_checked():
        raise ValueError("could not tick the box")


def _options(page, box):
    ctl = box.get_attribute("aria-controls")
    return page.locator(f"[id='{ctl}'] [role=option]") if ctl else page.locator("[role=option]:visible")


def _choose(page, box, value: str) -> None:
    """Pick `value` in a custom dropdown; for search-style ones, type it first."""
    box.click()
    page.wait_for_timeout(300)
    exact = re.compile(rf"^\s*{re.escape(value)}\s*$", re.I)
    match = _options(page, box).filter(has_text=exact)
    if not match.count():
        box.fill(value)
        page.wait_for_timeout(1200)
        match = _options(page, box).filter(has_text=exact)
        if not match.count():
            match = _options(page, box).filter(has_text=re.compile(rf"^\s*{re.escape(value)}", re.I))
            if match.count() != 1:
                raise ValueError(f"option '{value}' not offered")
    match.first.click()


def _set(page, loc, f: dict) -> None:
    t, v = f["type"], f["value"]
    first = loc.first
    if t in ("text", "textarea"):
        first.fill(str(v))
        first.evaluate("e => e.blur()")
        page.wait_for_timeout(150)
        if first.input_value().strip() != str(v).strip():
            raise ValueError("the page did not keep the value")
    elif t in ("select", "multiselect"):
        first.select_option(label=v if isinstance(v, list) else str(v))
    elif t == "combobox":
        for one in (v if isinstance(v, list) else [v]):
            _choose(page, first, str(one))
    elif t in ("radio", "checkbox"):
        wanted = v if isinstance(v, list) else [v]
        boolean = t == "checkbox" and len(f.get("options") or []) <= 1
        if boolean:
            if v in (True, "Yes", "yes", "true"):
                _tick(first)
            return
        hit = False
        for i in range(loc.count()):
            el = loc.nth(i)
            if _label_of(el) in wanted:
                _tick(el)
                hit = True
        if not hit:
            raise ValueError(f"no choice matching {wanted}")
    elif t == "file":
        first.set_input_files(str(v))
    else:
        raise ValueError(f"unknown field type {t}")


def fill_packet(page, packet: dict) -> list[str]:
    """Fill every field that has a value. Returns labels left for the user."""
    unfilled = []
    for f in packet["fields"]:
        loc = _locate(page, f)
        if f.get("value") in (None, "", []) or f.get("kind") == "consent":
            if loc is not None:
                _mark(loc.first, RED)
            if f.get("required"):
                unfilled.append(f["label"])        # required and left for the user
            continue
        if loc is None:
            unfilled.append(f["label"])
            continue
        try:
            _set(page, loc, f)
            _mark(loc.first, AMBER if f.get("review") else GREEN)
        except Exception:
            unfilled.append(f["label"])
            _mark(loc.first, RED)
    return unfilled


def _banner(page) -> None:
    try:
        page.evaluate("(t) => { const d = document.createElement('div'); d.textContent = t; d.id = 'jobflow-banner';"
                      " d.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;padding:10px 16px;"
                      "background:#111827;color:#fff;font:14px/1.4 system-ui,sans-serif';"
                      " document.body.appendChild(d); }", BANNER)
    except Exception:
        pass


def _body_text(page) -> str:
    try:
        return page.inner_text("body", timeout=3000)
    except Exception:
        return ""


def form_present(page, packet: dict) -> bool:
    """Whether any of the packet's fields can be found on the page (True when it has no selectors)."""
    sels = [f["selector"] for f in packet["fields"] if f.get("selector")]
    if not sels:
        return True
    for s in sels:
        try:
            if page.locator(s).count():
                return True
        except Exception:
            continue
    return False


def _host(url: str) -> str:
    return pipeline.norm_url(url).split("/", 1)[0]


def _confirmed(page, start_url: str, text_before: bool, packet: dict) -> bool:
    """Submitted = the form is gone AND (new confirmation text, or a thanks/confirmation URL on the same
    site). Clicking a link elsewhere ("Success stories") or text already on the page does not count."""
    if form_present(page, packet):
        return False
    url = page.url
    moved = pipeline.norm_url(url) != pipeline.norm_url(start_url)
    if moved and _host(url) == _host(start_url) and CONFIRM_URL.search(url):
        return True
    return bool(CONFIRM_TEXT.search(_body_text(page))) and (moved or not text_before)


def wait_for_outcome(page, start_url: str, text_before: bool, timeout_s: float, packet: dict | None = None) -> str:
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if page.is_closed():
            return "abandoned"
        try:
            if _confirmed(page, start_url, text_before, packet or {"fields": []}):
                return "applied"
            page.wait_for_timeout(700)
        except Exception:
            if page.is_closed():
                return "abandoned"
            time.sleep(0.7)
    return "timeout"


def applied_twin(conn, job) -> db.sqlite3.Row | None:
    """Another row for the same company and role that was already applied to."""
    for r in conn.execute("SELECT * FROM jobs WHERE id<>? AND status IN (%s)" % ",".join("?" * len(APPLIED_LIKE)),
                          (job["id"], *APPLIED_LIKE)):
        if pipeline.norm_company(r["company"]) == pipeline.norm_company(job["company"]) and \
                pipeline.norm_title(r["title"]) == pipeline.norm_title(job["title"]):
            return r
    return None


def _bank_drafts(packet: dict, company: str) -> None:
    drafts = [f for f in packet["fields"] if f.get("source") == "draft" and f.get("value")]
    if not drafts:
        return
    path = config.data_dir() / "answers.yaml"
    bank = config.load_answers(path)
    scope = f"company:{pipeline.norm_company(company)}"
    for f in drafts:
        q = config.normalize_question(f["label"])
        bank = [b for b in bank if not (b.q == q and b.scope == scope)]
        bank.append(config.Answer(q=q, answer=f["value"], kind="freetext", scope=scope, source="model-approved"))
    config.save_answers(path, bank)


def apply_url_for(job) -> str:
    """Greenhouse jobs often link to the company's own careers site, which wraps the form in a frame;
    Greenhouse's hosted form page always has the form itself."""
    if job["ats"] == "greenhouse" and job["ats_job_id"]:
        from .sources import registry
        slug = (job["source"] or "").partition(":")[2] or (registry.detect_ats(job["url"]) or ("", ""))[1]
        if slug:
            return f"https://job-boards.greenhouse.io/embed/job_app?for={slug}&token={job['ats_job_id']}"
    return job["apply_url"] or job["url"]


def check_packet(job, packet: dict) -> str | None:
    """The packet must match what the resolver gives now: drafts only on open questions, every other
    value exactly the profile/answers value. Returns a problem, or None."""
    from .apply_cmds import _resolve
    from .forms import resolver, schema
    d = job_dir(job["id"], job["company"], job["title"])
    if not (d / "form.json").exists():
        return "no form.json next to the packet"
    fields = {f.key: f for f in schema.load(d / "form.json")}
    res, _ = _resolve(job, list(fields.values()))
    for row in packet["fields"]:
        f = fields.get(row["key"])
        if f is None:
            return f"field '{row['label']}' is not on the form"
        if row.get("source") == "draft":
            if resolver.classify(f) != "freetext":
                return f"'{row['label']}' is a fact, not a draft"
        elif row.get("value") not in (None, "", []):
            r = res.resolved.get(row["key"])
            if r is None or r.value != row["value"]:
                return f"'{row['label']}' does not match the profile or saved answers"
    return None


def run_fill(conn, job_id: int, new_page, on_ready=None, timeout_s: float = 900) -> FillResult:
    """`new_page()` returns a fresh Playwright page. `on_ready(page)` runs after filling (tests use it
    to play the user's part); in real use the user reviews and submits in the visible browser."""
    job = db.get_job(conn, job_id)
    if job["status"] not in ("prepared", "approved"):
        return FillResult("duplicate", message=f"#{job_id} is already {job['status']}")
    twin = applied_twin(conn, job)
    if twin is not None:
        return FillResult("duplicate", message=f"already applied as #{twin['id']} ({twin['status']})")
    d = job_dir(job["id"], job["company"], job["title"])
    if not (d / "packet.json").exists():
        return FillResult("error", message=f"no packet for #{job_id}; run /job-prepare first")
    packet = json.loads((d / "packet.json").read_text(encoding="utf-8"))
    problem = check_packet(job, packet)
    if problem:
        return FillResult("error", message=f"packet was changed outside jobflow ({problem}); run /job-prepare again")
    url = apply_url_for(job) or packet["apply_url"]
    page = new_page()
    resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    has_form = form_present(page, packet)
    gone_text = not has_form and CLOSED_TEXT.search(_body_text(page)[:3000])
    if (resp is not None and resp.status in (404, 410)) or gone_text:
        db.set_status(conn, job_id, "closed", reason="posting gone when opened to apply")
        page.close()
        return FillResult("closed", message="posting is no longer available")
    if not has_form:
        page.close()
        return FillResult("no_form", message="the form is not on this page (posting moved or closed?); "
                                             "check it yourself or use the assisted path")
    start_url = page.url
    text_before = bool(CONFIRM_TEXT.search(_body_text(page)))
    unfilled = fill_packet(page, packet)
    _banner(page)
    if on_ready is not None:
        on_ready(page)
    outcome = wait_for_outcome(page, start_url, text_before, timeout_s, packet)
    if outcome != "applied":
        if outcome == "timeout" and not page.is_closed():
            page.close()
        return FillResult(outcome, unfilled)
    shot = d / "confirmation.png"
    try:
        page.screenshot(path=str(shot), full_page=True)
    except Exception:
        shot = None
    db.set_status(conn, job_id, "applied")
    rel = str(shot.relative_to(config.home())).replace("\\", "/") if shot else None
    conn.execute("UPDATE applications SET confirmation_path=? WHERE job_id=?", (rel, job_id))
    _bank_drafts(packet, job["company"])
    return FillResult("applied", unfilled)
