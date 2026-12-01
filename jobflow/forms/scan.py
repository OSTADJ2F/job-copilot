"""Read the fields of any application page in a browser (Lever, Ashby, unknown sites)."""
from __future__ import annotations

from pathlib import Path

from .schema import Field, from_dicts

SCAN_JS = (Path(__file__).parent / "scan.js").read_text(encoding="utf-8")


def scan_page(page) -> list[Field]:
    return from_dicts(page.evaluate(SCAN_JS))


def read_eeo_options(page, fields: list[Field]) -> list[Field]:
    """Custom dropdowns load their options only when opened. For equal-opportunity questions (short,
    fixed lists) open each one and read them, so "decline" can be found. Search lists (schools, cities)
    are left alone: a partial list would make the real answer look unavailable."""
    from .resolver import EEO
    for f in fields:
        if f.type != "combobox" or f.options or not f.selector or not EEO.search(f.label):
            continue
        try:
            box = page.locator(f.selector).first
            box.click(timeout=3000)
            page.wait_for_timeout(400)
            lb = box.get_attribute("aria-controls") or box.get_attribute("aria-owns")
            opts = page.locator(f"[id='{lb}'] [role=option]") if lb else page.locator("[role=option]")
            f.options = [t.strip() for t in opts.all_inner_texts() if t.strip()]
            box.press("Escape")
        except Exception:
            continue
    return fields


def scan_url(url: str, timeout_ms: int = 45000) -> list[Field]:
    return inspect_url(url, [], timeout_ms)[0]


def inspect_url(url: str, selectors: list[str], timeout_ms: int = 45000) -> tuple[list[Field], set[str]]:
    """The page's fields, and which of `selectors` match nothing on it."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = b.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass   # busy pages never go idle; the form is usually there by now
            absent = set()
            for s in selectors:
                try:
                    if not page.locator(s).count():
                        absent.add(s)
                except Exception:
                    absent.add(s)
            return read_eeo_options(page, scan_page(page)), absent
        finally:
            b.close()
