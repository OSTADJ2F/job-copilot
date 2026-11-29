import json
from pathlib import Path

import httpx

from jobflow import config
from jobflow.sources import arbeitnow, hn, registry, remotive

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_remotive_parses_fixture():
    jobs = remotive.RemotiveSource().parse(load("remotive.json"))
    assert len(jobs) == 3
    j = jobs[0]
    assert (j.source, j.ats, j.company) == ("remotive", None, "Creative Force")
    assert j.title == "Produktspezialist:in (German-speaking)"
    assert j.location == "Europe, EMEA, Germany, European timezones"
    assert j.remote == "remote"
    assert j.posted_at == "2026-11-25"
    assert "<p" not in j.description


def test_arbeitnow_parses_fixture():
    jobs = arbeitnow.ArbeitnowSource().parse(load("arbeitnow.json"))
    assert len(jobs) == 3
    j = jobs[0]
    assert j.company == "EuBiA"
    assert j.location == "Düsseldorf"
    assert j.remote == "onsite"
    assert j.url.startswith("https://www.arbeitnow.com/jobs/")


def test_hn_parses_who_is_hiring_comments():
    jobs = hn.HNSource().parse_story(load("hn_items.json"))
    first = jobs[0]
    assert (first.company, first.title) == ("Simple Analytics", "DevOps Engineer")
    assert first.location == "REMOTE (worldwide, any timezone)"
    assert first.remote == "remote"
    assert first.url == "https://news.ycombinator.com/item?id=50338732"
    assert first.apply_url.startswith("https://www.simpleanalytics.com/jobs")
    assert first.posted_at == "2026-11-02"
    second = jobs[1]
    assert (second.company, second.location) == ("Synteq", "Austin, TX")
    assert second.title == "Growth Lead & Systems Administrator"


def test_hn_skips_comments_without_header():
    story = {"id": 1, "title": "Ask HN: Who is hiring?", "created_at": "2026-11-02T00:00:00Z",
             "children": [{"id": 2, "created_at": "2026-11-02T00:00:00Z", "text": "Great thread, thanks!"},
                          {"id": 3, "created_at": "2026-11-02T00:00:00Z", "text": None}]}
    assert hn.HNSource().parse_story(story) == []


def test_hn_fetch_finds_latest_thread():
    search, items = load("hn_search.json"), load("hn_items.json")

    def handler(req):
        if "search_by_date" in str(req.url):
            return httpx.Response(200, json=search)
        if str(req.url).endswith(f"/items/{search['hits'][0]['objectID']}"):
            return httpx.Response(200, json=items)
        return httpx.Response(404)
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        assert len(hn.HNSource().fetch(c)) >= 2


def test_default_aggregators_and_opt_in():
    names = [s.name for s in registry.build_sources([], config.Preferences())]
    assert names == ["remotive", "hn"]
    names = [s.name for s in registry.build_sources([], config.Preferences(sources={"arbeitnow": True,
                                                                                    "hn": False}))]
    assert names == ["remotive", "arbeitnow"]
