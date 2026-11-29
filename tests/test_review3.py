"""Tests for Phase 3 review findings: no false facts, no passwords, no false 'applied'."""
import json

import pytest

from jobflow import config
from jobflow.forms import resolver
from jobflow.forms.schema import Field
from tests.test_forms import PROFILE, F

SPONSORED = config.Profile({**PROFILE.data, "work_auth": [{"country": "US", "authorized": True,
                                                          "needs_sponsorship": True}]})


def res(fields, profile=PROFILE, answers=(), location="Chicago, IL", company="Acme", job_id=1):
    return resolver.resolve(fields, profile, list(answers), job_location=location, company=company,
                            resume_path="C:/r.pdf", job_id=job_id)


def val(r, key):
    v = r.resolved.get(key)
    return None if v is None else v.value


# C1 ------------------------------------------------------------------------
def test_authorized_without_sponsorship_combines_both_facts():
    q = F("Are you legally authorized to work in the United States without visa sponsorship?", "radio",
          ["Yes", "No"])
    assert val(res([q], SPONSORED), q.key) == "No"
    assert val(res([q]), q.key) == "Yes"


def test_visa_type_text_question_is_not_answered_no():
    q = F("What type of visa do you currently hold?")
    assert val(res([q]), q.key) is None


# C2 ------------------------------------------------------------------------
@pytest.mark.parametrize("location", ["Toronto, CA", "Berlin, DE", "Bangalore, IN", "London, UK"])
def test_us_entry_does_not_answer_for_other_countries(location):
    q = F("Are you authorized to work in the country this job is located in?", "radio", ["Yes", "No"])
    assert val(res([q], location=location), q.key) is None


def test_pronoun_us_is_not_the_country():
    q = F("Please let us know if you are authorized to work in this location", "radio", ["Yes", "No"])
    assert val(res([q], location="London, UK"), q.key) is None


@pytest.mark.parametrize("location", ["Chicago, IL", "San Francisco, CA | Seattle, WA", "Remote - US",
                                      "New York, NY, United States"])
def test_us_locations_still_recognised(location):
    q = F("Do you require visa sponsorship?", "radio", ["Yes", "No"])
    assert val(res([q], location=location), q.key) == "No"


def test_work_auth_answer_for_unknown_country_is_per_job():
    q = F("Are you authorized to work in the country this job is located in?", "radio", ["Yes", "No"])
    assert resolver.scope_for(q, "Acme", job_id=7) == "job:7"
    bank = [config.Answer(q=config.normalize_question(q.label), answer="Yes", scope="job:7")]
    assert val(res([q], answers=bank, location="Berlin", job_id=7), q.key) == "Yes"
    assert val(res([q], answers=bank, location="Berlin", job_id=8), q.key) is None


# C3 ------------------------------------------------------------------------
def test_no_near_matching():
    bank = [config.Answer(q=config.normalize_question("Have you ever been employed by this company?"), answer="Yes",
                          options_seen=["Yes", "No"], scope="company:acme")]
    q = F("Have you ever been referred by this company?", "radio", ["Yes", "No"])
    assert val(res([q], answers=bank), q.key) is None


# C4 ------------------------------------------------------------------------
def test_password_field_is_never_resolved_or_saved(tmp_path, monkeypatch, capsys):
    q = F("Password")
    assert resolver.classify(q) == "secret"
    bank = [config.Answer(q="password", answer="hunter2")]
    assert val(res([q], answers=bank), q.key) is None
    from jobflow.cli import main
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    f = tmp_path / "a.json"
    f.write_text(json.dumps([{"q": "Create a password", "answer": "x"}]), encoding="utf-8")
    capsys.readouterr()
    assert main(["answer", "add", "--from-json", str(f), "--json"]) == 1
    assert "password" in capsys.readouterr().out.lower()


def test_scanner_skips_password_inputs(browser):
    from jobflow.forms.scan import scan_page
    page = browser.new_page()
    page.set_content('<label for="p">Password</label><input id="p" type="password"><label for="e">Email</label>'
                     '<input id="e" type="email">')
    fields = scan_page(page)
    page.close()
    assert [f.label for f in fields] == ["Email"]


# I5 ------------------------------------------------------------------------
@pytest.mark.parametrize("answer,options,expected", [
    ("No", ["Yes", "No, but I will require sponsorship in the future", "N/A"], None),
    (True, ["Yes - I am a citizen", "No"], None),
    ("Yes", ["Yes.", "No."], "Yes."),
    ("No", ["Yes", "No"], "No"),
])
def test_match_option_is_exact_up_to_punctuation(answer, options, expected):
    assert resolver.match_option(answer, options) == expected


# I6 ------------------------------------------------------------------------
def test_eeo_answer_from_bank_is_used():
    q = F("Gender", "select", ["Female", "Male", "Non-binary"])
    p = config.Profile({**PROFILE.data, "eeo": {"gender": "Woman"}})
    bank = [config.Answer(q="gender", answer="Female", kind="eeo", options_seen=["Female", "Male", "Non-binary"])]
    assert val(res([q], profile=p, answers=bank), q.key) == "Female"


# I7 ------------------------------------------------------------------------
@pytest.mark.parametrize("label", ["Have you previously worked for us?", "Were you referred by an employee?",
                                   "Do you know anyone who works here?",
                                   "Have you ever been employed by Stripe or a Stripe affiliate?"])
def test_company_relative_questions_are_company_scoped(label):
    q = F(label, "radio", ["Yes", "No"])
    assert resolver.scope_for(q, "Acme Inc", job_id=1) == "company:acme"
    glob = [config.Answer(q=config.normalize_question(label), answer="Yes", scope="global")]
    assert val(res([q], answers=glob, company="Beta"), q.key) is None


# I8 ------------------------------------------------------------------------
@pytest.mark.parametrize("label", ["How did you hear about us?", "What is your current salary?",
                                   "What are your salary requirements for this role?", "What is your notice period?"])
def test_fact_questions_in_text_boxes_are_not_drafted(label):
    assert resolver.classify(F(label, "textarea")) == "factual"


# I9 ------------------------------------------------------------------------
@pytest.mark.parametrize("label", ["I have read and understand the Candidate Privacy Statement",
                                   "I confirm the information above is accurate",
                                   "I accept the processing of my personal data (GDPR)",
                                   "By checking this box I give permission to retain my data"])
def test_consent_wording(label):
    assert resolver.classify(F(label, "checkbox", [label])) == "consent"


def test_any_single_checkbox_is_left_to_the_user():
    q = F("Subscribe to job alerts", "checkbox", ["Subscribe to job alerts"])
    assert resolver.classify(q) == "consent"


# M16 -----------------------------------------------------------------------
@pytest.mark.parametrize("label", ["Email of the employee who referred you", "Phone extension",
                                   "Referrer LinkedIn URL"])
def test_other_peoples_contact_fields_not_filled_with_users(label):
    assert val(res([F(label)]), label) is None


def test_notice_period_is_not_start_date():
    p = config.Profile({**PROFILE.data, "availability": {"notice_period": "2 weeks", "earliest_start": "2027-01-04"}})
    r = res([F("Notice period"), F("Earliest start date")], profile=p)
    assert val(r, "Notice period") == "2 weeks" and val(r, "Earliest start date") == "2027-01-04"


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        yield b
        b.close()


# I14 -----------------------------------------------------------------------
def test_one_fieldset_form_keeps_questions_apart(browser):
    from jobflow.forms.scan import scan_page
    html = """<form><fieldset><legend>Application</legend>
      <p>Over 18?</p><label><input type="radio" name="adult" value="y">Yes</label>
        <label><input type="radio" name="adult" value="n">No</label>
      <p>Relocate?</p><label><input type="radio" name="reloc" value="y">Yes</label>
        <label><input type="radio" name="reloc" value="n">No</label>
      <input name="email" placeholder="Work email"><input name="email" placeholder="Personal email">
    </fieldset></form>"""
    page = browser.new_page()
    page.set_content(html)
    fields = scan_page(page)
    page.close()
    radios = [f for f in fields if f.type == "radio"]
    assert len(radios) == 2 and all(f.options == ["Yes", "No"] for f in radios)
    texts = [f for f in fields if f.type == "text"]
    assert [f.label for f in texts] == ["Work email", "Personal email"]
    assert len({f.key for f in texts}) == 2 and len({f.selector for f in texts}) == 2
