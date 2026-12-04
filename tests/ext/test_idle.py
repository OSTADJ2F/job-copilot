"""Idle cost (Task 34): on a page with no job form the content script does next to nothing, and on a site that is
Off it watches nothing at all."""
from tests.ext.conftest import FIX

FAKE_CHROME = """(settings) => { window.__msgs = []; window.__listeners = [];
  window.__observed = 0;
  const observe = MutationObserver.prototype.observe;
  // only the content script's own observers count (Playwright's injected script starts one of its own)
  MutationObserver.prototype.observe = function (...a) {
    if ((new Error().stack || '').includes('content.js')) window.__observed++;
    return observe.apply(this, a); };
  window.chrome = { runtime: {
    sendMessage: (m) => { window.__msgs.push(m); return Promise.resolve(m.kind === 'frame' ? 0 : undefined); },
    onMessage: { addListener: (f) => window.__listeners.push(f) } },
    storage: { local: { get: async () => (settings ? {settings} : {}) }, onChanged: { addListener: () => {} } } }; }"""


def content_page(browser, dom_bundle, settings=None, url="https://news.example.test/story"):
    ctx = browser.new_context()
    body = (FIX / "ext" / "plain_article.html").read_text(encoding="utf-8")
    ctx.route(url, lambda r: r.fulfill(status=200, content_type="text/html", body=body))
    p = ctx.new_page()
    p.goto(url)
    p.evaluate(FAKE_CHROME, settings)
    p.add_script_tag(path=str(dom_bundle.parent / "content.js"))
    return ctx, p


MUTATE = """async () => { for (let i = 0; i < 200; i++) {
    const d = document.createElement('div'); d.textContent = 'item ' + i; document.body.append(d);
    if (i % 20 === 0) await new Promise((r) => setTimeout(r, 30)); } }"""


def test_non_job_page_does_no_work(browser, dom_bundle):
    ctx, p = content_page(browser, dom_bundle)
    try:
        p.wait_for_timeout(800)
        p.evaluate(MUTATE)
        p.wait_for_timeout(1500)
        signals = [m for m in p.evaluate("window.__msgs") if m["kind"] == "signal"]
        assert len(signals) <= 1 and not any(s.get("form") for s in signals)
        assert p.evaluate("document.querySelector('jc-overlay')") is None
        assert p.evaluate("document.querySelectorAll('[data-jc-id]').length") == 0
        assert p.evaluate("window.__observed") >= 1                       # the spy sees an On site's watcher
    finally:
        ctx.close()


def test_off_site_has_no_observers(browser, dom_bundle):
    off = {"v": 1, "sites": {"news.example.test": {"enabled": False}}}
    ctx, p = content_page(browser, dom_bundle, off)
    try:
        p.wait_for_timeout(800)
        p.evaluate(MUTATE)
        p.wait_for_timeout(500)
        assert p.evaluate("window.__observed") == 0
        assert [m["kind"] for m in p.evaluate("window.__msgs") if m["kind"] in ("signal", "page")] == []
    finally:
        ctx.close()
