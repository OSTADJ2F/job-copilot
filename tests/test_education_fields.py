"""Greenhouse's hosted form shows fields its API leaves out (phone country, city, education)."""
import pytest

from jobflow import config
from jobflow.forms import greenhouse, resolver
from jobflow.forms.schema import Field

PROFILE = config.Profile({
    "identity": {"first_name": "Amir", "last_name": "T", "email": "a@x.test", "city": "Halifax",
                 "region": "Nova Scotia", "country": "Canada"},
    "education": [{"school": "Dalhousie University", "degree": "Bachelor of Science (BS)",
                   "field": "Computer Science", "start": "2021-01", "end": "2025-10"}],
    "availability": {"earliest_start": "Immediately"},
})


def F(label, key, type="combobox", options=()):
    return Field(key=key, label=label, type=type, required=True, options=list(options), selector=f"#{key}")


def values(fields):
    r = resolver.resolve(fields, PROFILE, [], job_location="Remote Canada", company="Acme")
    return {k: v.value for k, v in r.resolved.items()}


def test_greenhouse_hosted_form_extras_resolve_from_profile():
    got = values([F("Country", "country"), F("Location (City)", "candidate-location"),
                  F("School", "school--0"), F("Degree", "degree--0"), F("Discipline", "discipline--0"),
                  F("Start date month", "start-month--0"), F("Start date year", "start-year--0", "text"),
                  F("End date year", "end-year--0", "text"), F("End date month", "end-month--0")])
    assert got == {"country": "Canada", "candidate-location": "Halifax, Nova Scotia, Canada",
                   "school--0": "Dalhousie University", "degree--0": "Bachelor's Degree",
                   "discipline--0": "Computer Science", "start-month--0": "January",
                   "start-year--0": "2021", "end-year--0": "2025", "end-month--0": "October"}


def test_availability_start_date_is_not_an_education_date():
    assert values([F("Start date", "start", "text")]) == {"start": "Immediately"}
    assert values([F("Earliest start date", "q1", "text")]) == {"q1": "Immediately"}


def test_employment_dates_are_not_filled_with_education_dates():
    assert values([F("Start date month", "employment-start-month--0"),
                   F("Start date year", "employment-start-year--0", "text")]) == {}


def test_degree_level_matches_listed_options():
    opts = ["Associate's Degree", "Bachelor's Degree", "Master's Degree", "Other"]
    assert values([F("Degree", "degree", "select", opts)]) == {"degree": "Bachelor's Degree"}
    assert values([F("Highest level of education", "edu", "select", ["High school", "Bachelor's", "Master's"])]) \
        == {"edu": "Bachelor's"}


def test_merge_adds_page_only_fields_and_drops_api_fields_not_on_page():
    api = [F("First Name", "first_name", "text"), F("Location", "location", "text")]
    page = [F("First Name", "first_name", "text"), F("Country", "country"), F("School", "school--0")]
    merged = greenhouse.merge_page_fields(api, page, absent={"#location"})
    assert [f.key for f in merged] == ["first_name", "country", "school--0"]


LAZY_COMBO = """<html><body><form>
<label for="hispanic_ethnicity">Are you Hispanic/Latino?</label>
<input id="hispanic_ethnicity" role="combobox" aria-controls="lb-h">
<div id="lb-h" role="listbox"></div>
<label for="school--0">School</label>
<input id="school--0" role="combobox" aria-controls="lb-s">
<div id="lb-s" role="listbox"></div>
<script>
for (const [id, lb, opts] of [["hispanic_ethnicity", "lb-h", ["Yes", "No", "Decline To Self Identify"]],
                              ["school--0", "lb-s", ["Acadia University", "Dalhousie University"]]]) {
  const box = document.getElementById(id), list = document.getElementById(lb);
  box.addEventListener("click", () => { list.innerHTML = opts.map(o => `<div role="option">${o}</div>`).join(""); });
  box.addEventListener("keydown", e => { if (e.key === "Escape") list.innerHTML = ""; });
}
</script></form></body></html>"""


def test_eeo_dropdown_options_are_read_from_the_page():
    from playwright.sync_api import sync_playwright
    from jobflow.forms.scan import read_eeo_options, scan_page
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        page = b.new_page()
        page.set_content(LAZY_COMBO)
        fields = read_eeo_options(page, scan_page(page))
        b.close()
    got = {f.key: f.options for f in fields}
    assert got["hispanic_ethnicity"] == ["Yes", "No", "Decline To Self Identify"]
    assert got["school--0"] == []            # search lists are not read: a partial list would block matching
    hisp = next(f for f in fields if f.key == "hispanic_ethnicity")
    r = resolver.resolve([hisp], PROFILE, [])
    assert r.resolved["hispanic_ethnicity"].value == "Decline To Self Identify"
