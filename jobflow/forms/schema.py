"""One application form = a list of Fields, from an ATS API or a scan of the page."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

TYPES = {"text", "textarea", "select", "multiselect", "combobox", "radio", "checkbox", "file"}


@dataclass
class Field:
    key: str
    label: str
    type: str
    required: bool = False
    options: list = field(default_factory=list)
    selector: str | None = None     # CSS selector; None = find by label at fill time

    def to_dict(self) -> dict:
        return asdict(self)


def from_dicts(rows: list[dict]) -> list[Field]:
    out = []
    for r in rows:
        t = r.get("type") if r.get("type") in TYPES else "text"
        out.append(Field(key=str(r.get("key") or r.get("label")), label=r.get("label") or "", type=t,
                         required=bool(r.get("required")), options=list(r.get("options") or []),
                         selector=r.get("selector")))
    return out


def save(path: Path, fields: list[Field]) -> None:
    Path(path).write_text(json.dumps([f.to_dict() for f in fields], ensure_ascii=False, indent=1), encoding="utf-8")


def load(path: Path) -> list[Field]:
    return from_dicts(json.loads(Path(path).read_text(encoding="utf-8")))
