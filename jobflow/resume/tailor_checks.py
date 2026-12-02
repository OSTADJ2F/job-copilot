"""The code checks on Claude's tailoring edits (spec §6.4 step 4): only editable blocks change, each by at most 15%
of its length with its tabs and line breaks kept, no number the sources lack, and the whole résumé's length by 10%
at most. Reorders move bullets within one list only. Also the new terms of an edit, for the fact-check."""
import re

from jobflow.resume.blocks import Block

MAX_BLOCK_CHANGE, MAX_TOTAL_CHANGE = 0.15, 0.10
NUMBER = re.compile(r"\d+(?:[.,]\d+)?%?")
PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|percent\b|per\s+cent\b)", re.IGNORECASE)
THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
SEPARATOR = re.compile(r"[\t\n]")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")   # tabs and newlines are separators, not control characters
TERM = re.compile(r"[\w+#.]+")


def numbers(text: str) -> set[str]:
    """The numbers in `text`, normalized: "1,000,000" as "1000000", and "40 percent" or "40 %" as "40%"."""
    return set(NUMBER.findall(PERCENT.sub(r"\1%", THOUSANDS.sub("", text))))


def _terms(text: str) -> list[str]:
    """Words of 3+ letters, and tokens holding a digit, "+", "#" or "." ("C++", "C#", "Node.js", "k8s")."""
    out = []
    for token in TERM.findall(text):
        t = token.rstrip(".")
        if any(c.isalnum() for c in t) and (sum(c.isalpha() for c in t) >= 3
                                            or any(c.isdigit() or c in "+#." for c in t)):
            out.append(t)
    return out


def terms(text: str) -> set[str]:
    """The terms of `text`, case-folded."""
    return {t.casefold() for t in _terms(text)}


def new_terms(new: str, old: str, known: set[str]) -> list[str]:
    """The terms of `new` found in neither `old` nor `known` (case-folded terms of the résumé and the profile), in
    order, once each."""
    seen, out = known | terms(old), []
    for t in _terms(new):
        if t.casefold() not in seen:
            seen.add(t.casefold())
            out.append(t)
    return out


def _why(entry: dict | None, new: str, known: set[str], duplicate: bool) -> str | None:
    if entry is None:
        return "not a block of the résumé"
    if duplicate:
        return "a second edit of the same block"
    if entry.get("editable") is not True:
        return "the block is locked"
    old = entry["text"]
    if new == old:
        return "unchanged"
    if CONTROL.search(new):
        return "control characters"
    if SEPARATOR.findall(new) != SEPARATOR.findall(old):
        return "separators differ"
    change = abs(len(new) - len(old))
    if change > MAX_BLOCK_CHANGE * len(old):
        return f"length changed by {round(100 * change / max(len(old), 1))}% (limit 15%)"
    extra = sorted(numbers(new) - known)
    return f"new number: {', '.join(extra)}" if extra else None


def _trim_total(kept: list, blocks: dict, total: int, dropped: list) -> list:
    def delta(e: dict) -> int:
        return len(e["new_text"]) - len(blocks[e["block_id"]]["text"])

    while kept:
        net = sum(delta(e) for e in kept)
        if abs(net) <= MAX_TOTAL_CHANGE * total:
            break
        worst = max((e for e in kept if delta(e) * net > 0), key=lambda e: abs(delta(e)))
        kept = [e for e in kept if e is not worst]
        dropped.append({"block_id": worst["block_id"], "why": "the total length change was over 10%"})
    return kept


def check_edits(resume_map: dict, edits: list, profile_text: str, original_text: str) -> tuple[list, list]:
    """(kept, dropped). An edit {block_id, new_text, reason} is dropped, with its `why`, when it is malformed, names
    no block or one already edited, its block is locked, it changes nothing, it holds control characters, its tabs
    and line breaks differ from the block's, its length changes by more than 15%, or it holds a number found in
    neither the original résumé nor the profile. Then, while the kept edits change the length of the whole résumé
    (all its blocks: the map's `total_chars`, else the sum of its blocks' text) by more than 10% (the net change),
    the largest edit that adds to that change is dropped."""
    blocks = resume_map["blocks"]
    total = resume_map.get("total_chars") or sum(len(b["text"]) for b in blocks.values())
    known = numbers(original_text) | numbers(profile_text)
    kept, dropped = [], []
    for e in edits:
        bid = e.get("block_id") if isinstance(e, dict) else None
        new = e.get("new_text") if isinstance(e, dict) else None
        if isinstance(bid, str) and isinstance(new, str):
            why = _why(blocks.get(bid), new, known, any(k["block_id"] == bid for k in kept))
        else:
            why = "malformed edit"
        if why:
            dropped.append({"block_id": bid if isinstance(bid, str) else "", "why": why})
        else:
            kept.append({"block_id": bid, "new_text": new, "reason": str(e.get("reason") or "")})
    kept = _trim_total(kept, blocks, total, dropped)
    return kept, dropped


def effective_map(rmap: dict, blocks: list[Block]) -> dict:
    """The map with each block's list and paragraph, and `total_chars`: the length of all the résumé's blocks.
    A block stays editable only while the résumé still has it with the same text: a map made by older block code
    can name other blocks."""
    found = {b.id: b for b in blocks}
    out = {}
    for bid, entry in rmap["blocks"].items():
        b = found.get(bid)
        out[bid] = {**entry, "editable": b is not None and b.text == entry["text"] and entry["editable"] is True,
                    "list": b.list_id if b else None, "para": b.para if b else None}
    return {**rmap, "blocks": out, "total_chars": sum(len(b.text) for b in blocks)}


def check_reorders(resume_map: dict, reorders: list) -> tuple[list, list]:
    """(kept, dropped) reorders. A reorder lists editable bullets of one list (per effective_map) in their new
    order, each paragraph once and in no earlier reorder. One that changes no order is left out."""
    blocks = resume_map["blocks"]
    kept, dropped, moved = [], [], set()
    for ids in reorders:
        valid = isinstance(ids, list) and all(isinstance(i, str) for i in ids)
        if valid and len(ids) < 2:
            continue
        entries = [blocks.get(i) for i in ids] if valid else [None]
        paras = [e.get("para") for e in entries if e]
        if None in entries:
            why = "a reorder names an unknown block"
        elif not all(e["editable"] for e in entries):
            why = "a reorder moves a locked block"
        elif len({e.get("list") for e in entries}) != 1 or entries[0].get("list") is None:
            why = "a reorder may only move bullets of one list"
        elif len(set(paras)) < len(paras):
            why = "a reorder names a bullet twice"
        elif moved & set(paras):
            why = "a bullet is in two reorders"
        else:
            if paras != sorted(paras):
                kept.append(list(ids))
                moved |= set(paras)
            continue
        dropped.append({"block_id": ",".join(map(str, ids)) if isinstance(ids, list) else str(ids), "why": why})
    return kept, dropped
