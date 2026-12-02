import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "extension"
FIX = ROOT / "tests" / "fixtures"


@pytest.fixture(scope="session")
def dom_bundle():
    r = subprocess.run("npm --prefix extension run build:test", cwd=ROOT, shell=True,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return EXT / "test-dist" / "dom.js"


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        yield b
        b.close()


@pytest.fixture
def page_for(browser, dom_bundle):
    ctx = browser.new_context()

    def make(name, url="https://site.test/"):
        path = FIX / "ext" / name
        if not path.exists():
            path = FIX / "forms" / name
        body = path.read_text(encoding="utf-8")
        ctx.route(url, lambda r: r.fulfill(status=200, content_type="text/html", body=body))
        page = ctx.new_page()
        page.goto(url)
        page.add_script_tag(path=str(dom_bundle))
        return page

    yield make
    ctx.close()
