"""Linking a tab's application to the right job (R48): which site a URL belongs to, a posting skipped while automatic
reading is off or paused, and a top-frame navigation to another site. Each linking test asserts what the NEXT form in
the tab links to, through the real background script with a fake helper, frames and panel."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.ext.test_session import FAKE_BACKGROUND_CHROME, PANEL, SAY, STARTED, bg, fld, form, on_form, plan, fill_item

PAGE = {"kind": "page", "text": "Backend Developer at Acme", "jsonld": [], "hint": None}
OTHER = {"job_id": 43, "title": "Platform Engineer", "company": "Beta", "status": "applying"}


# ---- which site a URL belongs to (R48 c)

@pytest.mark.parametrize("url, site", [
    ("https://jobs.acme.com/p/1", "acme.com"),
    ("https://careers.acme.co.uk/apply", "acme.co.uk"),
    ("https://www.beta.com.au/jobs", "beta.com.au"),
    ("https://jobs.gamma.gc.ca/x", "gamma.gc.ca"),
    ("https://boards.greenhouse.io/acme/jobs/1", "boards.greenhouse.io/acme"),
    ("https://job-boards.greenhouse.io/Acme/jobs/1", "job-boards.greenhouse.io/acme"),
    ("https://boards.greenhouse.io/embed/job_app?for=beta&token=1", "boards.greenhouse.io/beta"),
    ("https://jobs.lever.co/acme/1234/apply", "jobs.lever.co/acme"),
    ("https://jobs.ashbyhq.com/acme/1/application", "jobs.ashbyhq.com/acme"),
    ("https://apply.workable.com/acme/j/1/", "apply.workable.com/acme"),
    ("https://jobs.smartrecruiters.com/Acme/1", "jobs.smartrecruiters.com/acme"),
    ("https://jobs.jobvite.com/acme/job/1", "jobs.jobvite.com/acme"),
    ("https://acme.wd3.myworkdayjobs.com/en-US/careers/job/1", "acme.wd3.myworkdayjobs.com"),
    ("https://careers-acme.icims.com/jobs/1/job", "careers-acme.icims.com"),
    ("http://localhost:8000/apply", "localhost"),
    ("not a url", ""),
])
def test_site_of(page_for, url, site):
    assert page_for("plain_article.html").evaluate("(u) => __jc.siteId.siteOf(u)", url) == site


@pytest.mark.parametrize("before, after, relinks", [
    ("https://boards.greenhouse.io/acme/jobs/1", "https://boards.greenhouse.io/beta/jobs/2", True),   # two companies
    ("https://boards.greenhouse.io/acme/jobs/1", "https://boards.greenhouse.io/acme/jobs/1/confirm", False),
    ("https://careers.acme.co.uk/apply", "https://jobs.beta.co.uk/apply", True),
    ("https://acme.wd3.myworkdayjobs.com/a", "https://beta.wd5.myworkdayjobs.com/a", True),
    ("https://jobs.lever.co/acme/1/apply", "https://jobs.lever.co/acme/1/thanks", False),
])
def test_a_top_frame_navigation_on_a_shared_host_relinks_only_for_another_company(page_for, before, after, relinks):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": plan(fill_item("0:0"))}})
    on_form(p, 7, 0, form(0, [fld("0:0")]) | {"url": before})
    assert p.evaluate("window.__apps.job(7).job_id") == 42
    p.evaluate("(u) => window.__apps.dropFrames(7, 0, u)", after)
    assert (p.evaluate("window.__apps.job(7)") is None) == relinks
