"""Tests for Phase 2 review findings."""
import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from jobflow import config, db, pipeline, search
from jobflow.cli import main
from jobflow.sources import greenhouse, importfile
from jobflow.sources.base import RawJob

TODAY = date(2026, 11, 28)


class Src:
    def __init__(self, name, jobs):
        self.name, self.jobs = name, jobs

    def fetch(self, client):
        return list(self.jobs)


def raw(**kw):
    d = dict(source="s", company="Acme", title="Backend Engineer", url="https://agg.example/1",
             location="Remote", remote="remote", posted_at="2026-11-27", description="Python, Postgres.")
    d.update(kw)
    return RawJob(**d)


def _setup(home, **prefs):
    d = home / "data"
    p = yaml.safe_load((d / "profile.yaml").read_text(encoding="utf-8"))
    p["identity"].update(first_name="A", last_name="B", email="a@example.test")
    (d / "profile.yaml").write_text(yaml.safe_dump(p), encoding="utf-8")
    pr = yaml.safe_load((d / "preferences.yaml").read_text(encoding="utf-8"))
    pr.update({"titles_include": ["engineer"], **prefs})
    (d / "preferences.yaml").write_text(yaml.safe_dump(pr), encoding="utf-8")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    return tmp_path


@pytest.fixture
def conn(home):
    c = db.connect(config.data_dir() / "jobs.db")
    yield c
    c.close()


P = config.Preferences(titles_include=["engineer"], keywords=["python"])


def fetch(conn, *sources, prefs=P):
    return search.run_fetch(conn, list(sources), prefs, client=None, today=TODAY)


def count(conn):
    return conn.execute("SELECT count(*) FROM jobs").fetchone()[0]


def _out(capsys, *argv):
    capsys.readouterr()
    code = main([*argv, "--json"])
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _score(home, capsys, rows, batch=None):
    f = home / "s.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return _out(capsys, "score", "--file", str(f), *(["--batch", batch] if batch else []))


def _add(n):
    for i in range(n):
        main(["add", f"https://x/{i}", "--title", f"Engineer {i}", "--company", f"C{i}", "--json"])


# I1 ------------------------------------------------------------------------
def test_aggregator_linking_to_known_ats_posting_is_same_row(conn):
    ats = raw(source="lever:acme", ats="lever", ats_job_id="abc-123", url="https://jobs.lever.co/acme/abc-123",
              apply_url="https://jobs.lever.co/acme/abc-123/apply", location="San Francisco, CA", remote="onsite")
    agg = raw(source="remotive", url="https://remotive.example/9",
              apply_url="https://jobs.lever.co/acme/abc-123?ref=x", location="USA")
    fetch(conn, Src("a", [ats]), Src("b", [agg]))
    assert count(conn) == 1


def test_country_aliases_and_remote_overlap_dedupe(conn):
    fetch(conn, Src("a", [raw(url="https://a.example/1", location="Remote - US")]),
          Src("b", [raw(url="https://b.example/2", location="Remote, USA")]))
    assert count(conn) == 1


def test_same_title_two_board_ids_two_cities_stay_apart(conn):
    a = raw(source="greenhouse:acme", ats="greenhouse", ats_job_id="1", url="https://g/1", location="Berlin",
            remote="onsite")
    b = raw(source="greenhouse:acme", ats="greenhouse", ats_job_id="2", url="https://g/2", location="Munich",
            remote="onsite")
    fetch(conn, Src("g", [a, b]))
    assert count(conn) == 2


# I2 ------------------------------------------------------------------------
def test_repost_with_new_board_id_updates_links(conn):
    old = raw(source="greenhouse:acme", ats="greenhouse", ats_job_id="1", url="https://g/1", posted_at="2026-10-01")
    fetch(conn, Src("g", [old]))
    new = raw(source="greenhouse:acme", ats="greenhouse", ats_job_id="2", url="https://g/2", posted_at="2026-11-27")
    fetch(conn, Src("g", [new]))
    row = db.get_job(conn, 1)
    assert count(conn) == 1
    assert (row["url"], row["apply_url"], row["ats_job_id"], row["posted_at"]) == \
        ("https://g/2", "https://g/2", "2", "2026-11-27")


# I3 ------------------------------------------------------------------------
def test_filtered_job_reconsidered_after_preferences_change(conn):
    j = raw(title="Platform Developer")
    fetch(conn, Src("s", [j]))
    assert db.get_job(conn, 1)["status"] == "filtered"
    fetch(conn, Src("s", [j]), prefs=config.Preferences(titles_include=["platform developer"]))
    row = db.get_job(conn, 1)
    assert row["status"] == "new" and row["jd_path"]


# I4 ------------------------------------------------------------------------
@pytest.mark.parametrize("title", ["Software Engineer, Internal Tools", "Engineer - International Payments",
                                   "Senior Engineer, Directory Services"])
def test_exclude_words_match_whole_words_only(title):
    prefs = config.Preferences(titles_include=["engineer"], titles_exclude=["intern(ship)?", "director"])
    assert pipeline.hard_filter(raw(title=title), prefs, TODAY) is None


@pytest.mark.parametrize("title", ["Engineer Intern", "Engineer Internship"])
def test_exclude_still_catches_intern(title):
    prefs = config.Preferences(titles_include=["engineer"], titles_exclude=["intern(ship)?"])
    assert pipeline.hard_filter(raw(title=title), prefs, TODAY).startswith("title excludes")


def test_template_excludes_internships():
    prefs = config.load_preferences(Path(config.__file__).parent / "templates" / "preferences.yaml")
    prefs.titles_include = ["engineer"]
    assert pipeline.hard_filter(raw(title="Engineer Internship"), prefs, TODAY)
    assert pipeline.hard_filter(raw(title="Engineer, Internal Tools"), prefs, TODAY) is None


# I5 ------------------------------------------------------------------------
def test_prescore_threshold_filters_passing_jobs_without_keywords(conn):
    prefs = config.Preferences(titles_include=["engineer"], keywords=["rust", "kafka", "go"])
    out = fetch(conn, Src("s", [raw(description="We use Java.")]), prefs=prefs)
    assert out["filtered"] == 1
    assert db.get_job(conn, 1)["status_reason"].startswith("low match")


def test_prescore_keywords_rank_jobs():
    prefs = config.Preferences(titles_include=["engineer"], keywords=["python", "postgres", "aws"])
    hi = pipeline.prescore(raw(description="Python, Postgres and AWS."), prefs, TODAY)
    lo = pipeline.prescore(raw(description="Python only."), prefs, TODAY)
    assert hi > lo >= prefs.prescore_threshold


def test_batch_scores_manual_jobs_first(home, conn, capsys):
    _setup(home)
    fetch(conn, Src("s", [raw()]), prefs=config.Preferences(titles_include=["engineer"]))
    main(["add", "https://manual.example/1", "--title", "Engineer", "--company", "Zeta", "--json"])
    _, out = _out(capsys, "batch")
    assert json.loads(open(out["batches"][0], encoding="utf-8").read())["jobs"][0]["company"] == "Zeta"


# I6 ------------------------------------------------------------------------
def test_shortlist_refreshes_with_better_jobs(home, capsys):
    _setup(home, shortlist_size=2)
    _add(3)
    _score(home, capsys, [{"id": 1, "score": 60}, {"id": 2, "score": 65}])
    _out(capsys, "shortlist")
    _score(home, capsys, [{"id": 3, "score": 95}])
    code, out = _out(capsys, "shortlist")
    assert out["shortlisted"] == [3] and out["dropped"] == [1]
    assert db.get_job(db.connect(config.data_dir() / "jobs.db"), 1)["status"] == "scored"


# I7 ------------------------------------------------------------------------
def test_fetch_refuses_before_setup(home, capsys):
    code, out = _out(capsys, "fetch")
    assert code == 1 and "/job-setup" in out["error"]


def test_batch_refuses_before_setup(home, capsys):
    code, out = _out(capsys, "batch")
    assert code == 1 and "/job-setup" in out["error"]


# I8 ------------------------------------------------------------------------
def test_score_verdict_comes_from_score(home, capsys):
    _setup(home)
    _add(1)
    _score(home, capsys, [{"id": 1, "score": 20, "verdict": "apply"}])
    assert db.get_job(db.connect(config.data_dir() / "jobs.db"), 1)["verdict"] == "skip"


def test_score_with_batch_rejects_ids_outside_it(home, capsys):
    _setup(home)
    _add(2)
    _, b = _out(capsys, "batch", "--size", "1")
    code, out = _score(home, capsys, [{"id": 1, "score": 80}, {"id": 2, "score": 80}], batch=b["batches"][0])
    assert code == 1 and out["stored"] == 1 and "not in this batch" in out["errors"][0]["error"]


def test_batch_paths_are_absolute(home, capsys):
    _setup(home)
    _add(1)
    _, b = _out(capsys, "batch")
    assert Path(b["batches"][0]).is_absolute()
    assert Path(json.loads(open(b["batches"][0], encoding="utf-8").read())["scores_file"]).is_absolute()


# Re-graded minors ------------------------------------------------------------
def test_implausible_salary_does_not_filter():
    prefs = config.Preferences(titles_include=["engineer"], min_salary=120000)
    assert pipeline.hard_filter(raw(salary_min=1000, salary_max=2000), prefs, TODAY) is None


@pytest.mark.parametrize("v,expected", [("$120k", 120000), ("€50.000", 50000), ("$83,400", 83400),
                                        ("$114,000.00", 114000), (95000, 95000), ("", None)])
def test_import_money(v, expected):
    assert importfile._money(v) == expected


def test_one_bad_posting_does_not_lose_the_board():
    data = {"jobs": [{"id": 1, "title": None, "absolute_url": "https://g/1"},
                     {"id": 2, "title": "Engineer", "absolute_url": "https://g/2", "content": "x"}]}
    src = greenhouse.GreenhouseSource("Acme", "acme")
    jobs = src.parse(data)
    assert [j.title for j in jobs] == ["Engineer"]
    assert len(src.item_errors) == 1


def test_fixtures_hold_no_email_addresses():
    import re
    for p in (Path(__file__).parent / "fixtures").glob("*.json"):
        found = re.findall(r"[\w.+-]+(?:@|&#x40;)[\w-]+\.[\w.-]+", p.read_text(encoding="utf-8"))
        assert set(found) <= {"jobs@example.test"}, p.name


def test_norm_url_keeps_identifying_query_drops_tracking():
    a = pipeline.norm_url("https://news.ycombinator.com/item?id=1")
    b = pipeline.norm_url("https://news.ycombinator.com/item?id=2")
    assert a != b
    assert pipeline.norm_url("https://jobs.lever.co/acme/x/apply?utm_source=li&ref=feed&lever-source=y") == \
        pipeline.norm_url("http://www.jobs.lever.co/acme/x/")
    assert pipeline.norm_url("https://x.example/j?b=2&a=1&gh_src=z") == pipeline.norm_url("https://x.example/j?a=1&b=2")


def test_hn_posts_are_separate_jobs(conn):
    a = raw(source="hn", company="A Co", title="Engineer", url="https://news.ycombinator.com/item?id=1")
    b = raw(source="hn", company="B Co", title="Engineer", url="https://news.ycombinator.com/item?id=2")
    fetch(conn, Src("hn", [a, b]))
    assert count(conn) == 2
