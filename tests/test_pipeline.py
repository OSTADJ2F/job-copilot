import pytest
import yaml

from jobflow import config, pipeline


# ---- preferences validation (deferred from Phase 1 review) -----------------

def write(tmp_path, data):
    p = tmp_path / "preferences.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def test_bad_title_regex_named(tmp_path):
    with pytest.raises(config.ConfigError, match=r"titles_include.*'\(unclosed'"):
        config.load_preferences(write(tmp_path, {"titles_include": ["(unclosed"]}))


@pytest.mark.parametrize("data,key", [({"min_salary": "100k"}, "min_salary"),
                                      ({"remote": "remote only"}, "remote"),
                                      ({"sources": ["remotive"]}, "sources")])
def test_preference_types_checked(tmp_path, data, key):
    with pytest.raises(config.ConfigError, match=key):
        config.load_preferences(write(tmp_path, data))


# ---- normalization (kept: used by add, the helper and the dashboard) -------

def test_norm_url_keeps_identifying_query_drops_tracking():
    a = pipeline.norm_url("https://news.ycombinator.com/item?id=1")
    b = pipeline.norm_url("https://news.ycombinator.com/item?id=2")
    assert a != b
    assert pipeline.norm_url("https://jobs.lever.co/acme/x/apply?utm_source=li&ref=feed&lever-source=y") == \
        pipeline.norm_url("http://www.jobs.lever.co/acme/x/")
    assert pipeline.norm_url("https://x.example/j?b=2&a=1&gh_src=z") == pipeline.norm_url("https://x.example/j?a=1&b=2")


def test_dedupe_key_ignores_suffixes_noise_and_abbreviations():
    a = pipeline.dedupe_key("Acme Inc.", "Sr. Backend Engineer (Remote)", "Remote - US")
    b = pipeline.dedupe_key("ACME", "Senior Backend Engineer", "US - Remote")
    assert a == b
    assert pipeline.dedupe_key("Acme", "C++ Developer", None) != pipeline.dedupe_key("Acme", "C# Developer", None)
