"""A JSON file of postings (e.g. connector search results) treated as one more source."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .base import RawJob, _amount, html_to_text, iso_date, remote_kind


def _money(v) -> int | None:
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    m = re.search(r"(\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?)\s?([kK])?", str(v))
    return _amount(m.group(1), m.group(2)) if m else None


class ImportSource:
    name = "import"

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.item_errors: list[dict] = []

    def fetch(self, client=None) -> list[RawJob]:
        data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, list):
            raise ValueError(f"{self.path.name} must hold a JSON list of postings")
        out = []
        for i, item in enumerate(data, 1):
            if not (isinstance(item, dict) and item.get("url") and item.get("title") and item.get("company")):
                self.item_errors.append({"source": self.name, "error": f"item {i}: needs url, title and company"})
                continue
            out.append(RawJob(
                source=str(item.get("source") or "import"), company=str(item["company"]).strip(),
                title=str(item["title"]).strip(), url=item["url"], apply_url=item.get("apply_url") or item["url"],
                location=item.get("location"), remote=remote_kind(item.get("remote")),
                salary_min=_money(item.get("salary_min")), salary_max=_money(item.get("salary_max")),
                posted_at=iso_date(item.get("posted_at")),
                description=html_to_text(item.get("description") or "")))
        return out
