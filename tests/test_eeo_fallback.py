"""EEO: decline when the form allows it; otherwise the user's own fallback answers, if they gave any."""
from jobflow import config
from jobflow.forms import resolver
from jobflow.forms.schema import Field

FALLBACK = {"gender": ["Male", "Man"], "race": ["Middle Eastern or North African", "Middle Eastern"],
            "hispanic": ["No"], "orientation": ["Heterosexual", "Straight"],
            "veteran": ["I am not a protected veteran", "No"], "disability": ["No"]}


def profile(fallback=FALLBACK):
    return config.Profile({"identity": {"first_name": "A", "last_name": "B", "email": "a@x.test"},
                           "eeo": {"gender": "decline", "race": "decline", "veteran": "decline",
                                   "disability": "decline"},
                           "eeo_if_no_decline": fallback})


def value(label, options, prof=None):
    f = Field(key="k", label=label, type="select", required=True, options=options, selector="#k")
    r = resolver.resolve([f], prof or profile(), [])
    return r.resolved["k"].value if "k" in r.resolved else None


def test_decline_option_still_wins():
    assert value("Gender", ["Male", "Female", "I don't wish to answer"]) == "I don't wish to answer"


def test_fallback_used_when_no_decline_option():
    assert value("Gender", ["Man", "Woman", "Non-binary"]) == "Man"
    assert value("Race / ethnicity", ["White", "Middle Eastern", "Asian"]) == "Middle Eastern"
    assert value("Are you Hispanic or Latino?", ["Yes", "No"]) == "No"
    assert value("Sexual orientation", ["Gay", "Heterosexual", "Bisexual"]) == "Heterosexual"
    assert value("Veteran status", ["I am a protected veteran", "I am not a protected veteran"]) == \
        "I am not a protected veteran"
    assert value("Do you have a disability?", ["Yes", "No"]) == "No"


def test_no_fallback_match_goes_to_the_user():
    assert value("Race", ["White", "Black", "Asian"]) is None
    assert value("Gender", ["Man", "Woman"], profile(fallback={})) is None


def test_bad_fallback_is_rejected_by_check(tmp_path):
    import pytest, yaml
    p = tmp_path / "profile.yaml"
    p.write_text(yaml.safe_dump({"identity": {"first_name": "A", "last_name": "B", "email": "a@x.test"},
                                 "eeo_if_no_decline": {"gender": "Male"}}), encoding="utf-8")
    with pytest.raises(config.ConfigError, match="eeo_if_no_decline"):
        config.load_profile(p)


# ---- Canadian provinces name the country -------------------------------------------------------

import pytest


@pytest.mark.parametrize("loc", ["Toronto, ON", "Vancouver, BC", "Halifax, NS", "Montreal, QC", "Calgary, AB",
                                 "Halifax, Nova Scotia", "Toronto, Ontario", "Remote (British Columbia)"])
def test_canadian_province_means_canada(loc):
    assert resolver.countries_in(loc) == {"CA"}


def test_us_states_are_unchanged():
    assert resolver.countries_in("Austin, TX") == {"US"}
    assert resolver.countries_in("Toronto, CA") == {"US", "CA"}       # still ambiguous


def test_lgbtq_question_is_eeo_and_declined():
    f = Field(key="k", label="Do you identify as a member of the LGBTQ+ Community?", type="select",
              required=False, options=["Yes", "No", "Prefer not to disclose"], selector="#k")
    assert resolver.classify(f) == "eeo"
    assert value(f.label, f.options) == "Prefer not to disclose"


def test_saved_answers_with_different_wordings_pick_the_one_the_form_offers():
    answers = [config.Answer(q="pronouns", answer="He/him/his", kind="factual", options_seen=[], scope="global",
                             source="user"),
               config.Answer(q="pronouns", answer="He/him", kind="factual", options_seen=[],
                             scope="company:pointclickcare", source="user")]
    def pick(company, options):
        f = Field(key="p", label="Pronouns", type="select", required=False, options=options, selector="#p")
        r = resolver.resolve([f], profile(), answers, company=company)
        return r.resolved["p"].value if "p" in r.resolved else None
    assert pick("PointClickCare", ["He/him", "She/her", "They/them"]) == "He/him"
    assert pick("Affirm", ["He/him/his", "She/her/hers"]) == "He/him/his"
