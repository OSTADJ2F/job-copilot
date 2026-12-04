"""Accessibility of the panel (Task 34): every control in every gallery state has a name, run progress is announced,
and the form card works from the keyboard alone."""
import re

import pytest

STATES = ["empty", "disconnected", "linked_manual", "paused", "site_off", "matched", "form_found", "form_scanned",
          "form_suggested", "form_filling", "form_done_mixed", "form_new_fields", "no_form", "first_run", "disconnected_form",
          "docs_all_ready", "docs_base_only", "docs_tailoring", "docs_failed", "docs_no_job"]
CONTROLS = ("button", "checkbox", "radio", "textbox", "combobox", "menuitem", "menuitemradio", "tab", "switch", "slider",
            "spinbutton", "searchbox", "link", "progressbar", "listbox")
UNNAMED = re.compile(r"^\s*- (" + "|".join(CONTROLS) + r")(?=$|[\s:\[])(?!\s+\")")


def test_gallery_states_are_listed(panel_page):
    p = panel_page("empty")
    assert sorted(p.evaluate("Object.keys(window.__states)")) == sorted(STATES)


@pytest.mark.parametrize("state", STATES)
def test_every_control_has_a_name(panel_page, state):
    p = panel_page(state)
    p.wait_for_timeout(100)
    for view in (["Page"] if state != "first_run" else [None]) + ["Jobs", "Answers", "Settings"]:
        if view:
            tab = p.get_by_role("tab", name=view)
            if not tab.count():
                continue
            tab.click()
            p.wait_for_timeout(50)
        snap = p.locator("body").aria_snapshot()
        bad = [line for line in snap.splitlines() if UNNAMED.match(line)]
        assert bad == [], f"{state}/{view}: unnamed controls\n" + "\n".join(bad)


def test_run_progress_is_announced(panel_page):
    p = panel_page("form_filling")
    live = p.locator("[aria-live='polite']").filter(has_text="5 / 12")
    assert live.count() == 1
    p.evaluate("""() => { const s = structuredClone(window.__states.form_filling); s.form.run.done = 6; window.__push(s); }""")
    p.wait_for_function("[...document.querySelectorAll(\"[aria-live='polite']\")].some((e) => e.textContent.includes('6 / 12'))")


def tab_to(p, js, limit=80):
    """Presses Tab until the focused element satisfies `js` (given the element)."""
    for _ in range(limit):
        p.keyboard.press("Tab")
        if p.evaluate(f"(() => {{ const e = document.activeElement; return !!e && ({js}); }})()"):
            return
    raise AssertionError(f"never reached by Tab: {js}")


def cmds(p):
    return [{k: v for k, v in m.items() if k not in ("kind", "tabId")} for m in p.evaluate("window.__sent") if m.get("kind") == "cmd"]


def push(p, state):
    p.evaluate("(s) => window.__push(structuredClone(window.__states[s]))", state)
    p.wait_for_timeout(50)


def test_panel_fully_keyboard_operable(panel_page):
    p = panel_page("form_found")
    tab_to(p, "e.tagName === 'BUTTON' && e.textContent.trim() === 'Scan'")
    p.keyboard.press("Enter")
    assert cmds(p)[-1] == {"action": "scan"}
    push(p, "form_suggested")
    tab_to(p, "e.type === 'checkbox' && (e.getAttribute('aria-label') || '').includes('First name')")
    p.keyboard.press("Space")
    assert cmds(p)[-1] == {"action": "unselect", "ids": ["0:1"]}
    tab_to(p, "e.tagName === 'BUTTON' && e.textContent.trim().startsWith('Fill selected')")
    p.keyboard.press("Enter")
    assert cmds(p)[-1] == {"action": "fill_selected"}
    push(p, "form_done_mixed")
    tab_to(p, "e.tagName === 'BUTTON' && e.textContent.trim() === 'Undo'")
    p.keyboard.press("Enter")
    assert cmds(p)[-1] == {"action": "undo_last"}
