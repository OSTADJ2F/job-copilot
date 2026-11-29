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
    for name in ("profile.yaml", "preferences.yaml", "answers.yaml", "companies.yaml"):
        assert (tmp_path / "data" / name).exists()


def test_init_twice_leaves_existing_files_untouched(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    prof = tmp_path / "data" / "profile.yaml"
    prof.write_text("mine: true\n", encoding="utf-8")
    main(["init"])
    assert prof.read_text(encoding="utf-8") == "mine: true\n"
