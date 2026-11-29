from __future__ import annotations

from .base import JsonSource, RawJob, html_to_text, iso_date, parse_salary


class RemotiveSource(JsonSource):
    name = "remotive"
    url = "https://remotive.com/api/remote-jobs"

    def __init__(self, prefs=None):
        pass

    def parse(self, data) -> list[RawJob]:
        out = []
        for j in data.get("jobs", []):
            lo, hi = parse_salary(j.get("salary"))
            out.append(RawJob(
                source=self.name, company=(j.get("company_name") or "").strip(), title=j["title"].strip(),
                url=j["url"], apply_url=j["url"], location=j.get("candidate_required_location"),
                remote="remote", salary_min=lo, salary_max=hi,
                posted_at=iso_date(j.get("publication_date")), description=html_to_text(j.get("description"))))
        return out
