"""The field badge and its popover (Task 26, spec §6.1): states, when badges show, what a click and each popover button
send, Alt+J, text never markup, a file field's documents, and a badge click that is not the user's edit."""
import pytest

from tests.ext.orch_harness import cmd, entries, fld, form, harness, sent, show

FORM = """<style>body { margin: 0; font: 14px sans-serif; } input, select { display: block; width: 300px; height: 30px; margin: 20px; }</style>
<form id=f>
  <label for=a>First name</label><input id=a name=a>
  <label for=b>Email</label><input id=b name=b>
  <label for=c>Phone</label><input id=c name=c>
  <label for=r>Resume</label><input id=r name=r type=file>
</form><p id=out style="margin-top: 40px">elsewhere</p>"""

UI = {"badges": "focus", "badgeSide": "inside", "launcher": True, "outlines": True}


def page(page_for, tag=True):
    p = page_for("plain_article.html")
    p.evaluate("""([html, tag]) => { document.body.innerHTML = html; window.__intents = []; window.__acts = [];
      __jc.fill.trackUserEdits(); __jc.fill.watchActivity(document, (id) => window.__acts.push(id || null));
      window.__stopBadges = __jc.badge.startBadges(document);
      return tag ? __jc.snapshot.snapshotFields(document, 0) : null; }""", [FORM, tag])
    return p


def ids(p):
    return {f["label"]: f["id"] for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0)")}


def state(fid, st, label="x", kind="text", **kw):
    return {"id": fid, "sig": "s-" + label, "state": st, "label": label, "kind": kind, **kw}


def marks(p, states, ui=None, docs=None):
    p.evaluate("([s, ui, docs]) => __jc.badge.renderMarks(s, ui, (i) => window.__intents.push(i), docs || [])",
               [states, {**UI, **(ui or {})}, docs])


def frames(p, n=3):
    p.evaluate(f"() => new Promise((ok) => {{ let i = 0; const f = () => ++i >= {n} ? ok() : requestAnimationFrame(f); requestAnimationFrame(f); }})")


def badges(p):
    frames(p)
    return p.evaluate("__jc.badge.shownBadges()")


def click_badge(p, fid):
    b = next(x for x in badges(p) if x["id"] == fid)
    assert b["visible"]
    p.mouse.click(b["x"], b["y"])


def pop(p):
    return p.evaluate("__jc.badge.popoverView()")


def press(p, text):
    b = next(x for x in pop(p)["buttons"] if x["text"] == text)
    p.mouse.click(b["x"], b["y"])


def intents(p):
    return p.evaluate("window.__intents")


def ev(status, **kw):
    return {"id": "0:1", "frame": 0, "sig": "s", "label": "Email", "kind": "text", "required": False, "category": "contact",
            "status": status, "selected": True, "skipped": False, "owner": "none", **kw}


@pytest.mark.parametrize("e, want", [
    (ev("suggested", value="a@b.c", source="profile"), "ready"),
    (ev("filled", value="a@b.c", source="profile"), "filled"),
    (ev("filled", value="Yes", source="inferred"), "inferred"),
    (ev("question", question="Notice period?"), "ask"),
    (ev("suggested", value="x", skipped=True), "skipped"),
    (ev("filled", value="mine", owner="user"), "yours"),
    (ev("left", leftWhy="the site filled it already"), "left"),
    (ev("filling", value="x"), "working"),
    (ev("scanned"), "idle"),
    (ev("failed", error="the field rejected it"), "failed"),
])
def test_badge_state_mapping(page_for, e, want):
    s = page_for("plain_article.html").evaluate("(e) => __jc.badge.badgeStateOf(e)", e)
    assert s["state"] == want and s["id"] == "0:1" and s["label"] == "Email"
    assert all(s.get(k) == e[k] for k in ("value", "source", "question", "error", "leftWhy") if k in e)


def test_focus_mode_shows_one_badge(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["First name"], "ready"), state(i["Email"], "filled"), state(i["Phone"], "idle")])
    assert badges(p) == []                                               # nothing focused or hovered
    p.focus("#b")
    assert [(b["id"], b["state"], b["visible"]) for b in badges(p)] == [(i["Email"], "filled", True)]
    p.focus("#c")
    assert [b["id"] for b in badges(p)] == [i["Phone"]]


def test_always_mode_shows_all(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["First name"], "ready"), state(i["Email"], "filled"), state(i["Phone"], "idle")], {"badges": "always"})
    got = {b["id"]: b["state"] for b in badges(p)}
    assert got == {i["First name"]: "ready", i["Email"]: "filled", i["Phone"]: "idle"}
    r = p.evaluate("document.getElementById('a').getBoundingClientRect().toJSON()")
    a = next(b for b in badges(p) if b["id"] == i["First name"])
    assert r["left"] < a["x"] < r["right"] and r["top"] < a["y"] < r["bottom"]     # inside the field's right edge


def test_off_shows_none(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["First name"], "ready")], {"badges": "off"})
    p.focus("#a")
    assert badges(p) == []


def test_click_ready_sends_fill(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["First name"], "ready", value="Sam")])
    p.focus("#a")
    click_badge(p, i["First name"])
    assert intents(p) == [{"action": "fill", "id": i["First name"]}]
    assert p.evaluate("document.activeElement.id") == "a"                 # the badge never takes the focus


def test_click_by_state(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["First name"], "failed"), state(i["Email"], "skipped"), state(i["Phone"], "ask")], {"badges": "always"})
    click_badge(p, i["First name"])
    click_badge(p, i["Email"])
    click_badge(p, i["Phone"])
    assert intents(p) == [{"action": "fill", "id": i["First name"]}, {"action": "include", "id": i["Email"]}]
    assert p.evaluate("document.activeElement.id") == "c"                 # ? focuses the field


def test_unscanned_focus_click_tags_then_sends_fill(page_for):
    p = page(page_for, tag=False)
    marks(p, [])
    p.click("#b")
    (b,) = badges(p)
    assert b["id"] == "?" and b["state"] == "idle" and b["visible"]
    p.mouse.click(b["x"], b["y"])
    p.wait_for_function("window.__intents.length === 1")
    fid = p.evaluate("document.getElementById('b').dataset.jcId")
    assert fid and intents(p) == [{"action": "fill", "id": fid}]


@pytest.mark.parametrize("st, button, want", [
    ("ready", "Fill", {"action": "fill"}), ("ready", "Skip", {"action": "skip"}),
    ("filled", "Undo", {"action": "undo"}), ("filled", "Refill", {"action": "fill"}),
    ("failed", "Retry", {"action": "fill"}), ("skipped", "Include", {"action": "include"}),
    ("skipped", "Never fill this question", {"action": "never"}), ("yours", "Replace with suggestion", {"action": "fill"}),
    ("working", "Cancel", {"action": "stop"}),
    ("ready", "Never fill this question on this site", {"action": "never", "site": True}),
    ("ready", "Never fill this question anywhere", {"action": "never"}), ("ready", "Always ask me", {"action": "ask_always"}),
])
def test_popover_actions(page_for, st, button, want):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["Email"], st, label="Email", value="a@b.c", source="profile", error="rejected")])
    p.focus("#b")
    frames(p)
    p.evaluate("(id) => __jc.badge.openPopover(id)", i["Email"])
    press(p, button)
    assert intents(p) == [{**want, "id": i["Email"]}]
    assert pop(p) is None                                                 # an action closes it


def test_alt_j_opens_popover_and_escape_returns_focus(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["Email"], "ready", label="Email", value="sam@example.test", source="profile")])
    p.focus("#b")
    p.keyboard.press("Alt+j")
    v = pop(p)
    assert v["id"] == i["Email"] and "sam@example.test" in v["text"] and v["focused"] == "Fill"
    p.keyboard.press("ArrowDown")
    assert pop(p)["focused"] == "Edit"
    p.keyboard.press("Escape")
    assert pop(p) is None and p.evaluate("document.activeElement.id") == "b"
    assert p.input_value("#b") == "" and intents(p) == []
    p.keyboard.press("Alt+j")
    p.keyboard.press("Enter")                                             # Fill, from the keyboard
    assert intents(p) == [{"action": "fill", "id": i["Email"]}]


def test_popover_shows_text_not_markup(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["Email"], "ready", label="<i>Email</i>", value="<b>x</b>", source="profile",
                    reason="<img src=x onerror=window.__pwned=1>")])
    p.focus("#b")
    p.evaluate("(id) => __jc.badge.openPopover(id)", i["Email"])
    v = pop(p)
    assert "<b>x</b>" in v["text"] and "<img src=x onerror=window.__pwned=1>" in v["text"] and "<i>Email</i>" in v["text"]
    assert p.evaluate("window.__pwned || null") is None


def test_long_values_are_clipped_and_lists_joined(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["Email"], "ready", value="y" * 300), state(i["Phone"], "ready", value=["Python", "Go"])], {"badges": "always"})
    p.evaluate("(id) => __jc.badge.openPopover(id)", i["Email"])
    assert "y" * 119 + "…" in pop(p)["text"] and "y" * 121 not in pop(p)["text"]
    p.evaluate("(id) => __jc.badge.openPopover(id)", i["Phone"])
    assert "Python, Go" in pop(p)["text"]


def test_file_field_lists_documents(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["Resume"], "idle", label="Resume", kind="file")], {"badges": "always"}, docs=["base", "tailored"])
    p.evaluate("(id) => __jc.badge.openPopover(id)", i["Resume"])
    texts = [b["text"] for b in pop(p)["buttons"]]
    assert "Base résumé" in texts and "Tailored résumé" in texts and "Cover letter" not in texts
    press(p, "Tailored résumé")
    assert intents(p) == [{"action": "fill", "which": "tailored", "id": i["Resume"]}]


def test_badge_does_not_count_as_user_activity(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["Email"], "ready", value="x"), state(i["Phone"], "filled", value="1")], {"badges": "always"})
    click_badge(p, i["Email"])
    click_badge(p, i["Phone"])                                            # opens its popover
    press(p, "Undo")
    p.focus("#a")
    p.keyboard.press("Alt+j")
    p.keyboard.press("Escape")
    assert p.evaluate("window.__acts") == []
    assert not any(p.evaluate("(id) => __jc.ownership.userEdited(id)", i[k]) for k in ("First name", "Email", "Phone"))
    assert [x["action"] for x in intents(p)] == ["fill", "undo"]


def test_stopping_removes_every_badge(page_for):
    p = page(page_for)
    i = ids(p)
    marks(p, [state(i["Email"], "ready")], {"badges": "always"})
    assert len(badges(p)) == 1
    p.evaluate("window.__stopBadges()")
    assert badges(p) == []


# ---- the background

THREE = [fld("0:1", "First Name"), fld("0:2", "Last Name"), fld("0:3", "Email")]


def test_fill_intent_for_an_untagged_field_scans_it_first(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))                                               # a form, never scanned
    cmd(p, {"action": "fill", "ids": ["0:2"], "frame": 0})
    scans = [c for _, c in sent(p, "scan")]
    assert scans[0]["scope"] == {"id": "0:2"}
    assert list(entries(p)) == ["0:2"] and entries(p)["0:2"]["status"] == "filled"
    (frame, fill), = sent(p, "fill")
    assert [i["id"] for i in fill["items"]] == ["0:2"]


def test_marks_go_to_each_frame_only_when_they_change(page_for):
    p = page_for("plain_article.html")
    r = p.evaluate("""async () => { const sentTo = [];
      let view = [{id: '0:1', frame: 0, sig: 's', label: 'A', kind: 'text', required: false, category: 'contact', status: 'suggested',
                   selected: true, skipped: false, owner: 'none', value: 'x', source: 'profile'},
                  {id: '4:1', frame: 4, sig: 't', label: 'B', kind: 'text', required: false, category: 'contact', status: 'scanned',
                   selected: true, skipped: false, owner: 'none'}];
      const docs = new Map([[0, 'd0'], [4, 'd4']]);
      const m = new __jc.marks.Marks({entries: () => view, docs: () => docs, ready: () => ['base'],
        send: async (t, f, c) => { sentTo.push([f, c.doc, c.entries.map((e) => e.state), c.docs]); }});
      const tick = () => new Promise((ok) => setTimeout(ok, 5));
      m.sync(7); m.sync(7); await tick();
      const first = sentTo.splice(0);
      m.sync(7); await tick();
      const same = sentTo.splice(0);
      view = [{...view[0], status: 'filled'}]; m.sync(7); await tick();
      return [first, same, sentTo]; }""")
    first, same, changed = r
    assert first == [[0, "d0", ["ready"], ["base"]], [4, "d4", ["idle"], ["base"]]]
    assert same == []
    assert changed == [[0, "d0", ["filled"], ["base"]], [4, "d4", [], ["base"]]]   # frame 4's badges go


# ---- choose-fields mode (Task 28)

def choose(p, states, **ui):
    p.evaluate("([s, ui]) => __jc.badge.renderMarks(s, ui, (i) => window.__intents.push(i), [], true)", [states, {**UI, **ui}])


def test_choose_shows_checkbox_on_every_scanned_field(page_for):
    p = page(page_for)
    i = ids(p)
    choose(p, [state(i["First name"], "ready", selected=True), state(i["Email"], "idle", selected=False),
               state(i["Phone"], "yours", selected=True), state(i["Resume"], "idle", kind="file", selected=True)])
    got = {b["id"]: b["state"] for b in badges(p)}                       # focus mode, nothing focused: all the same
    assert got == {i["First name"]: "tick-on", i["Email"]: "tick-off", i["Phone"]: "yours", i["Resume"]: "idle"}
    choose(p, [state(i["First name"], "ready", selected=True)], badges="off")
    assert badges(p) == []                                               # badges off: no ticks either


def test_tick_on_page_sends_select(page_for):
    p = page(page_for)
    i = ids(p)
    choose(p, [state(i["First name"], "ready", selected=True), state(i["Email"], "idle", selected=False)])
    click_badge(p, i["First name"])
    click_badge(p, i["Email"])
    assert intents(p) == [{"action": "unselect", "id": i["First name"]}, {"action": "select", "id": i["Email"]}]
    assert p.evaluate("window.__acts") == []


def marks_of(p):
    """The orchestrator's tab 7 through the real Marks: the frames' last marks."""
    return p.evaluate("""async () => { const sent = [];
      const m = new __jc.marks.Marks({entries: (t) => __orch.form(t)?.entries ?? [], choosing: (t) => __orch.choosing(t),
        docs: (t) => new Map([...(__ledger.frames(t) ?? new Map()).entries()].map(([f, x]) => [f, x.doc])), ready: () => [],
        launcher: (t) => ({enabled: true, paused: false, posting: false, ...__orch.launcherState(t)}),
        send: async (t, f, c) => { sent.push(c); }});
      m.now(7); return sent; }""")


def test_tick_reaches_the_ledger_and_the_next_marks(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "choose_on"})
    cmd(p, {"action": "unselect", "ids": ["0:2"]})                       # a tick taken off on the page
    assert entries(p)["0:2"]["selected"] is False                         # the panel's view has it
    launcher, mk = marks_of(p)
    assert mk["choosing"] is True and [e["selected"] for e in mk["entries"]] == [True, False, True]
    assert launcher["state"]["choosing"] is True and launcher["state"]["selected"] == 2


def test_all_none_done(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "choose_on"})
    cmd(p, {"action": "unselect"})                                       # None
    assert [e["selected"] for e in entries(p).values()] == [False] * 3
    cmd(p, {"action": "select"})                                         # All
    assert [e["selected"] for e in entries(p).values()] == [True] * 3
    cmd(p, {"action": "choose_off"})                                     # Done
    assert p.evaluate("__orch.choosing(7)") is False
    launcher, mk = marks_of(p)
    assert "choosing" not in mk and "choosing" not in launcher["state"]


def test_fill_selected_from_bar(page_for):
    p = page_for("plain_article.html")
    p.evaluate("() => { window.__intents = []; }")
    s = {"enabled": True, "paused": False, "posting": False, "form": True, "fields": 3, "fresh": 0, "scanned": True,
         "ready": 2, "needs": 0, "filled": 0, "choosing": True, "selected": 2}
    p.evaluate("""(s) => __jc.launcher.renderLauncher(s, {badges: 'focus', badgeSide: 'inside', launcher: true, outlines: true},
      (i) => { window.__intents.push(i); }, () => {})""", s)
    v = p.evaluate("__jc.launcher.launcherView()")
    assert v["text"] == "2 selected" and [b["text"] for b in v["buttons"]] == ["▾", "Fill selected", "All", "None", "Done"]
    for name in ("Fill selected", "All", "None", "Done"):
        b = next(x for x in p.evaluate("__jc.launcher.launcherView()")["buttons"] if x["text"] == name)
        p.mouse.click(b["x"], b["y"])
    assert [x["action"] for x in p.evaluate("window.__intents")] == ["fill_selected", "select", "unselect", "choose_off"]
