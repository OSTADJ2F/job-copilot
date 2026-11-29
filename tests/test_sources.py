import json
from pathlib import Path

import pytest

from jobflow.sources import ashby, base, greenhouse, lever

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_greenhouse_parses_fixture():
    jobs = greenhouse.GreenhouseSource("Anthropic", "anthropic").parse(load("greenhouse_jobs.json"))
    assert len(jobs) == 3
    j = jobs[0]
    assert (j.source, j.ats, j.company) == ("greenhouse:anthropic", "greenhouse", "Anthropic")
    assert j.title == "3P Revenue Accounting & Reporting"
    assert j.location == "San Francisco, CA | Seattle, WA"
    assert j.remote == "onsite"
    assert j.ats_job_id == "5456619008"
    assert j.apply_url == "https://job-boards.greenhouse.io/anthropic/jobs/5456619008"
    assert j.posted_at == "2026-10-19"
    assert "About Anthropic" in j.description and "<" not in j.description and "&lt;" not in j.description


def test_lever_parses_fixture():
    jobs = lever.LeverSource("Palantir", "palantir").parse(load("lever_postings.json"))
    assert len(jobs) == 3
    j = jobs[0]
    assert j.title == "Administrative Business Partner"
    assert j.location == "Singapore, Singapore"
    assert j.remote == "hybrid"
    assert j.apply_url.endswith("/apply")
    assert j.ats_job_id == "6ed76ce8-4156-4b60-b120-403538bd66cd"
    assert j.posted_at == "2026-08-11"
    assert "The Role" in j.description and "<div>" not in j.description


def test_ashby_parses_fixture_with_salary():
    jobs = ashby.AshbySource("Ramp", "ramp").parse(load("ashby_board.json"))
    assert len(jobs) == 3
    j = jobs[0]
    assert j.title == "Software Engineer, Security, Cloud"
    assert j.location == "New York, NY (HQ)"
    assert j.remote == "hybrid"
    assert (j.salary_min, j.salary_max) == (211400, 290600)
    assert j.apply_url.endswith("/application")
    assert j.posted_at == "2026-04-07"


def test_ashby_skips_unlisted_jobs():
    data = load("ashby_board.json")
    data["jobs"][0]["isListed"] = False
    assert len(ashby.AshbySource("Ramp", "ramp").parse(data)) == 2


@pytest.mark.parametrize("text,expected", [
    ("$211.4K – $290.6K • Offers Equity", (211400, 290600)),
    ("The annual salary is $120,000—$150,000 USD", (120000, 150000)),
    ("€60k - €75k", (60000, 75000)),
    ("Competitive pay", (None, None)),
    ("$25 - $30 per hour", (None, None)),
])
def test_parse_salary(text, expected):
    assert base.parse_salary(text) == expected


def test_html_to_text_keeps_structure():
    html = "<h2>About</h2><p>We build&nbsp;things.</p><ul><li>One</li><li>Two</li></ul>"
    assert base.html_to_text(html) == "About\n\nWe build things.\n\n- One\n- Two"


def test_html_to_text_handles_double_escaped_html():
    assert base.html_to_text("&lt;p&gt;Hi &amp;amp; bye&lt;/p&gt;") == "Hi & bye"
