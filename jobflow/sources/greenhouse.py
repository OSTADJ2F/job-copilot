from __future__ import annotations

from .base import JsonSource, RawJob, html_to_text, iso_date, parse_salary, remote_kind


class GreenhouseSource(JsonSource):
    def __init__(self, company: str, slug: str):
        self.company, self.slug = company, slug
        self.name = f"greenhouse:{slug}"
        self.url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"

    def parse(self, data) -> list[RawJob]:
        out = []
        for j in data.get("jobs", []):
            desc = html_to_text(j.get("content"))
            loc = (j.get("location") or {}).get("name")
            loc_type = next((m.get("value") for m in j.get("metadata") or []
                             if "location type" in str(m.get("name", "")).lower()), None)
            lo, hi = parse_salary(desc)
            out.append(RawJob(
                source=self.name, ats="greenhouse", ats_job_id=str(j["id"]),
                company=j.get("company_name") or self.company, title=j["title"].strip(),
                url=j["absolute_url"], apply_url=j["absolute_url"], location=loc,
                remote=remote_kind(loc_type) or remote_kind(loc),
                salary_min=lo, salary_max=hi,
                posted_at=iso_date(j.get("first_published") or j.get("updated_at")), description=desc))
        return out
