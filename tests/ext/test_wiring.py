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
    if (!opts) return toFrames(tabId, cmd, opts);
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


# ---- shortcuts and the right-click menu (Task 29)

def joined(page_for, dom_bundle, preset="manual", **extra):
    replies = {"ping": {"version": "x"}, "__preset": preset, "fill_plan": "computed", "link": {"found": False},
               "start_application": {"job_id": 42, "title": "Backend Developer", "company": "Acme"},
               "resume_diff": {"state": "ready", "changes": 0, "edits": [], "reorders": []},
               "digest": {"key": "url:jobs.lever.co/acme/1234", "cached": False, "found": True,
                          "digest": {"title": "Backend Developer", "company": "Acme"}}, **extra}
    p = page_for("lever_apply.html", LEVER)
    p.evaluate(FAKE_BACKGROUND_CHROME, replies)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(JOIN)
    p.add_script_tag(path=str(dom_bundle.parent / "content.js"))
    p.evaluate(PANEL)
    p.wait_for_function("window.__contentSent.some((m) => m.kind === 'signal' && m.form)", timeout=6000)
    p.wait_for_function("window.__pushes.some((m) => m.form && m.form.found)")
    return p


def shortcut(p, name):
    p.evaluate("(n) => window.__on.command[0](n, {id: 7})", name)


def menu(p, item):
    p.evaluate("(i) => window.__on.menu[0]({menuItemId: i, frameId: 0}, {id: 7})", item)


def posted(p, kind):
    return [m for m in p.evaluate("window.__posted") if m["type"] == kind]


def test_the_menu_items_are_made_for_editable_fields(page_for, dom_bundle):
    p = joined(page_for, dom_bundle)
    assert [(m["id"], m["title"], m["contexts"]) for m in p.evaluate("window.__menus")] == [
        ("jc-fill", "Fill this field", ["editable"]), ("jc-skip", "Skip this field", ["editable"]),
        ("jc-never", "Never fill this question", ["editable"])]


def test_scan_shortcut_sends_scan(page_for, dom_bundle):
    p = joined(page_for, dom_bundle)
    assert not p.evaluate("window.__pushes.at(-1).form.scanned")
    shortcut(p, "scan-page")
    p.wait_for_function("window.__pushes.at(-1).form.scanned && window.__pushes.at(-1).form.entries.length > 0")
    assert p.input_value("input[name=name]") == ""                        # Manual: read, nothing written


def test_fill_focused_uses_focused_field(page_for, dom_bundle):
    p = joined(page_for, dom_bundle)
    p.focus("input[name=email]")
    shortcut(p, "fill-focused")
    p.wait_for_function("document.querySelector('input[name=email]').value === 'v'")
    assert p.input_value("input[name=name]") == ""                        # that field only
    p.wait_for_function("window.__pushes.at(-1).form.entries.some((e) => e.status === 'filled')")   # the push after the write
    entries = p.evaluate("window.__pushes.at(-1).form.entries")
    assert [e["label"] for e in entries if e["status"] == "filled"] == ["Email"]


def test_stop_shortcut_toggles_stop_and_resume(page_for, dom_bundle):
    p = joined(page_for, dom_bundle)
    p.evaluate("() => window.__panelSays({kind: 'cmd', tabId: 7, action: 'scan'})")
    p.wait_for_function("window.__pushes.at(-1).form.scanned")
    # a fill held in flight: the frame's fill waits until __release
    p.evaluate("""() => { const send = chrome.tabs.sendMessage; window.__gate = new Promise((r) => { window.__release = r; });
      chrome.tabs.sendMessage = async (t, c, o) => { if (c.kind === 'fill') await window.__gate; return send(t, c, o); }; }""")
    p.evaluate("""() => { const o = window.__pushes.at(-1).form.entries.find((e) => e.status !== 'left');
      window.__panelSays({kind: 'cmd', tabId: 7, action: 'edit', ids: [o.id], value: 'Sam'});
      window.__panelSays({kind: 'cmd', tabId: 7, action: 'fill', ids: [o.id]}); }""")
    p.wait_for_function("window.__pushes.at(-1).form.run && window.__pushes.at(-1).form.run.kind === 'fill'")
    shortcut(p, "stop")
    p.wait_for_function("window.__pushes.at(-1).form.run && window.__pushes.at(-1).form.run.paused === true")
    p.evaluate("window.__release()")
    shortcut(p, "stop")                                                   # again: resume
    p.wait_for_function("!window.__pushes.at(-1).form.run || !window.__pushes.at(-1).form.run.paused")


def test_context_menu_fill_and_never(page_for, dom_bundle):
    p = joined(page_for, dom_bundle)
    p.click("input[name=email]", button="right")
    menu(p, "jc-fill")
    p.wait_for_function("document.querySelector('input[name=email]').value === 'v'")
    p.click("input[name=phone]", button="right")
    menu(p, "jc-never")
    p.wait_for_function("(window.__local.settings.rules || []).length === 1")
    (rule,) = p.evaluate("window.__local.settings.rules")
    assert rule["action"] == "never" and "phone" in rule["label"].lower() and "site" not in rule
    entries = {e["label"]: e for e in p.evaluate("window.__pushes.at(-1).form.entries")}
    phone = next(e for k, e in entries.items() if "phone" in k.lower())
    assert phone["skipped"] is True
    p.click("input[name=name]", button="right")
    menu(p, "jc-skip")
    p.wait_for_function("""window.__pushes.at(-1).form.entries.some((e) => e.label.toLowerCase().includes('name') && e.skipped)""")


def test_shortcuts_do_nothing_on_off_site(page_for, dom_bundle):
    p = joined(page_for, dom_bundle)
    p.evaluate("() => window.__panelSays({kind: 'settings_patch', patch: {scope: 'site', host: 'jobs.lever.co', patch: {enabled: false}}})")
    p.wait_for_function("window.__pushes.at(-1).behaviour.enabled === false")
    p.focus("input[name=email]")
    n = len(p.evaluate("window.__toFrames"))
    for name in ("scan-page", "fill-focused", "fill-selected", "stop"):
        shortcut(p, name)
    p.click("input[name=email]", button="right")
    menu(p, "jc-fill")
    p.wait_for_timeout(300)
    assert p.evaluate("window.__toFrames").__len__() == n and p.input_value("input[name=email]") == ""
    assert not p.evaluate("window.__pushes.at(-1).form && window.__pushes.at(-1).form.scanned")


def test_always_ask_writes_the_rule_and_makes_a_question(page_for, dom_bundle):
    p = joined(page_for, dom_bundle)
    p.evaluate("() => window.__panelSays({kind: 'cmd', tabId: 7, action: 'scan'})")
    # the posting's own read comes in after the scan and suggests the form again: wait for that to settle first
    p.wait_for_function("""window.__posted.filter((m) => m.type === 'fill_plan').length >= 2
      && window.__pushes.at(-1).form.entries.some((e) => e.status === 'suggested')
      && !window.__pushes.at(-1).form.entries.some((e) => e.status === 'suggesting')""")
    first = p.evaluate("window.__pushes.at(-1).form.entries.find((e) => e.status === 'suggested')")
    plans = p.evaluate("window.__posted.filter((m) => m.type === 'fill_plan').length")
    p.evaluate("(id) => window.__panelSays({kind: 'cmd', tabId: 7, action: 'ask_always', ids: [id]})", first["id"])
    p.wait_for_function("(id) => window.__pushes.at(-1).form.entries.find((e) => e.id === id).status === 'question'", arg=first["id"])
    (rule,) = p.evaluate("window.__local.settings.rules")
    assert rule["action"] == "ask" and rule["sig"] == first["sig"] and "site" not in rule
    assert p.evaluate("window.__posted.filter((m) => m.type === 'fill_plan').length") == plans   # no new plan for it


def test_a_restarted_worker_hears_again_what_each_frame_shows(page_for, dom_bundle):
    p = joined(page_for, dom_bundle)
    # the worker asked every tab's frames at its start (it may have been restarted with forms on screen)
    assert p.evaluate("window.__resignals") == [[7, {"kind": "resignal"}]]
    n = p.evaluate("window.__contentSent.filter((m) => m.kind === 'signal').length")
    p.evaluate("__toContent({kind: 'resignal'})")
    p.wait_for_function("(n) => window.__contentSent.filter((m) => m.kind === 'signal').length > n", arg=n, timeout=3000)


def test_an_embedded_form_follows_the_tab_sites_setting(browser, dom_bundle):
    # a Lever form embedded in a company's careers page: the site the user set Off is the company's (the tab's)
    ctx = browser.new_context()
    top, embed = "https://careers.acme.example/jobs/1234", LEVER
    body = (FIX / "forms" / "lever_apply.html").read_text(encoding="utf-8")
    ctx.route(top, lambda r: r.fulfill(status=200, content_type="text/html",
                                       body=f"<h1>Careers</h1><iframe src='{embed}' width=900 height=900></iframe>"))
    ctx.route(embed, lambda r: r.fulfill(status=200, content_type="text/html", body=body))
    try:
        p = ctx.new_page()
        p.goto(top)
        p.add_script_tag(path=str(dom_bundle))
        off = settings_for(p, "off", host="careers.acme.example")
        f = p.frame(url=embed)
        f.wait_for_load_state()
        f.evaluate(CONTENT_CHROME, {"settings": off})
        f.add_script_tag(path=str(dom_bundle.parent / "content.js"))
        f.wait_for_timeout(1500)                                   # past the watcher's quiet time
        assert f.evaluate("window.__msgs") == []
    finally:
        ctx.close()
