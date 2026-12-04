S = "__jc.settings"


def test_defaults_are_manual(page_for):
    p = page_for("plain_article.html")
    assert p.evaluate(f"{S}.resolve({S}.DEFAULTS, 'acme.com')") == {
        "enabled": True, "postings": "auto", "scan": "manual", "suggest": "auto", "fill": "manual",
        "pageChanges": "notify", "replacePrefilled": False, "tailor": "auto", "attachResume": "manual",
        "coverLetter": "manual", "restoreAfterParser": "ask", "pauseWhenTyping": True}
    assert p.evaluate(f"{S}.presetOf({S}.resolve({S}.DEFAULTS, 'x'))") == "manual"


def test_presets_round_trip_and_custom(page_for):
    p = page_for("plain_article.html")
    for name, fill, scan, pc in [("assist", "manual", "auto", "suggest"), ("auto", "auto", "auto", "suggest")]:
        b = p.evaluate(f"(n) => {S}.withPreset({S}.DEFAULTS.defaults, n)", name)
        assert (b["fill"], b["scan"], b["pageChanges"]) == (fill, scan, pc)
        assert p.evaluate(f"(b) => {S}.presetOf(b)", b) == name
    off = p.evaluate(f"{S}.withPreset({S}.DEFAULTS.defaults, 'off')")
    assert off["enabled"] is False and p.evaluate(f"(b) => {S}.presetOf(b)", off) == "off"
    custom = p.evaluate(f"({{...{S}.DEFAULTS.defaults, fill: 'auto'}})")
    assert p.evaluate(f"(b) => {S}.presetOf(b)", custom) == "custom"


def test_site_override_and_reset(page_for):
    p = page_for("plain_article.html")
    s = p.evaluate(f"{S}.applyPatch({S}.DEFAULTS, {{scope: 'preset', host: 'a.com', preset: 'auto'}})")
    assert p.evaluate(f"(s) => {S}.resolve(s, 'a.com').fill", s) == "auto"
    assert p.evaluate(f"(s) => {S}.resolve(s, 'b.com').fill", s) == "manual"
    s = p.evaluate(f"(s) => {S}.applyPatch(s, {{scope: 'site', host: 'a.com', patch: 'reset'}})", s)
    assert s["sites"] == {}


def test_clean_tolerates_garbage(page_for):
    p = page_for("plain_article.html")
    d = p.evaluate(f"{S}.DEFAULTS")
    assert p.evaluate(f"{S}.clean(null)") == d
    assert p.evaluate(f"{S}.clean({{v: 1, defaults: {{fill: 'always'}}, sites: 3, ui: {{badges: 'x'}}}})") == d


def test_from_legacy_keeps_only_postings_off(page_for):
    p = page_for("plain_article.html")
    got = p.evaluate(f"{S}.fromLegacy({{'a.com': {{auto_digest: false, auto_fill: false}}, 'b.com': {{auto_fill: true}}}})")
    assert got == {"a.com": {"postings": "manual"}}


def test_rules_add_and_remove(page_for):
    p = page_for("plain_article.html")
    r = {"sig": "s1", "label": "Gender", "action": "never"}
    s = p.evaluate(f"(r) => {S}.applyPatch({S}.DEFAULTS, {{scope: 'rule', add: r}})", r)
    assert s["rules"] == [r]
    s = p.evaluate(f"(s) => {S}.applyPatch(s, {{scope: 'rule', remove: {{sig: 's1'}}}})", s)
    assert s["rules"] == []


# ---- Task 2: the store over extension storage

FAKE = """() => { window.fakeArea = () => { const m = new Map(); const subs = [];
  return { m, get: async (k) => structuredClone(m.get(k)),
    set: async (k, v) => { m.set(k, structuredClone(v)); for (const cb of subs) cb(k, structuredClone(v)); },
    subscribe: (cb) => { subs.push(cb); } }; };
  window.A = { local: fakeArea(), session: fakeArea() }; }"""


def store_page(page_for):
    p = page_for("plain_article.html")
    p.evaluate(FAKE)
    return p


def new_store(p, legacy="async () => ({})"):
    p.evaluate(f"async () => {{ window.st = new __jc.bgSettings.SettingsStore(A.local, A.session, {legacy}); await st.ready(); }}")


def test_store_defaults_then_patch_persists(page_for):
    p = store_page(page_for)
    new_store(p)
    assert p.evaluate("st.behaviour('a.com').fill") == "manual"
    p.evaluate("() => st.patch({scope: 'preset', host: 'a.com', preset: 'auto'})")
    new_store(p)
    assert p.evaluate("st.behaviour('a.com').fill") == "auto"


def test_migration_runs_once(page_for):
    p = store_page(page_for)
    new_store(p, "async () => ({'a.com': {auto_digest: false}})")
    assert p.evaluate("st.behaviour('a.com').postings") == "manual"
    assert p.evaluate("st.all().migrated") is True
    new_store(p, "async () => { throw new Error('down') }")
    assert p.evaluate("st.behaviour('a.com').postings") == "manual"
    assert p.evaluate("st.all().migrated") is True


def test_migration_failure_retries(page_for):
    p = store_page(page_for)
    new_store(p, "async () => { throw new Error('down') }")
    assert p.evaluate("st.all().migrated") is False
    assert p.evaluate("st.behaviour('a.com').postings") == "auto"
    new_store(p, "async () => ({'a.com': {auto_digest: false}})")
    assert p.evaluate("st.all().migrated") is True
    assert p.evaluate("st.behaviour('a.com').postings") == "manual"


def test_change_elsewhere_fires_onChange(page_for):
    p = store_page(page_for)
    new_store(p)
    p.evaluate("() => { window.fired = 0; st.onChange(() => fired++); }")
    p.evaluate("""async () => { const s = __jc.settings.applyPatch(__jc.settings.DEFAULTS,
        {scope: 'preset', host: 'a.com', preset: 'assist'}); await A.local.set('settings', s); }""")
    assert p.evaluate("fired") == 1
    assert p.evaluate("st.behaviour('a.com').scan") == "auto"
    p.evaluate("() => st.patch({scope: 'onboarded'})")
    assert p.evaluate("fired") == 2                 # own patch: once, not again for its own write


def test_pause_is_per_tab(page_for):
    p = store_page(page_for)
    new_store(p)
    p.evaluate("() => st.setPaused(1, true)")
    assert p.evaluate("st.paused(1)") is True
    assert p.evaluate("st.paused(2)") is False
    new_store(p)
    assert p.evaluate("st.paused(1)") is True
    p.evaluate("() => st.forgetTab(1)")
    assert p.evaluate("st.paused(1)") is False


def test_watchBehaviour_calls_now_and_on_change(page_for):
    p = store_page(page_for)
    p.evaluate("""() => { window.got = [];
        __jc.contentSettings.watchBehaviour('a.com', (b, ui) => got.push([b.fill, ui.badges]), A.local); }""")
    p.wait_for_function("got.length === 1")
    assert p.evaluate("got") == [["manual", "focus"]]
    p.evaluate("""async () => { await A.local.set('settings', __jc.settings.applyPatch(__jc.settings.DEFAULTS,
        {scope: 'site', host: 'a.com', patch: {fill: 'auto'}})); }""")
    assert p.evaluate("got[got.length - 1]") == ["auto", "focus"]


def test_a_helper_without_the_old_settings_counts_as_migrated(page_for):
    p = store_page(page_for)
    new_store(p, "async () => { throw Object.assign(new Error('bad_request: unknown message type: site_settings'), {code: 'bad_request'}) }")
    assert p.evaluate("st.all().migrated") is True                   # nothing to move over, ever: not asked again
    p2 = store_page(page_for)
    new_store(p2, "async () => { throw Object.assign(new Error('helper_disconnected: not connected'), {code: 'helper_disconnected'}) }")
    assert p2.evaluate("st.all().migrated") is False                 # only not there yet: tried again later
