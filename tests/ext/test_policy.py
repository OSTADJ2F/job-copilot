import pytest

EVENTS = ["form_seen", "fields_added", "scan_done", "suggest_done", "resume_ready", "cover_ready"]


def ent(id, status="suggested", owner="none", empty=True, skipped=False, selected=True, autoFilled=False, hasValue=True):
    return {"id": id, "frame": 0, "status": status, "owner": owner, "empty": empty, "skipped": skipped,
            "selected": selected, "autoFilled": autoFilled, "hasValue": hasValue, "category": "contact"}


def ledger(*entries, resume=True, cover=True):
    return {"scanned": True, "resumeField": resume, "coverField": cover, "entries": list(entries)}


def decide(p, preset, event, l, paused=False, patch=None):
    return p.evaluate("""([preset, e, l, paused, patch]) => {
        const b = {...__jc.settings.withPreset(__jc.settings.DEFAULTS.defaults, preset), ...(patch || {})};
        return __jc.policy.decide(b, paused, e, l); }""", [preset, event, l, paused, patch or {}])


@pytest.mark.parametrize("preset", ["manual", "assist"])
def test_manual_and_assist_never_write_by_themselves(page_for, preset):          # G1
    p = page_for("plain_article.html")
    for kind in EVENTS:
        for origin in ["form", "fresh"]:
            e = {"kind": kind, "fresh": 3, "ids": ["a"], "origin": origin, "user": False}
            cmds = [c["do"] for c in decide(p, preset, e, ledger(ent("a")), patch={"pageChanges": "fill"})]
            assert not {"fill", "attach_resume", "deliver_cover"} & set(cmds), (kind, origin, cmds)


TABLE = [
    # preset, patch, event, expected
    ("manual", {}, {"kind": "form_seen", "fresh": 14}, [{"do": "notify", "what": "form", "count": 14}]),
    ("assist", {}, {"kind": "form_seen", "fresh": 14}, [{"do": "scan", "scope": "all", "probe": False}]),
    ("manual", {"pageChanges": "ignore"}, {"kind": "fields_added", "fresh": 3}, []),
    ("manual", {}, {"kind": "fields_added", "fresh": 3}, [{"do": "notify", "what": "fresh", "count": 3}]),
    ("assist", {}, {"kind": "fields_added", "fresh": 3}, [{"do": "scan", "scope": "fresh", "probe": False}]),
    ("manual", {}, {"kind": "scan_done", "ids": ["a"], "origin": "form", "user": True}, [{"do": "suggest", "ids": ["a"]}]),
    ("manual", {"suggest": "manual"}, {"kind": "scan_done", "ids": ["a"], "origin": "form", "user": True}, []),
    ("assist", {}, {"kind": "scan_done", "ids": ["a"], "origin": "form", "user": False}, [{"do": "suggest", "ids": ["a"]}]),
    ("assist", {"pageChanges": "notify"}, {"kind": "scan_done", "ids": ["a"], "origin": "fresh", "user": False}, []),
    ("assist", {}, {"kind": "scan_done", "ids": ["a"], "origin": "fresh", "user": False}, [{"do": "suggest", "ids": ["a"]}]),
    ("auto", {}, {"kind": "suggest_done", "ids": ["a"], "origin": "form", "user": True}, []),
    ("auto", {}, {"kind": "suggest_done", "ids": ["a"], "origin": "form", "user": False},
     [{"do": "fill", "ids": ["a"], "explicit": False, "auto": True}]),
    ("auto", {}, {"kind": "suggest_done", "ids": ["a"], "origin": "fresh", "user": False}, []),
    ("auto", {"pageChanges": "fill"}, {"kind": "suggest_done", "ids": ["a"], "origin": "fresh", "user": False},
     [{"do": "fill", "ids": ["a"], "explicit": False, "auto": True}]),
    ("auto", {}, {"kind": "suggest_done", "ids": [], "origin": "form", "user": False}, []),
    ("auto", {}, {"kind": "resume_ready"}, [{"do": "attach_resume"}]),
    ("auto", {}, {"kind": "cover_ready"}, [{"do": "deliver_cover"}]),
    ("manual", {}, {"kind": "user", "action": "scan"}, [{"do": "scan", "scope": "all", "probe": True}]),
    ("manual", {}, {"kind": "user", "action": "scan_fresh"}, [{"do": "scan", "scope": "fresh", "probe": True}]),
    ("manual", {}, {"kind": "user", "action": "suggest", "ids": ["a"]}, [{"do": "suggest", "ids": ["a"]}]),
    ("manual", {}, {"kind": "user", "action": "fill", "ids": ["u"]}, [{"do": "fill", "ids": ["u"], "explicit": True, "auto": False}]),
]


@pytest.mark.parametrize("preset, patch, event, expected", TABLE)
def test_policy_table(page_for, preset, patch, event, expected):
    p = page_for("plain_article.html")
    l = ledger(ent("a"), ent("u", owner="user", empty=False))
    assert decide(p, preset, event, l, patch=patch) == expected


def test_resume_and_cover_need_their_field(page_for):
    p = page_for("plain_article.html")
    l = ledger(ent("a"), resume=False, cover=False)
    assert decide(p, "auto", {"kind": "resume_ready"}, l) == []
    assert decide(p, "auto", {"kind": "cover_ready"}, l) == []


def test_user_suggest_defaults_to_entries_without_a_suggestion(page_for):
    p = page_for("plain_article.html")
    l = ledger(ent("a", status="scanned", hasValue=False), ent("b"), ent("c", status="scanned", hasValue=False),
               ent("d", status="left", hasValue=False))
    assert decide(p, "manual", {"kind": "user", "action": "suggest"}, l) == [{"do": "suggest", "ids": ["a", "c"]}]


def test_auto_fills_only_empty_untouched_once(page_for):
    p = page_for("plain_article.html")
    l = ledger(ent("in"), ent("user", owner="user"), ent("site", owner="site", empty=False), ent("skip", skipped=True),
               ent("again", autoFilled=True), ent("full", empty=False), ent("novalue", hasValue=False),
               ent("asked", status="question", hasValue=False))
    ids = [e["id"] for e in l["entries"]]
    e = {"kind": "suggest_done", "ids": ids, "origin": "form", "user": False}
    assert decide(p, "auto", e, l) == [{"do": "fill", "ids": ["in"], "explicit": False, "auto": True}]
    got = decide(p, "auto", e, l, patch={"replacePrefilled": True})
    assert got == [{"do": "fill", "ids": ["in", "site"], "explicit": False, "auto": True}]


def test_added_fields_never_name_handled_ones(page_for):                          # G6
    p = page_for("plain_article.html")
    l = ledger(ent("old", status="filled", owner="extension", empty=False), ent("new", status="scanned", hasValue=False))
    for preset in ["manual", "assist", "auto"]:
        for c in decide(p, preset, {"kind": "fields_added", "fresh": 1}, l, patch={"pageChanges": "fill"}):
            assert c == {"do": "scan", "scope": "fresh", "probe": False} or c["do"] == "notify"
    got = decide(p, "auto", {"kind": "scan_done", "ids": ["new"], "origin": "fresh", "user": False}, l, patch={"pageChanges": "fill"})
    assert got == [{"do": "suggest", "ids": ["new"]}]


def test_paused_or_off_yields_nothing_for_page_events(page_for):
    p = page_for("plain_article.html")
    l = ledger(ent("a"))
    for kind in EVENTS:
        e = {"kind": kind, "fresh": 3, "ids": ["a"], "origin": "form", "user": False}
        assert decide(p, "auto", e, l, paused=True) == []
        assert decide(p, "off", e, l) == []
    assert decide(p, "manual", {"kind": "user", "action": "scan"}, l, paused=True) != []   # clicks still work when paused
    after_click = {"kind": "scan_done", "ids": ["a"], "origin": "form", "user": True}
    assert decide(p, "manual", after_click, l, paused=True) == [{"do": "suggest", "ids": ["a"]}]


def test_off_ignores_user_commands(page_for):
    p = page_for("plain_article.html")
    l = ledger(ent("a"))
    for action in ["scan", "scan_fresh", "suggest", "fill", "fill_selected", "fill_all"]:
        assert decide(p, "off", {"kind": "user", "action": action, "ids": ["a"]}, l) == []


def test_fill_all_skips_user_and_site_unless_replace(page_for):
    p = page_for("plain_article.html")
    l = ledger(ent("none"), ent("ext", owner="extension", status="filled", empty=False), ent("failed", status="failed"),
               ent("user", owner="user"), ent("site", owner="site", empty=False), ent("skip", skipped=True),
               ent("unsel", selected=False), ent("nov", hasValue=False, status="scanned"))
    got = decide(p, "manual", {"kind": "user", "action": "fill_all"}, l)
    assert got == [{"do": "fill", "ids": ["none", "failed", "unsel"], "explicit": False, "auto": False}]
    got = decide(p, "manual", {"kind": "user", "action": "fill_all", "replaceSite": True}, l)
    assert got == [{"do": "fill", "ids": ["none", "failed", "site", "unsel"], "explicit": False, "auto": False}]
    got = decide(p, "manual", {"kind": "user", "action": "fill_selected"}, l)
    assert got == [{"do": "fill", "ids": ["none", "failed"], "explicit": False, "auto": False}]


def test_skip_callback_removes_from_non_explicit_fills(page_for):
    p = page_for("plain_article.html")
    got = p.evaluate("""() => {
        const b = __jc.settings.withPreset(__jc.settings.DEFAULTS.defaults, 'auto');
        const e = (id) => ({id, frame: 0, status: 'suggested', owner: 'none', empty: true, skipped: false, selected: true,
                            autoFilled: false, hasValue: true, category: 'eeo'});
        const l = {scanned: true, resumeField: false, coverField: false, entries: [e('a'), e('b')]};
        const skip = (id) => id === 'b';
        return [__jc.policy.decide(b, false, {kind: 'user', action: 'fill_all'}, l, skip),
                __jc.policy.decide(b, false, {kind: 'suggest_done', ids: ['a', 'b'], origin: 'form', user: false}, l, skip),
                __jc.policy.decide(b, false, {kind: 'user', action: 'fill', ids: ['b']}, l, skip)]; }""")
    assert got[0] == [{"do": "fill", "ids": ["a"], "explicit": False, "auto": False}]
    assert got[1] == [{"do": "fill", "ids": ["a"], "explicit": False, "auto": True}]
    assert got[2] == [{"do": "fill", "ids": ["b"], "explicit": True, "auto": False}]


def test_site_scoped_rule_only_on_that_site(page_for):
    p = page_for("plain_article.html")
    got = p.evaluate("""() => {
        const S = __jc.settings;
        const s = S.clean({rules: [{sig: 'a', label: 'A', site: 'jobs.acme.test', action: 'never'},
                                   {sig: 'b', label: 'B', action: 'ask'},
                                   {sig: 'c', label: 'C', site: 'jobs.acme.test', action: 'ask'},
                                   {sig: 'c', label: 'C', action: 'never'}],
                           categories: {eeo: 'skip'}});
        const f = (sig, category = 'contact') => ({sig, category});
        return [S.fieldRule(s, 'jobs.acme.test', f('a')), S.fieldRule(s, 'other.test', f('a')) ?? null,
                S.fieldRule(s, 'other.test', f('b')), S.fieldRule(s, 'jobs.acme.test', f('c')), S.fieldRule(s, 'other.test', f('c')),
                S.fieldRule(s, 'other.test', f('z', 'eeo')), S.fieldRule(s, 'other.test', f('b', 'eeo'))]; }""")
    # this site's rule wins over the one for every site; a rule for the question wins over its category
    assert got == ["never", None, "ask", "ask", "never", "never", "ask"]
