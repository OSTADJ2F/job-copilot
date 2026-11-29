"""Read the fields of any application page in a browser (Lever, Ashby, unknown sites)."""
from __future__ import annotations

from pathlib import Path

from .schema import Field, from_dicts

SCAN_JS = (Path(__file__).parent / "scan.js").read_text(encoding="utf-8")


def scan_page(page) -> list[Field]:
    return from_dicts(page.evaluate(SCAN_JS))


def scan_url(url: str, timeout_ms: int = 45000) -> list[Field]:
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
            return scan_page(page)
        finally:
            b.close()
