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


@pytest.fixture
def panel_page(browser, dom_bundle):
    """The panel as the gallery mounts it: `panel_page("empty")` opens gallery.html?state=empty, whose fake
    chrome.runtime.connect replays that canned PanelPush and records what the panel posts in window.__sent.
    `kit=True` also renders the component kit (#kit)."""
    ctx = browser.new_context()
    files = {"gallery.html": EXT / "src" / "dev" / "gallery.html", "gallery.js": EXT / "test-dist" / "gallery.js",
             "panel.js": EXT / "test-dist" / "panel.js", "tokens.css": EXT / "src" / "ui" / "tokens.css"}
    types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}

    def serve(route):
        name = route.request.url.split("?", 1)[0].rsplit("/", 1)[-1]
        path = files.get(name)
        if path is None:
            return route.fulfill(status=404, body="")
        route.fulfill(status=200, content_type=types[path.suffix], body=path.read_text(encoding="utf-8"))

    ctx.route("https://panel.test/**", serve)

    def make(state, kit=False):
        page = ctx.new_page()
        page.goto(f"https://panel.test/gallery.html?state={state}{'&kit=1' if kit else ''}")
        page.wait_for_selector("#app", state="attached", timeout=5000)
        page.wait_for_function("window.__sent.length > 0", timeout=5000)     # the hello, so the push is on its way
        return page

    yield make
    ctx.close()
