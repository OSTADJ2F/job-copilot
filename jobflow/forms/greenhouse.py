"""Greenhouse publishes each job's application questions through its public API."""
from __future__ import annotations

import httpx

from .schema import Field

_TYPES = {"input_text": "text", "textarea": "textarea", "input_file": "file",
          "multi_value_single_select": "combobox", "multi_value_multi_select": "combobox",
          "input_hidden": None}
# Greenhouse offers "paste your résumé" next to the upload; the upload is enough
_SKIP = {"resume_text", "cover_letter_text"}


def questions_url(slug: str, job_id: str) -> str:
    return f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{job_id}?questions=true"


def fields_from_api(data: dict) -> list[Field]:
    groups = list(data.get("questions") or []) + list(data.get("location_questions") or [])
    for c in data.get("compliance") or []:          # EEO questions
        groups += c.get("questions") or []
    out = []
    for q in groups:
        for f in q.get("fields") or []:
            t = _TYPES.get(f.get("type"), "text")
            if t is None or f.get("name") in _SKIP:
                continue
            out.append(Field(key=f["name"], label=(q.get("label") or "").strip(), type=t,
                             required=bool(q.get("required")),
                             options=[v.get("label", "") for v in f.get("values") or []],
                             # multi-selects are named "question_1[]" but the input's id has no brackets
                             selector=f'[id="{f["name"].removesuffix("[]")}"]' if f["name"].endswith("[]")
                             else f"#{f['name']}"))
    return out


def merge_page_fields(api: list[Field], page: list[Field], absent: set[str]) -> list[Field]:
    """The hosted form shows fields the API leaves out (phone country, city, education) and drops some
    it lists (a plain "location" box). Keep the API fields that are on the page, then add the rest."""
    known = {f.selector for f in api}
    return [f for f in api if f.selector not in absent] + [f for f in page if f.selector not in known]


def fetch_fields(slug: str, job_id: str, client: httpx.Client) -> list[Field]:
    r = client.get(questions_url(slug, job_id))
    r.raise_for_status()
    return fields_from_api(r.json())
