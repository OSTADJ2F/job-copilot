"""Hacker News monthly "Ask HN: Who is hiring?" thread, via the Algolia API."""
from __future__ import annotations

import html as htmllib
import re

import httpx

from .base import RawJob, html_to_text, iso_date, parse_salary, remote_kind

SEARCH = ("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring"
          "&query=who%20is%20hiring&hitsPerPage=5")
ITEM = "https://hn.algolia.com/api/v1/items/{id}"


class HNSource:
    name = "hn"

    def __init__(self, prefs=None):
        pass

    def fetch(self, client: httpx.Client) -> list[RawJob]:
        r = client.get(SEARCH)
        r.raise_for_status()
        story = next((h for h in r.json().get("hits", [])
                      if str(h.get("title", "")).lower().startswith("ask hn: who is hiring")), None)
        if story is None:
            return []
        r = client.get(ITEM.format(id=story["objectID"]))
        r.raise_for_status()
        return self.parse_story(r.json())

    def parse_story(self, story: dict) -> list[RawJob]:
        out = []
        for c in story.get("children") or []:
            text = c.get("text")
            if not text:
                continue
            header = html_to_text(htmllib.unescape(re.split(r"<p>", text, maxsplit=1)[0]))
            parts = [p.strip() for p in header.split("|")]
            if len(parts) < 3 or not parts[0] or not parts[1]:
                continue
            link = re.search(r'href="([^"]+)"', htmllib.unescape(text))
            url = f"https://news.ycombinator.com/item?id={c['id']}"
            lo, hi = parse_salary(header)
            out.append(RawJob(
                source=self.name, company=parts[0][:120], title=parts[1][:160], url=url,
                apply_url=link.group(1) if link else url, location=parts[2][:120],
                remote=remote_kind(header), salary_min=lo, salary_max=hi,
                posted_at=iso_date(c.get("created_at")), description=html_to_text(text)))
        return out
