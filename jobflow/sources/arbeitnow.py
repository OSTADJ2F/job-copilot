from __future__ import annotations

from .base import JsonSource, RawJob, html_to_text, iso_date


class ArbeitnowSource(JsonSource):
    """Mostly Germany/EU postings; off unless `sources: {arbeitnow: true}`."""
    name = "arbeitnow"
    url = "https://www.arbeitnow.com/api/job-board-api"

    def __init__(self, prefs=None):
        pass

    def items(self, data) -> list:
        return data.get("data", [])

    def one(self, j) -> RawJob:
        return RawJob(
            source=self.name, company=(j.get("company_name") or "").strip(), title=j["title"].strip(),
            url=j["url"], apply_url=j["url"], location=j.get("location"),
            remote="remote" if j.get("remote") else "onsite",
            posted_at=iso_date(j.get("created_at")), description=html_to_text(j.get("description")))
