import json
from datetime import date
from pathlib import Path

import httpx
import pytest
import yaml

from jobflow import config, db, search
from jobflow.cli import main
from jobflow.sources import registry
from jobflow.sources.base import RawJob

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 11, 28)


class FakeSource:
    def __init__(self, name, jobs=None, error=None):
        self.name, self.jobs, self.error = name, jobs or [], error

    def fetch(self, client):
        if self.error:
            raise self.error
        return list(self.jobs)


def raw(title="Backend Engineer", company="Acme", url=None, **kw):
    return RawJob(source="fake", company=company, title=title,
                  url=url or f"https://x.test/{company}/{title}".replace(" ", "-"),
                  location="Remote", remote="remote", posted_at="2026-11-27",
                  description="Python and Postgres.", **kw)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    from tests.test_review2 import _setup
    _setup(tmp_path)
    c = db.connect(config.data_dir() / "jobs.db")
    yield c
    c.close()


PREFS = config.Preferences(titles_include=["engineer"], titles_exclude=["intern"])


def run(conn, sources, prefs=PREFS):
    return search.run_fetch(conn, sources, prefs, client=None, today=TODAY)


def test_failing_source_does_not_stop_others(conn):
    out = run(conn, [FakeSource("bad", error=httpx.ConnectTimeout("timed out")),
                     FakeSource("good", [raw()])])
    assert out["new"] == 1
    assert out["errors"] == [{"source": "bad", "error": "ConnectTimeout: timed out"}]
    assert out["_exit"] == 0


def test_all_sources_failing_exits_nonzero(conn):
    out = run(conn, [FakeSource("a", error=RuntimeError("x")), FakeSource("b", error=RuntimeError("y"))])
    assert out["_exit"] == 1 and len(out["errors"]) == 2


def test_second_run_reports_nothing_new(conn):
    src = [FakeSource("good", [raw(), raw(title="Data Engineer")])]
    assert run(conn, src)["new"] == 2
    again = run(conn, src)
    assert (again["fetched"], again["new"]) == (2, 0)


def test_filtered_jobs_are_stored_with_reason(conn):
    out = run(conn, [FakeSource("s", [raw(title="Engineer Intern")])])
    assert (out["new"], out["filtered"]) == (0, 1)
    row = db.list_jobs(conn, "filtered")[0]
    assert row["status_reason"] == "title excludes 'intern'"


def test_new_jobs_get_prescore_and_description(conn):
    run(conn, [FakeSource("s", [raw()])])
    row = db.list_jobs(conn, "new")[0]
    assert row["prescore"] > 0
    assert (config.home() / row["jd_path"]).read_text(encoding="utf-8") == "Python and Postgres."


def test_same_job_from_two_sources_is_one_row(conn):
    a = raw(url="https://boards.example/1")
    b = raw(title="Sr. Backend Engineer (Remote)", url="https://aggregator.example/9")
    b.title = "Backend Engineer (Remote)"
    out = run(conn, [FakeSource("one", [a]), FakeSource("two", [b])])
    assert out["new"] == 1
    assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1


def test_closed_job_seen_again_reopens(conn):
    run(conn, [FakeSource("s", [raw()])])
    db.set_status(conn, 1, "closed")
    run(conn, [FakeSource("s", [raw()])])
    assert db.get_job(conn, 1)["status"] == "new"


def test_ats_apply_link_adds_company_to_watchlist(conn):
    j = raw(url="https://remotive.example/1", apply_url="https://job-boards.greenhouse.io/newco/jobs/123")
    out = run(conn, [FakeSource("agg", [j])])
    assert out["companies_added"] == ["Acme"]
    rows = yaml.safe_load((config.data_dir() / "companies.yaml").read_text(encoding="utf-8"))
    assert rows == [{"name": "Acme", "ats": "greenhouse", "slug": "newco"}]


@pytest.mark.parametrize("url,expected", [
    ("https://boards.greenhouse.io/acme/jobs/1", ("greenhouse", "acme")),
    ("https://job-boards.greenhouse.io/acme", ("greenhouse", "acme")),
    ("https://boards.greenhouse.io/embed/job_app?for=acme&token=1", ("greenhouse", "acme")),
    ("https://jobs.lever.co/palantir/abc-123/apply", ("lever", "palantir")),
    ("https://jobs.ashbyhq.com/ramp/xyz", ("ashby", "ramp")),
    ("https://www.linkedin.com/jobs/view/1", None),
])
def test_detect_ats(url, expected):
    assert registry.detect_ats(url) == expected


def test_watchlist_builds_ats_sources():
    comps = [{"name": "A", "ats": "greenhouse", "slug": "a"}, {"name": "B", "ats": "lever", "slug": "b"},
             {"name": "C", "ats": "ashby", "slug": "c"}]
    names = [s.name for s in registry.build_sources(comps, config.Preferences())]
    assert names[:3] == ["greenhouse:a", "lever:b", "ashby:c"]


def mock_client(routes):
    def handler(request):
        for prefix, (status, body) in routes.items():
            if str(request.url).startswith(prefix):
                return httpx.Response(status, json=body)
        return httpx.Response(404, json={})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_companies_add_by_url(conn, capsys):
    capsys.readouterr()
    assert main(["companies", "add", "https://jobs.lever.co/palantir", "--name", "Palantir", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"name": "Palantir", "ats": "lever", "slug": "palantir", "added": True}


def test_companies_add_by_name_probes_boards(conn, capsys, monkeypatch):
    gh = json.loads((FIX / "greenhouse_jobs.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(registry, "make_client", lambda: mock_client(
        {"https://boards-api.greenhouse.io/v1/boards/acmerobotics/": (200, gh)}))
    capsys.readouterr()
    assert main(["companies", "add", "Acme Robotics", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["ats"], out["slug"], out["added"]) == ("greenhouse", "acmerobotics", True)


def test_companies_add_unknown_name_errors(conn, capsys, monkeypatch):
    monkeypatch.setattr(registry, "make_client", lambda: mock_client({}))
    capsys.readouterr()
    assert main(["companies", "add", "Nowhere Inc", "--json"]) == 1
    assert "careers page URL" in json.loads(capsys.readouterr().out)["error"]


def test_companies_add_twice_not_duplicated(conn, capsys):
    main(["companies", "add", "https://jobs.lever.co/palantir", "--json"])
    capsys.readouterr()
    main(["companies", "add", "https://jobs.lever.co/palantir/", "--json"])
    assert json.loads(capsys.readouterr().out)["added"] is False
    rows = yaml.safe_load((config.data_dir() / "companies.yaml").read_text(encoding="utf-8"))
    assert len(rows) == 1


def test_fetch_with_no_sources_explains(conn, capsys, monkeypatch):
    monkeypatch.setattr(registry, "build_sources", lambda comps, prefs: [])
    capsys.readouterr()
    assert main(["fetch", "--json"]) == 1
    assert "companies add" in json.loads(capsys.readouterr().out)["error"]


def test_fetch_import_runs_json_through_filter_and_dedupe(conn, tmp_path, capsys):
    f = tmp_path / "openjobs.json"
    f.write_text(json.dumps([
        {"url": "https://openjobshq.com/j/1", "title": "Software Engineer II", "company": "GitHub",
         "location": "Remote, USA", "remote": "Remote", "salary_min": "$83,400", "salary_max": "$221,400.00",
         "posted_at": "2026-11-27", "source": "openjobs"},
        {"url": "https://openjobshq.com/j/2", "title": "Engineering Intern", "company": "Acme",
         "location": "Chicago", "remote": "On-Site", "posted_at": "2026-11-27"},
        {"title": "no url"},
    ]), encoding="utf-8")
    capsys.readouterr()
    code = main(["fetch", "--import", str(f), "--json"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["fetched"] == 2 and out["errors"][0]["source"] == "import"
    row = db.get_job(conn, 1)
    assert (row["source"], row["remote"], row["salary_min"], row["salary_max"]) == \
        ("openjobs", "remote", 83400, 221400)


def test_filtered_aggregator_job_does_not_grow_watchlist(conn):
    j = raw(title="Engineer Intern", url="https://agg.example/2",
            apply_url="https://jobs.lever.co/irrelevant/1")
    out = run(conn, [FakeSource("agg", [j])])
    assert out["companies_added"] == []


def test_probe_prefers_board_with_most_jobs(monkeypatch):
    gh = {"jobs": [{"id": 1, "title": "Old", "absolute_url": "https://x/1", "content": ""}]}
    ab = json.loads((FIX / "ashby_board.json").read_text(encoding="utf-8"))
    client = mock_client({"https://boards-api.greenhouse.io/v1/boards/ramp/": (200, gh),
                          "https://api.ashbyhq.com/posting-api/job-board/ramp": (200, ab)})
    assert registry.probe("Ramp", client) == ("ashby", "ramp", 3)
