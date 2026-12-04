"""The launcher (Task 27, spec §6.2): a pill at the bottom-right of the top frame with what is going on, the buttons that
fit, a menu with the rest, a place the user can drag it to, and nothing inside an iframe."""
import pytest

from tests.ext.orch_harness import cmd, fld, form, harness, show

UI = {"badges": "focus", "badgeSide": "inside", "launcher": True, "outlines": True}
BASE = {"enabled": True, "paused": False, "posting": False, "form": True, "fields": 14, "fresh": 0, "scanned": True,
        "ready": 0, "needs": 0, "filled": 0}


def page(page_for, reply=None):
    p = page_for("plain_article.html")
    p.evaluate("""(reply) => { window.__intents = []; window.__saved = []; window.__hidden = 0;
      window.__send = (i) => { window.__intents.push(i); return Promise.resolve(reply); }; }""", reply)
    return p


def render(p, state, ui=None):
    p.evaluate("""([s, ui]) => __jc.launcher.renderLauncher(s, ui, window.__send, (pos) => window.__saved.push(pos),
      () => { window.__hidden++; })""", [state, {**UI, **(ui or {})}])


def view(p):
    return p.evaluate("__jc.launcher.launcherView()")


def press(p, text):
    b = next(x for x in view(p)["buttons"] if x["text"] == text)
    p.mouse.click(b["x"], b["y"])


@pytest.mark.parametrize("change, text, buttons", [
    ({"scanned": False}, "Form found · 14 fields", ["Scan"]),
    ({"fresh": 3}, "3 new fields", ["Scan new"]),
    ({"ready": 12, "needs": 2}, "12 ready · 2 need you", ["Fill 12", "Choose"]),
    ({"ready": 12, "run": {"id": 1, "kind": "fill", "done": 5, "total": 12}}, "Filling 5 / 12", ["Stop"]),
    ({"run": {"id": 1, "kind": "fill", "done": 5, "total": 12, "paused": True}}, "Paused — you're editing", ["Resume (7 left)"]),
    ({"filled": 12, "lastRun": 3}, "Filled 12", ["Undo"]),
    ({"paused": True, "ready": 4}, "Paused on this tab", ["Resume"]),
    ({"form": False, "posting": True, "scanned": False, "fields": 0}, "Job posting found", ["Open side panel"]),
    ({"needs": 2}, "2 need you", ["Open side panel"]),
])
def test_launcher_text_for_each_state(page_for, change, text, buttons):
    p = page(page_for)
    render(p, {**BASE, **change})
    v = view(p)
    assert v["text"] == text and [b["text"] for b in v["buttons"]] == ["▾", *buttons]


def test_it_sits_at_the_bottom_right(page_for):
    p = page(page_for)
    render(p, BASE)
    v, size = view(p), p.evaluate("[innerWidth, innerHeight]")
    assert v["x"] > size[0] / 2 and v["y"] > size[1] / 2


@pytest.mark.parametrize("change, button, want", [
    ({"scanned": False}, "Scan", {"action": "scan"}), ({"fresh": 3}, "Scan new", {"action": "scan_fresh"}),
    ({"ready": 12}, "Fill 12", {"action": "fill_selected"}), ({"ready": 12}, "Choose", {"action": "choose_on"}),
    ({"run": {"id": 1, "kind": "fill", "done": 5, "total": 12}}, "Stop", {"action": "stop"}),
    ({"run": {"id": 1, "kind": "fill", "done": 5, "total": 12, "paused": True}}, "Resume (7 left)", {"action": "resume"}),
    ({"filled": 2, "lastRun": 1}, "Undo", {"action": "undo_last"}), ({"paused": True}, "Resume", {"action": "unpause_tab"}),
])
def test_primary_button_sends_intent(page_for, change, button, want):
    p = page(page_for)
    render(p, {**BASE, **change})
    press(p, button)
    assert p.evaluate("window.__intents") == [want]


def test_menu_mode_sends_set_mode(page_for):
    p = page(page_for)
    render(p, {**BASE, "ready": 3})
    press(p, "▾")
    texts = [b["text"] for b in view(p)["buttons"]]
    for item in ("Scan again", "Fill all", "Choose fields", "Undo last fill", "Pause on this tab", "Manual", "Assist", "Auto", "Off",
                 "Open side panel", "Hide launcher"):
        assert item in texts, item
    press(p, "Auto")
    assert p.evaluate("window.__intents") == [{"action": "set_mode", "mode": "auto"}]
    assert "Auto" not in [b["text"] for b in view(p)["buttons"]]                  # the menu closes
    press(p, "▾")
    press(p, "Pause on this tab")
    press(p, "▾")
    press(p, "Hide launcher")
    assert p.evaluate("window.__intents")[-1] == {"action": "pause_tab"} and p.evaluate("window.__hidden") == 1


def test_launcher_top_frame_only(page_for, dom_bundle):                     # Review Focus 3
    p = page_for("greenhouse_iframe.html", "https://careers.acme.test/jobs/4012345")
    frame = p.frames[1]
    frame.wait_for_selector("#first_name")
    frame.add_script_tag(path=str(dom_bundle))
    frame.evaluate("""(s) => __jc.launcher.renderLauncher(s, {badges: 'focus', badgeSide: 'inside', launcher: true, outlines: true},
      () => {}, () => {})""", BASE)
    assert frame.evaluate("__jc.launcher.launcherView()") is None
    assert frame.evaluate("document.querySelectorAll('jc-overlay').length") == 0
    p.evaluate("""(s) => __jc.launcher.renderLauncher(s, {badges: 'focus', badgeSide: 'inside', launcher: true, outlines: true},
      () => {}, () => {})""", BASE)
    assert p.evaluate("__jc.launcher.launcherView()") is not None


def test_drag_saves_position(page_for):
    p = page(page_for)
    render(p, {**BASE, "ready": 2})
    v = view(p)
    x, y = v["x"] + 20, v["y"] + 12                                          # its body, left of the text
    p.mouse.move(x, y)
    p.mouse.down()
    p.mouse.move(x - 60, y - 40, steps=5)
    p.mouse.move(x - 100, y - 50, steps=5)
    p.mouse.up()
    (saved,) = p.evaluate("window.__saved")
    assert abs(saved["x"] - (v["x"] - 100)) <= 1 and abs(saved["y"] - (v["y"] - 50)) <= 1
    assert p.evaluate("window.__intents") == []                              # a drag is not a click
    render(p, {**BASE, "ready": 2}, {"launcherPos": saved})                  # where it was put, next time
    assert abs(view(p)["x"] - saved["x"]) <= 1


def test_a_click_on_a_button_is_not_a_drag(page_for):
    p = page(page_for)
    render(p, {**BASE, "ready": 2})
    press(p, "Fill 2")
    assert p.evaluate("window.__saved") == [] and p.evaluate("window.__intents") == [{"action": "fill_selected"}]


def test_hidden_when_setting_off_or_site_off(page_for):
    p = page(page_for)
    render(p, BASE, {"launcher": False})
    assert view(p) is None
    render(p, {**BASE, "enabled": False})
    assert view(p) is None
    render(p, {**BASE, "form": False, "posting": False})                     # nothing noticed
    assert view(p) is None
    render(p, BASE)
    assert view(p) is not None
    p.evaluate("(ui) => __jc.launcher.setLauncherUi(ui)", {**UI, "launcher": False})
    assert view(p) is None


def test_open_panel_failure_shows_hint(page_for):
    p = page(page_for, reply={"ok": False})
    render(p, {**BASE, "form": False, "posting": True})
    press(p, "Open side panel")
    p.wait_for_function("__jc.launcher.launcherView().note !== ''")
    assert view(p)["note"] == "Click the toolbar icon to open the panel"
    q = page(page_for, reply={"ok": True})
    render(q, {**BASE, "form": False, "posting": True})
    press(q, "Open side panel")
    q.wait_for_timeout(50)
    assert view(q)["note"] == ""


# ---- the orchestrator

THREE = [fld("0:1", "First Name"), fld("0:2", "Last Name"), fld("0:3", "Email")]


def test_launcher_state_follows_ledger_and_run(page_for):
    p = harness(page_for, "manual")
    state = lambda: p.evaluate("__orch.launcherState(7)")                       # noqa: E731
    assert state() is None
    show(p, 0, form(THREE))
    s = state()
    assert (s["form"], s["fields"], s["fresh"], s["scanned"], s["ready"]) == (True, 3, 3, False, 0)
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "suggest"})
    s = state()
    assert (s["scanned"], s["ready"], s["needs"], s["filled"]) == (True, 3, 0, 0)
    cmd(p, {"action": "fill_selected"})
    s = state()
    assert (s["ready"], s["filled"]) == (0, 3) and s["lastRun"] is not None and "run" not in s


# ---- the background

from tests.ext.bg_harness import FAKE_BACKGROUND_CHROME, PANEL, SAY  # noqa: E402

FORM_MSG = {"kind": "form", "doc": "dX", "url": "https://jobs.example.test/apply", "has_password": False, "text": "",
            "fields": [fld("0:1", "First Name"), fld("0:2", "Email")]}


def background(page_for, dom_bundle, open_panel="ok"):
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, {"ping": {}, "__preset": "manual", "link": {"found": False}})
    p.evaluate("(how) => { window.chrome.sidePanel.open = (o) => { (window.__opened ||= []).push(o); "
               "return how === 'ok' ? Promise.resolve() : Promise.reject(new Error('no gesture')); }; }", open_panel)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(PANEL)
    return p


@pytest.mark.parametrize("how, ok", [("ok", True), ("refused", False)])
def test_open_panel_intent_opens_the_side_panel_or_says_no(page_for, dom_bundle, how, ok):
    p = background(page_for, dom_bundle, how)
    r = p.evaluate(SAY, [{"kind": "intent", "doc": "dX", "action": "open_panel", "url": "https://jobs.example.test/apply"}, 0])
    assert r == {"ok": ok} and p.evaluate("window.__opened") == [{"tabId": 7}]


def test_the_top_frame_gets_the_launcher_and_ui_patches_are_kept(page_for, dom_bundle):
    p = background(page_for, dom_bundle)
    p.evaluate("() => window.__on.updated[0](7, {url: 'https://jobs.example.test/apply'})")
    p.evaluate(SAY, [FORM_MSG, 0])
    p.wait_for_function("(window.__marks || []).some(([, f, c]) => c.kind === 'launcher' && c.state)")
    s = [c for _, f, c in p.evaluate("window.__marks") if c["kind"] == "launcher"][-1]["state"]
    assert (s["form"], s["fields"], s["scanned"], s["enabled"], s["paused"]) == (True, 2, False, True, False)
    assert all(f == 0 for _, f, c in p.evaluate("window.__marks") if c["kind"] == "launcher")
    p.evaluate(SAY, [{"kind": "ui_patch", "patch": {"launcherPos": {"x": 40.4, "y": 300}, "badges": "off"}}, 0])
    p.wait_for_function("window.__local.settings.ui.launcherPos")
    ui = p.evaluate("window.__local.settings.ui")
    assert ui["launcherPos"] == {"x": 40, "y": 300} and ui["badges"] == "focus"   # its place only, nothing else
    p.evaluate(SAY, [{"kind": "ui_patch", "patch": {"launcher": False}}, 0])
    p.wait_for_function("window.__local.settings.ui.launcher === false")
