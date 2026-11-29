"""Common shape for every job source, plus text helpers."""
from __future__ import annotations

import html as htmllib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

import httpx


@dataclass
class RawJob:
    source: str              # e.g. "greenhouse:anthropic", "remotive"
    company: str
    title: str
    url: str
    apply_url: str | None = None
    ats: str | None = None   # greenhouse | lever | ashby | None
    ats_job_id: str | None = None
    location: str | None = None
    remote: str | None = None   # remote | hybrid | onsite | None
    salary_min: int | None = None
    salary_max: int | None = None
    posted_at: str | None = None  # YYYY-MM-DD
    description: str = ""


class Source(Protocol):
    name: str

    def fetch(self, client: httpx.Client) -> list[RawJob]: ...


class JsonSource:
    """A source that GETs one JSON document and parses it."""
    name = "source"
    url = ""

    def fetch(self, client: httpx.Client) -> list[RawJob]:
        r = client.get(self.url)
        r.raise_for_status()
        return self.parse(r.json())

    def parse(self, data) -> list[RawJob]:
        """One malformed posting is recorded in item_errors and skipped; the rest of the board stays."""
        self.item_errors: list[dict] = []
        out = []
        for i, item in enumerate(self.items(data) or [], 1):
            try:
                job = self.one(item)
            except (KeyError, TypeError, AttributeError, ValueError) as e:
                self.item_errors.append({"source": self.name, "error": f"item {i}: {type(e).__name__}: {e}"[:200]})
                continue
            if job is not None:
                out.append(job)
        return out

    def items(self, data) -> list:
        raise NotImplementedError

    def one(self, item) -> RawJob | None:
        raise NotImplementedError


_BLOCK = re.compile(r"</?(p|div|h[1-6]|ul|ol|table|tr|section|article|blockquote)\b[^>]*>", re.I)


def html_to_text(text: str | None) -> str:
    if not text:
        return ""
    if "&lt;" in text:                        # Greenhouse double-escapes its HTML
        text = htmllib.unescape(text)
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<li\b[^>]*>", "\n- ", text, flags=re.I)
    text = _BLOCK.sub("\n\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = htmllib.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    item_gap = re.compile(r"^(- [^\n]*)\n\n(?=- )", re.M)   # no blank line between list items
    while item_gap.search(text):
        text = item_gap.sub(r"\1\n", text)
    return text.strip()


_MONEY = r"[$€£]\s?(\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?)\s?([kK])?"
_RANGE = re.compile(_MONEY + r"\s*(?:-|–|—|to)\s*" + _MONEY)


def parse_salary(text: str | None) -> tuple[int | None, int | None]:
    """First annual money range in the text. Hourly-looking amounts (< 1000) are ignored."""
    if not text:
        return None, None
    for m in _RANGE.finditer(text):
        lo, hi = _amount(m.group(1), m.group(2)), _amount(m.group(3), m.group(4))
        if lo >= 1000 and hi >= lo:
            return lo, hi
    return None, None


def _amount(num: str, k: str | None) -> int:
    if re.fullmatch(r"\d{1,3}(?:[,.]\d{3})+", num):
        val = float(re.sub(r"[,.]", "", num))
    else:
        val = float(num)
    return int(round(val * (1000 if k else 1)))


def iso_date(value) -> str | None:
    """Accepts ISO strings, epoch seconds or epoch milliseconds."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        secs = value / 1000 if value > 10**11 else value
        return datetime.fromtimestamp(secs, timezone.utc).date().isoformat()
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return str(value)[:10] or None


def remote_kind(*hints) -> str | None:
    """Map assorted remote/workplace fields to remote | hybrid | onsite."""
    text = " ".join(str(h) for h in hints if h not in (None, "", False)).lower()
    if "hybrid" in text:
        return "hybrid"
    if "remote" in text or any(h is True for h in hints):
        return "remote"
    if re.search(r"on-?site|in[- ]office|office", text):
        return "onsite"
    return None
