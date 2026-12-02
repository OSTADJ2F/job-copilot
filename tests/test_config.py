import pytest
import yaml

from jobflow import config
from jobflow.cli import main


def write(path, data):
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


VALID_PROFILE = {
    "identity": {"first_name": "Ada", "last_name": "Lovelace", "email": "ada@example.test"},
    "work_auth": [{"country": "US", "authorized": True, "needs_sponsorship": False}],
}


def test_valid_profile_loads(tmp_path):
    p = config.load_profile(write(tmp_path / "profile.yaml", VALID_PROFILE))
    assert p.get("identity.first_name") == "Ada"
    assert p.get("work_auth")[0]["needs_sponsorship"] is False
    assert p.get("links.github") is None


def test_profile_missing_required_key_names_it(tmp_path):
    bad = {"identity": {"first_name": "Ada", "last_name": "L"}}
    with pytest.raises(config.ConfigError, match="identity.email"):
        config.load_profile(write(tmp_path / "profile.yaml", bad))


def test_profile_with_placeholder_value_is_rejected(tmp_path):
    bad = {"identity": {"first_name": "Ada", "last_name": "L", "email": ""}}
    with pytest.raises(config.ConfigError, match="identity.email"):
        config.load_profile(write(tmp_path / "profile.yaml", bad))


def test_preferences_fill_defaults(tmp_path):
    prefs = config.load_preferences(write(tmp_path / "preferences.yaml", {"titles_include": ["engineer"]}))
    assert prefs.titles_include == ["engineer"]
    assert prefs.max_age_days == 14
    assert prefs.prescore_threshold == 45
    assert prefs.shortlist_size == 15


def test_preferences_wrong_type_names_key(tmp_path):
    with pytest.raises(config.ConfigError, match="titles_include"):
        config.load_preferences(write(tmp_path / "preferences.yaml", {"titles_include": "engineer"}))


def test_answers_load_and_normalize(tmp_path):
    data = [{"q": "Are you legally AUTHORIZED to work in the U.S.?", "answer": "Yes"}]
    answers = config.load_answers(write(tmp_path / "answers.yaml", data))
    assert answers[0].q == "are you legally authorized to work in the u s"
    assert answers[0].kind == "factual"
    assert answers[0].source == "user"


def test_answers_bad_kind_rejected(tmp_path):
    data = [{"q": "x", "answer": "y", "kind": "guess"}]
    with pytest.raises(config.ConfigError, match="kind"):
        config.load_answers(write(tmp_path / "answers.yaml", data))


def test_empty_answers_file_is_empty_list(tmp_path):
    (tmp_path / "answers.yaml").write_text("", encoding="utf-8")
    assert config.load_answers(tmp_path / "answers.yaml") == []


def test_init_creates_data_files(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    assert main(["init", "--json"]) == 0
    for name in ("profile.yaml", "preferences.yaml", "answers.yaml"):
        assert (tmp_path / "data" / name).exists()


def test_init_twice_leaves_existing_files_untouched(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    prof = tmp_path / "data" / "profile.yaml"
    prof.write_text("mine: true\n", encoding="utf-8")
    main(["init"])
    assert prof.read_text(encoding="utf-8") == "mine: true\n"


def test_save_answers_round_trips_unknown_keys_and_non_string_answers(tmp_path):
    path = tmp_path / "answers.yaml"
    data = [{"q": "a", "answer": True, "kind": "factual", "options_seen": [], "scope": "global", "source": "user",
             "note": "keep me", "added": "2026-01-02"},
            {"q": "b", "answer": ["x", "y"], "kind": "factual", "options_seen": ["x", "y", "z"], "scope": "job:7",
             "source": "profile"},
            {"q": "c", "answer": 3, "kind": "eeo"}]
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    config.save_answers(path, config.load_answers(path))
    got = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert got[0] == data[0] and got[1] == data[1]
    assert got[2] == {"q": "c", "answer": 3, "kind": "eeo", "options_seen": [], "scope": "global", "source": "user"}
    assert list(got[0]) == ["q", "answer", "kind", "options_seen", "scope", "source", "note", "added"]
    assert [a.answer for a in config.load_answers(path)] == [True, ["x", "y"], 3]


def test_a_failed_write_leaves_the_bank_intact(tmp_path, monkeypatch):
    path = tmp_path / "answers.yaml"
    config.save_answers(path, [config.Answer(q="a", answer="Yes")])
    before = path.read_bytes()

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(config.yaml, "safe_dump", boom)
    with pytest.raises(OSError):
        config.save_answers(path, [config.Answer(q="a", answer="No"), config.Answer(q="b", answer="x")])
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["answers.yaml"]   # no temp file left behind
    # a crash between writing the temp file and the rename keeps the old bank too
    monkeypatch.undo()

    def no_replace(*a, **k):
        raise OSError("killed")

    monkeypatch.setattr(config.os, "replace", no_replace)
    with pytest.raises(OSError):
        config.save_answers(path, [config.Answer(q="a", answer="No")])
    assert path.read_bytes() == before and [p.name for p in tmp_path.iterdir()] == ["answers.yaml"]


def test_bad_eeo_fallback_is_rejected_by_check(tmp_path):
    p = tmp_path / "profile.yaml"
    p.write_text(yaml.safe_dump({"identity": {"first_name": "A", "last_name": "B", "email": "a@x.test"},
                                 "eeo_if_no_decline": {"gender": "Male"}}), encoding="utf-8")
    with pytest.raises(config.ConfigError, match="eeo_if_no_decline"):
        config.load_profile(p)


SECRET_LABELS = [
    "Create a password", "Passcode", "PIN", "Social Security Number (SSN)", "SSN", "Social insurance number",
    "SIN", "Numéro d'assurance sociale", "National ID number", "National Insurance number", "Passport number",
    "Driver's licence number", "Driver’s License #", "Driving licence no.", "Tax ID", "TIN", "ITIN",
    "Bank account number", "Banking details", "Transit number", "Institution number", "Routing number",
    "Account number", "IBAN", "SWIFT code", "SWIFT/BIC", "Sort code", "Credit card number", "Debit card", "CVV",
    "Security question", "Mother's maiden name (security answer)"]
NOT_SECRET_LABELS = [
    "Date of birth", "Do you have a valid driver's licence?", "Years of Swift experience",
    "Can you commute by public transit?", "LinkedIn profile URL", "Banking industry experience",
    "Since when have you lived in Toronto?", "Postal code", "Phone number", "Email address",
    "Spinnaker or ArgoCD experience", "Preferred name"]


@pytest.mark.parametrize("label", SECRET_LABELS)
def test_secret_catches_passwords_ids_bank_and_card_numbers(label):
    assert config.SECRET.search(label), label


@pytest.mark.parametrize("label", NOT_SECRET_LABELS)
def test_secret_leaves_ordinary_questions_and_date_of_birth(label):
    assert not config.SECRET.search(label), label
