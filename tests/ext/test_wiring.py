"""The real content and background scripts wired together (a fake `chrome`): the site's settings reach the content script
without a reload, Off starts nothing, and in Manual nothing is planned or filled until the user says so."""
from tests.ext.bg_harness import FAKE_BACKGROUND_CHROME, PANEL
from tests.ext.conftest import FIX

LEVER = "https://jobs.lever.co/acme/1234/apply"

# The content script alone, with storage: `window.__store` is what storage.local holds; __setStore writes and tells.
CONTENT_CHROME = """(stored) => { window.__msgs = []; window.__listeners = []; window.__store = stored; const changed = [];
  window.__setStore = (k, v) => { window.__store[k] = v; changed.forEach((f) => f({[k]: {newValue: v}}, 'local')); };
  window.chrome = {
    runtime: { sendMessage: (m) => { window.__msgs.push(m); return Promise.resolve(m.kind === 'frame' ? 0 : undefined); },
      onMessage: { addListener: (f) => window.__listeners.push(f) } },
    storage: { local: { get: async (k) => (k in window.__store ? {[k]: window.__store[k]} : {}) },
      onChanged: { addListener: (f) => changed.push(f) } } }; }"""

# Both scripts on one page: the content script's messages go to the background's listeners (from tab 7, frame 0), the
# background's frame commands to the content script's listeners.
JOIN = """() => {
  const on = window.__on;   // the background's listeners, from FAKE_BACKGROUND_CHROME
  const content = window.__contentListeners = [];
  const deliver = (list, m, sender) => new Promise((res) => {
    let done = false;
    const reply = (v) => { if (!done) { done = true; res(v); } };
    const r = list[0] ? list[0](m, sender, reply) : undefined;
    if (r !== true) setTimeout(() => reply(undefined), 0);
  });
  window.__contentSent = [];
  window.__toContent = (m) => deliver(content, m, {});
  chrome.runtime.sendMessage = (m) => { window.__contentSent.push(m);
    return deliver(on.message, m, {tab: {id: 7, url: location.href}, frameId: 0}); };
  const toFrames = chrome.tabs.sendMessage;
  chrome.tabs.sendMessage = async (tabId, cmd, opts) => {
    if (cmd.kind !== 'scan' && cmd.kind !== 'describe') window.__toFrames.push([tabId, opts.frameId, cmd]);
    return opts.frameId === 0 ? deliver(content, cmd, {}) : toFrames(tabId, cmd, opts);
  };
  chrome.runtime.onMessage = { addListener: (f) => content.push(f) };   // what the content script adds from here on
}"""


def settings_for(p, preset, host="jobs.lever.co"):
    return p.evaluate("""([preset, host]) => { const S = __jc.settings;
      return S.applyPatch(S.DEFAULTS, {scope: 'preset', host, preset}); }""", [preset, host])


def content_page(browser, dom_bundle, preset):
    """The real content script on Lever's apply page, the site set to `preset` before it loads."""
    ctx = browser.new_context()
    body = (FIX / "forms" / "lever_apply.html").read_text(encoding="utf-8")
    ctx.route(LEVER, lambda r: r.fulfill(status=200, content_type="text/html", body=body))
    p = ctx.new_page()
    p.goto(LEVER)
    p.add_script_tag(path=str(dom_bundle))
    p.evaluate(CONTENT_CHROME, {"settings": settings_for(p, preset)})
    p.add_script_tag(path=str(dom_bundle.parent / "content.js"))
    return ctx, p


def change_the_page(p):
    p.evaluate("""() => document.querySelector('form, body').insertAdjacentHTML('beforeend',
        '<label>Pronouns <input name=pronouns></label>')""")


def test_off_site_starts_nothing(browser, dom_bundle):
    ctx, p = content_page(browser, dom_bundle, "off")
    try:
        p.wait_for_timeout(1500)                                   # past the watcher's quiet time and the posting read
        change_the_page(p)
        p.fill("input[name=name]", "Sam")
        p.click("input[name=name]")
        p.wait_for_timeout(1200)
        assert p.evaluate("window.__msgs") == []                   # nothing at all: no signal, no frame, no activity
        assert p.evaluate("document.querySelectorAll('[data-jc-id]').length") == 0
        # a command from the background is refused too: an Off site reads and writes nothing
        assert p.evaluate("([c]) => new Promise((r) => window.__listeners[0](c, {}, r))",
                          [{"kind": "scan", "scope": "all", "probe": False}]) is None
    finally:
        ctx.close()


def test_storage_change_reaches_content_without_reload(browser, dom_bundle):
    ctx, p = content_page(browser, dom_bundle, "off")
    try:
        p.wait_for_timeout(1200)
        assert p.evaluate("window.__msgs") == []
        p.evaluate("(s) => window.__setStore('settings', s)", settings_for(p, "manual"))   # the user turns the site on
        p.wait_for_function("window.__msgs.some((m) => m.kind === 'signal' && m.form)", timeout=6000)
        p.evaluate("(s) => window.__setStore('settings', s)", settings_for(p, "off"))      # and off again
        p.wait_for_timeout(100)
        n = len(p.evaluate("window.__msgs"))
        change_the_page(p)
        p.click("input[name=name]")
        p.wait_for_timeout(1200)
        assert len(p.evaluate("window.__msgs")) == n                # stopped: no signal, no activity
    finally:
        ctx.close()


def test_manual_end_to_end(page_for, dom_bundle):
    replies = {"ping": {"version": "x"}, "__preset": "manual", "fill_plan": "computed", "link": {"found": False},
               "start_application": {"job_id": 42, "title": "Backend Developer", "company": "Acme"},
               "digest": {"key": "url:jobs.lever.co/acme/1234", "cached": False, "found": True,
                          "digest": {"title": "Backend Developer", "company": "Acme"}},
               "resume_diff": {"state": "ready", "changes": 0, "edits": [], "reorders": []}}
    p = page_for("lever_apply.html", LEVER)
    p.evaluate(FAKE_BACKGROUND_CHROME, replies)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(JOIN)
    p.add_script_tag(path=str(dom_bundle.parent / "content.js"))
    p.evaluate(PANEL)
    p.wait_for_function("window.__contentSent.some((m) => m.kind === 'signal' && m.form)", timeout=6000)
    p.wait_for_function("window.__pushes.some((m) => m.form && m.form.found)")
    p.wait_for_timeout(500)
    posted = lambda: [m["type"] for m in p.evaluate("window.__posted")]   # noqa: E731
    # Manual: the form is found, and nothing is planned or written
    assert "fill_plan" not in posted() and "start_application" not in posted()
    assert p.input_value("input[name=name]") == ""
    push = p.evaluate("window.__pushes.at(-1)")
    assert push["form"]["found"] and not push["form"]["scanned"] and push["paused"] is False
    assert push["behaviour"]["scan"] == "manual"
    # the panel's Scan: read, linked, suggested; still nothing written
    p.evaluate("() => window.__panelSays({kind: 'cmd', tabId: 7, action: 'scan'})")
    p.wait_for_function("window.__posted.some((m) => m.type === 'fill_plan')")
    p.wait_for_function("""window.__pushes.at(-1).form && window.__pushes.at(-1).form.entries.length
        && window.__pushes.at(-1).form.entries.some((e) => e.status === 'suggested')""")
    assert "start_application" in posted()
    assert p.input_value("input[name=name]") == ""
    assert not [c for _, _, c in p.evaluate("window.__toFrames") if c["kind"] == "fill"]
    # Fill all fills
    p.evaluate("() => window.__panelSays({kind: 'cmd', tabId: 7, action: 'fill_all'})")
    p.wait_for_function("document.querySelector('input[name=name]').value === 'v'")
    # the panel's Pause tab and mode are settings
    p.evaluate("() => window.__panelSays({kind: 'cmd', tabId: 7, action: 'pause_tab'})")
    p.wait_for_function("window.__pushes.at(-1).paused === true")
    assert p.evaluate("window.__stored.paused") == [7]
    p.evaluate("() => window.__panelSays({kind: 'cmd', tabId: 7, action: 'set_mode', mode: 'auto'})")
    p.wait_for_function("window.__pushes.at(-1).behaviour.fill === 'auto'")
    assert p.evaluate("window.__local.settings.sites['jobs.lever.co'].fill") == "auto"
    p.evaluate("() => window.__panelSays({kind: 'settings_patch', patch: {scope: 'site', host: 'jobs.lever.co', patch: {enabled: false}}})")
    p.wait_for_function("window.__pushes.at(-1).behaviour.enabled === false")
