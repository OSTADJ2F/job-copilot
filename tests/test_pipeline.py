from datetime import date

import pytest
import yaml

from jobflow import config, pipeline
from jobflow.sources.base import RawJob

TODAY = date(2026, 11, 28)


def job(**kw):
    base = dict(source="t", company="Acme", title="Senior Backend Engineer", url="https://x.test/1",
                location="Remote - US", remote="remote", posted_at="2026-11-26",
                description="We use Python and Postgres.")
    base.update(kw)
    return RawJob(**base)


def prefs(**kw):
    base = dict(titles_include=["backend engineer", r"python (developer|engineer)"],
                titles_exclude=["intern", "staff"], locations=["New York"], remote=True,
                must_have=["Python", "Postgres", "Kubernetes"], min_salary=120000, max_age_days=14)
    base.update(kw)
    return config.Preferences(**base)


def test_matching_job_passes_filter():
    assert pipeline.hard_filter(job(), prefs(), TODAY) is None


def test_excluded_title_returns_reason():
    assert pipeline.hard_filter(job(title="Backend Engineer Intern"), prefs(), TODAY) == "title excludes 'intern'"


def test_title_not_in_targets_filtered():
    assert pipeline.hard_filter(job(title="Account Executive"), prefs(), TODAY) == "title not in targets"


def test_blocklisted_company_filtered():
    assert pipeline.hard_filter(job(company="Acme, Inc."), prefs(company_blocklist=["acme"]), TODAY) == \
        "company on blocklist"


def test_old_posting_filtered():
    assert pipeline.hard_filter(job(posted_at="2026-11-01"), prefs(), TODAY) == "posted 27 days ago"


def test_unknown_post_date_passes():
    assert pipeline.hard_filter(job(posted_at=None), prefs(), TODAY) is None


def test_location_mismatch_filtered_unless_remote_ok():
    onsite = job(location="Chicago, IL", remote="onsite")
    assert pipeline.hard_filter(onsite, prefs(), TODAY) == "location not in targets"
    assert pipeline.hard_filter(job(location="New York, NY", remote="onsite"), prefs(), TODAY) is None
    assert pipeline.hard_filter(job(), prefs(remote=False), TODAY) == "location not in targets"


def test_no_location_preference_means_no_location_filter():
    assert pipeline.hard_filter(job(location="Chicago", remote="onsite"), prefs(locations=[]), TODAY) is None


def test_salary_below_minimum_filtered_unknown_passes():
    assert pipeline.hard_filter(job(salary_min=80000, salary_max=100000), prefs(), TODAY) == \
        "pays up to 100000"
    assert pipeline.hard_filter(job(salary_max=None), prefs(), TODAY) is None


def test_prescore_full_match_scores_high():
    s = pipeline.prescore(job(salary_min=130000, salary_max=160000), prefs(), TODAY)
    assert s == 20 + 25 + 15 + 15   # title, no keywords set (neutral), salary above minimum, posted 2 days ago


def test_prescore_weak_match_scores_low():
    weak = job(title="Engineer", description="Java shop.", posted_at="2026-11-10", location="Chicago",
               remote="onsite")
    assert pipeline.prescore(weak, prefs(), TODAY) < 40


def test_prescore_is_bounded():
    assert 0 <= pipeline.prescore(job(), prefs(titles_include=[], must_have=[]), TODAY) <= 100


# ---- preferences validation (deferred from Phase 1 review) -----------------

def write(tmp_path, data):
    p = tmp_path / "preferences.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def test_bad_title_regex_named(tmp_path):
    with pytest.raises(config.ConfigError, match=r"titles_include.*'\(unclosed'"):
        config.load_preferences(write(tmp_path, {"titles_include": ["(unclosed"]}))


def test_cpp_title_written_plainly_matches():
    assert pipeline.hard_filter(job(title="C++ Developer"), prefs(titles_include=["c++ developer"]), TODAY) is None


@pytest.mark.parametrize("data,key", [({"min_salary": "100k"}, "min_salary"),
                                      ({"remote": "remote only"}, "remote"),
                                      ({"sources": ["remotive"]}, "sources")])
def test_preference_types_checked(tmp_path, data, key):
    with pytest.raises(config.ConfigError, match=key):
        config.load_preferences(write(tmp_path, data))


def test_age_limit_ignored_for_ats_boards_which_list_only_open_jobs():
    old_on_board = job(posted_at="2026-01-01", ats="greenhouse")
    assert pipeline.hard_filter(old_on_board, prefs(), TODAY) is None
    assert pipeline.hard_filter(job(posted_at="2026-01-01"), prefs(), TODAY) == "posted 331 days ago"


# ---- country-aware locations: "Canada" covers its provinces and cities; remote elsewhere is out ----

@pytest.mark.parametrize("loc", ["Toronto, ON", "Vancouver, British Columbia", "Montréal", "Ottawa",
                                 "Halifax, Nova Scotia", "Remote - Canada", "Calgary, AB, Canada"])
def test_country_preference_covers_its_provinces_and_cities(loc):
    j = job(location=loc, remote="onsite")
    assert pipeline.hard_filter(j, prefs(locations=["Canada"]), TODAY) is None


@pytest.mark.parametrize("loc", ["Remote, USA", "Remote - US", "Remote UK", "New York, NY"])
def test_remote_or_onsite_in_another_country_is_out(loc):
    j = job(location=loc, remote="remote" if "Remote" in loc else "onsite")
    assert pipeline.hard_filter(j, prefs(locations=["Canada"]), TODAY) == "location not in targets"


def test_remote_with_no_country_passes():
    assert pipeline.hard_filter(job(location="Remote", remote="remote"), prefs(locations=["Canada"]), TODAY) is None


def test_remote_in_canada_or_us_passes():
    j = job(location="Remote, Canada; Remote, United States", remote="remote")
    assert pipeline.hard_filter(j, prefs(locations=["Canada"]), TODAY) is None


def test_us_city_with_state_ca_is_not_canada():
    j = job(location="San Diego, CA", remote="onsite")
    assert pipeline.hard_filter(j, prefs(locations=["Canada"]), TODAY) == "location not in targets"
    assert pipeline.hard_filter(job(location="Toronto, CA", remote="onsite"), prefs(locations=["Canada"]), TODAY) is None


def test_salary_floor_alone_counts_in_prescore():
    p = prefs(min_salary=55000, locations=["Canada"])
    with_floor = pipeline.prescore(job(salary_min=65000, salary_max=None), p, TODAY)
    unknown = pipeline.prescore(job(salary_min=None, salary_max=None), p, TODAY)
    assert with_floor - unknown == 8          # 15 (meets the minimum) instead of 7 (unknown)
