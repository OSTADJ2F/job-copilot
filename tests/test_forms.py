import json
from pathlib import Path

import pytest

from jobflow import config
from jobflow.forms import greenhouse, resolver
from jobflow.forms.schema import Field

FIX = Path(__file__).parent / "fixtures" / "forms"


# ---- Task 10: reading forms ---------------------------------------------

def test_greenhouse_api_fields():
    fields = greenhouse.fields_from_api(json.loads((FIX / "greenhouse_questions.json").read_text(encoding="utf-8")))
    by = {f.key: f for f in fields}
    assert by["first_name"].type == "text" and by["first_name"].selector == "#first_name" and by["first_name"].required
    assert by["resume"].type == "file"
    assert "resume_text" not in by
    spons = next(f for f in fields if f.label.startswith("Do you require visa sponsorship"))
    assert spons.type == "combobox" and spons.options == ["Yes", "No"]
    assert by["veteran_status"].options[0] == "I don't wish to answer"


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        yield b
        b.close()


def scan_fixture(browser, name):
    from jobflow.forms.scan import scan_page
    page = browser.new_page()
    page.set_content((FIX / name).read_text(encoding="utf-8"), wait_until="domcontentloaded")
    try:
        return scan_page(page)
    finally:
        page.close()


def test_scan_lever_form(browser):
    fields = scan_fixture(browser, "lever_apply.html")
    by = {f.label: f for f in fields}
    assert by["Full name"].type == "text" and by["Full name"].required
    assert by["Resume/CV"].type == "file" and by["Resume/CV"].required
    assert by["LinkedIn URL"].selector == 'input[name="urls[LinkedIn]"]'
    spons = next(f for f in fields if f.label.startswith("Will you now or in the future require sponsorship"))
    assert spons.type == "radio" and spons.options == ["Yes", "No"] and spons.required
    heard = next(f for f in fields if f.label.startswith("Please tell us how you heard"))
    assert heard.type == "select" and "BuiltIn" in heard.options
    assert not any("captcha" in (f.key or "").lower() for f in fields)


def test_scan_ashby_form(browser):
    fields = scan_fixture(browser, "ashby_apply.html")
    by = {f.label: f for f in fields}
    assert by["Legal Name"].selector == "#_systemfield_name" and by["Legal Name"].required
    assert by["Resume"].type == "file"
    yes_no = next(f for f in fields if f.label.startswith("Do you have a minimum of 7 years"))
    assert yes_no.type == "checkbox" and len(yes_no.options) == 1


# ---- Task 11: resolving values ------------------------------------------

PROFILE = config.Profile({
    "identity": {"first_name": "Sam", "last_name": "Rivera", "email": "sam@example.test", "phone": "+1 555 0100",
                 "city": "Chicago", "region": "IL", "country": "US"},
    "links": {"linkedin": "https://linkedin.com/in/sam", "github": "https://github.com/sam", "portfolio": ""},
    "work_auth": [{"country": "US", "authorized": True, "needs_sponsorship": False}],
    "experience": [{"company": "Shopco", "title": "Software Engineer", "end": "present"}],
    "compensation": {"minimum": 140000, "target": 175000, "currency": "USD"},
    "availability": {"notice_period": "2 weeks", "earliest_start": "", "relocate": False},
    "eeo": {"gender": "decline", "race": "decline", "veteran": "decline", "disability": "decline"},
    "resumes": {"default": "resumes/resume.pdf"},
})


def F(label, type="text", options=(), key=None, required=False):
    return Field(key=key or label, label=label, type=type, options=list(options), required=required)


def resolve(fields, answers=(), location="Chicago, IL", company="Acme"):
    return resolver.resolve(fields, PROFILE, list(answers), job_location=location, company=company,
                            resume_path="C:/x/resume.pdf")


def test_contact_fields_resolve_from_profile():
    r = resolve([F("First Name"), F("Last Name"), F("Email"), F("Phone"), F("Full name"), F("LinkedIn URL"),
                 F("GitHub URL"), F("Current company"), F("Current location"), F("Resume/CV", "file")])
    v = {k: x.value for k, x in r.resolved.items()}
    assert v["First Name"] == "Sam" and v["Last Name"] == "Rivera" and v["Full name"] == "Sam Rivera"
    assert v["Email"] == "sam@example.test" and v["LinkedIn URL"] == "https://linkedin.com/in/sam"
    assert v["Current company"] == "Shopco" and v["Current location"] == "Chicago, IL, US"
    assert v["Resume/CV"] == "C:/x/resume.pdf"
    assert r.unresolved == []


def test_empty_profile_value_stays_unresolved():
    r = resolve([F("Portfolio URL")])
    assert [f.label for f in r.unresolved] == ["Portfolio URL"]


def test_sponsorship_and_authorization_from_profile_when_country_matches():
    r = resolve([F("Do you require visa sponsorship?", "combobox", ["Yes", "No"]),
                 F("Are you legally authorized to work in the United States?", "radio", ["Yes", "No"])])
    v = {k: x.value for k, x in r.resolved.items()}
    assert v["Do you require visa sponsorship?"] == "No"
    assert v["Are you legally authorized to work in the United States?"] == "Yes"


def test_authorization_for_other_country_is_not_guessed():
    q = F("Are you legally authorized to work in the country for which you are applying?", "radio", ["Yes", "No"])
    r = resolve([q], location="Singapore, Singapore")
    assert [f.label for f in r.unresolved] == [q.label]
    assert resolver.classify(q) == "factual"


def test_banked_question_resolves():
    bank = [config.Answer(q=config.normalize_question("Have you ever interviewed at Acme before?"), answer="No",
                          options_seen=["Yes", "No"], scope="company:acme")]
    r = resolve([F("Have you ever interviewed at Acme before?", "combobox", ["Yes", "No"])], bank)
    assert r.resolved["Have you ever interviewed at Acme before?"].value == "No"
    assert r.resolved["Have you ever interviewed at Acme before?"].source == "answers"


def test_near_match_with_different_options_does_not_resolve():
    bank = [config.Answer(q=config.normalize_question("Have you ever interviewed with us before?"), answer="No",
                          options_seen=["Yes", "No"])]
    r = resolve([F("Have you interviewed with us before", "select", ["Never", "Once", "More than once"])], bank)
    assert len(r.unresolved) == 1


def test_near_match_with_same_options_does_not_resolve_either():
    bank = [config.Answer(q=config.normalize_question("Have you ever interviewed with us before?"), answer="No",
                          options_seen=["Yes", "No"], scope="company:acme")]
    r = resolve([F("Have you interviewed with us before", "select", ["Yes", "No"])], bank)
    assert r.resolved == {}


def test_company_scoped_answer_only_for_that_company():
    bank = [config.Answer(q=config.normalize_question("Why Acme?"), answer="Because rockets.", kind="freetext",
                          scope="company:acme", source="model-approved")]
    assert resolve([F("Why Acme?", "textarea")], bank, company="Acme").resolved
    assert not resolve([F("Why Acme?", "textarea")], bank, company="Beta").resolved


@pytest.mark.parametrize("answer,options,expected", [
    ("Yes", ["Yes, I am authorized", "No"], None),
    ("Yes", ["Yes - full time", "Yes - part time", "No"], None),
    ("no", ["Yes", "No"], "No"),
    (True, ["Yes", "No"], "Yes"),
    ("Maybe", ["Yes", "No"], None),
])
def test_match_option(answer, options, expected):
    assert resolver.match_option(answer, options) == expected


def test_consent_is_never_resolved():
    q = F("Please read the arbitration agreement below", "combobox", ["I agree"])
    r = resolve([q])
    assert resolver.classify(q) == "consent" and r.unresolved == [q]


def test_eeo_decline_picks_decline_option():
    q = F("VeteranStatus", "combobox", ["I don't wish to answer", "I am a protected veteran", "I am not"])
    assert resolve([q]).resolved["VeteranStatus"].value == "I don't wish to answer"


def test_freetext_textarea_classified():
    assert resolver.classify(F("Why do you want to work at Palantir?", "textarea")) == "freetext"
    assert resolver.classify(F("Will you now or in the future require sponsorship?", "radio", ["Yes", "No"])) == "factual"


# ---- live-form findings ------------------------------------------------------

def test_fact_shaped_textarea_is_not_drafted():
    assert resolver.classify(F("High School Name", "textarea")) == "factual"
    assert resolver.classify(F("What have you built recently?", "textarea")) == "freetext"
    assert resolver.classify(F("Tell us about a project you are proud of", "textarea")) == "freetext"


def test_previous_title_employer_country_city_state():
    r = resolve([F("What is your current or previous job title?"), F("Who is your current or previous employer?"),
                 F("Please select the country where you currently reside.", "combobox",
                   ["Canada", "United States", "United Kingdom"]),
                 F("If located in the US, in what city and state do you reside?")])
    v = {k: x.value for k, x in r.resolved.items()}
    assert v["What is your current or previous job title?"] == "Software Engineer"
    assert v["Who is your current or previous employer?"] == "Shopco"
    assert v["Please select the country where you currently reside."] == "United States"
    assert v["If located in the US, in what city and state do you reside?"] == "Chicago, IL"


def test_checkboxes_with_own_names_group_by_question(browser):
    from jobflow.forms.scan import scan_page
    html = """<div class="_fieldEntry_1"><label class="_label_1">What is your location preference?</label>
      <label><input type="checkbox" name="a1">NYC</label><label><input type="checkbox" name="a2">SF</label>
      <label><input type="checkbox" name="a3">Remote - US</label></div>"""
    page = browser.new_page()
    page.set_content(html)
    fields = scan_page(page)
    page.close()
    assert len(fields) == 1
    assert fields[0].label == "What is your location preference?" and fields[0].options == ["NYC", "SF", "Remote - US"]


def test_greenhouse_multi_select_selector_and_type():
    data = {"questions": [{"label": "Countries you would work in", "required": True, "fields": [
        {"name": "question_48620090[]", "type": "multi_value_multi_select",
         "values": [{"label": "US", "value": 1}, {"label": "Canada", "value": 2}]}]}]}
    f = greenhouse.fields_from_api(data)[0]
    assert f.type == "combobox" and f.selector == '[id="question_48620090"]'


@pytest.mark.parametrize("opt", ["I do not want to answer", "I don't want to answer", "Decline to self-identify"])
def test_eeo_decline_variants(opt):
    q = F("Disability status", "select", ["Yes, I have a disability", "No", opt])
    assert resolve([q]).resolved["Disability status"].value == opt


def test_generic_placeholders_are_not_labels(browser):
    labels = [f.label for f in scan_fixture(browser, "lever_apply.html")]
    assert "Type your response" not in labels
    assert any(l.startswith("Preferred Name") for l in labels)
