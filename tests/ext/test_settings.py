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
