from __future__ import annotations

from .base import JsonSource, RawJob, html_to_text, iso_date, parse_salary, remote_kind


class LeverSource(JsonSource):
    def __init__(self, company: str, slug: str):
        self.company, self.slug = company, slug
        self.name = f"lever:{slug}"
        self.url = f"https://api.lever.co/v0/postings/{slug}?mode=json"

    def items(self, data) -> list:
        return data or []

    def one(self, j) -> RawJob:
        cats = j.get("categories") or {}
        parts = [html_to_text(j.get("description"))]
        for lst in j.get("lists") or []:
            parts.append(lst.get("text", "") + "\n" + html_to_text(lst.get("content")))
        parts.append(html_to_text(j.get("additional")))
        desc = "\n\n".join(p for p in parts if p.strip())
        sal = j.get("salaryRange") or {}
        if sal.get("min") and str(sal.get("interval", "per-year-salary")).startswith("per-year"):
            lo, hi = sal.get("min"), sal.get("max")
        else:
            lo, hi = parse_salary(desc)
        return RawJob(
            source=self.name, ats="lever", ats_job_id=j["id"], company=self.company,
            title=j["text"].strip(), url=j["hostedUrl"], apply_url=j.get("applyUrl") or j["hostedUrl"],
            location=cats.get("location"),
            remote=remote_kind(j.get("workplaceType")) or remote_kind(cats.get("location")),
            salary_min=lo, salary_max=hi, posted_at=iso_date(j.get("createdAt")), description=desc)
