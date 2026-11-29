from __future__ import annotations

from .base import JsonSource, RawJob, html_to_text, iso_date, parse_salary, remote_kind


class AshbySource(JsonSource):
    def __init__(self, company: str, slug: str):
        self.company, self.slug = company, slug
        self.name = f"ashby:{slug}"
        self.url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"

    def parse(self, data) -> list[RawJob]:
        out = []
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            desc = j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml"))
            comp = j.get("compensation") or {}
            lo, hi = parse_salary(comp.get("scrapeableCompensationSalarySummary")
                                  or comp.get("compensationTierSummary"))
            out.append(RawJob(
                source=self.name, ats="ashby", ats_job_id=j["id"], company=self.company,
                title=j["title"].strip(), url=j["jobUrl"], apply_url=j.get("applyUrl") or j["jobUrl"],
                location=j.get("location"),
                remote=remote_kind(j.get("workplaceType")) or remote_kind(j.get("isRemote") or None),
                salary_min=lo, salary_max=hi, posted_at=iso_date(j.get("publishedAt")), description=desc))
        return out
