"""The states every view handles (Task 24, spec §7.5): helper disconnected, usage-limit pause, tab paused, site off, and
the first-run card until the user is onboarded."""
import time


def sent(p, kind):
    return [m for m in p.evaluate("window.__sent") if m.get("kind") == kind]


def push(p, state, **change):
    p.evaluate("([s, c]) => window.__push({...structuredClone(window.__states[s]), ...c})", [state, change])


def test_first_run_card_until_onboarded(panel_page):
    p = panel_page("first_run")
    card = p.get_by_role("region", name="Getting started")
    card.wait_for()
    assert "Step 1 of 3" in card.inner_text()
    card.get_by_role("radio", name="Assist").click()
    card.get_by_role("button", name="Next").click()
    assert "Step 2 of 3" in card.inner_text() and "icon" in card.inner_text()
    card.get_by_role("button", name="Next").click()
    assert "Step 3 of 3" in card.inner_text()
    assert sent(p, "settings_patch") == []                                   # nothing is set before the end
    card.get_by_role("button", name="Open settings").click()
    assert [m["patch"] for m in sent(p, "settings_patch")] == [{"scope": "preset", "preset": "assist"}, {"scope": "onboarded"}]
    assert p.get_by_role("tab", name="Settings").get_attribute("aria-selected") == "true"
    push(p, "linked_manual")                                                 # onboarded: the card is gone
    assert p.get_by_role("region", name="Getting started").count() == 0


def test_first_run_back_and_done(panel_page):
    p = panel_page("first_run")
    card = p.get_by_role("region", name="Getting started")
    card.get_by_role("button", name="Next").click()
    card.get_by_role("button", name="Back").click()
    assert card.get_by_role("radio", name="Manual").get_attribute("aria-checked") == "true"   # the current preset
    card.get_by_role("button", name="Next").click()
    card.get_by_role("button", name="Next").click()
    card.get_by_role("button", name="Done").click()
    assert [m["patch"] for m in sent(p, "settings_patch")] == [{"scope": "preset", "preset": "manual"}, {"scope": "onboarded"}]
    assert p.get_by_role("tab", name="Page").get_attribute("aria-selected") == "true"
    assert p.get_by_role("region", name="Getting started").count() == 0     # gone at once, before the push


def test_disconnected_state(panel_page):
    p = panel_page("disconnected_form")
    p.wait_for_selector("text=Helper not connected")
    assert "jf helper-install" in p.locator(".banner").first.inner_text()
    form = p.get_by_role("region", name="Form")
    assert form.get_by_role("button", name="Scan", exact=True).is_enabled()
    s = form.get_by_role("button", name="Suggest")
    assert s.is_disabled() and s.get_attribute("title") == "Helper not connected"
    for name in ("Tailor now", "Write cover letter"):
        b = p.get_by_role("button", name=name)
        assert b.is_disabled() and b.get_attribute("title") == "Helper not connected", name
    form.get_by_role("button", name="Scan", exact=True).click()
    assert sent(p, "cmd")[-1]["action"] == "scan"
    p.get_by_role("tab", name="Settings").click()
    p.locator("section.settings-section[aria-label='On the page']").get_by_role("radio", name="Always").click()
    assert sent(p, "settings_patch")[-1]["patch"] == {"scope": "ui", "patch": {"badges": "always"}}
    assert "Helper not connected" in p.inner_text("main")                   # the banner in every view


def test_suggest_sends_when_connected(panel_page):
    p = panel_page("form_suggested")
    s = p.get_by_role("region", name="Form").get_by_role("button", name="Suggest")
    assert s.is_enabled() and not s.get_attribute("title")
    s.click()
    assert sent(p, "cmd")[-1] == {"kind": "cmd", "tabId": 7, "action": "suggest"}


def test_usage_limit_banner(panel_page):
    p = panel_page("linked_manual")
    until = int(time.time() * 1000) + 2 * 3600 * 1000
    push(p, "linked_manual", pausedUntil=until)
    p.wait_for_selector("text=Claude usage limit reached — automatic reading paused until")
    p.get_by_role("tab", name="Jobs").click()                                # in every view
    assert "Claude usage limit reached" in p.inner_text("main")
    push(p, "linked_manual")
    p.wait_for_function("!document.querySelector('main').innerText.includes('usage limit reached')")


def test_tab_paused_banner_has_resume(panel_page):
    p = panel_page("paused")
    banner = p.locator(".banner", has_text="Paused on this tab")
    banner.get_by_role("button", name="Resume").click()
    assert sent(p, "cmd")[-1] == {"kind": "cmd", "tabId": 7, "action": "unpause_tab"}


def test_site_off_banner_turns_on(panel_page):
    p = panel_page("site_off")
    p.locator(".banner", has_text="off on jobs.acme.test").get_by_role("button", name="Turn on for this site").click()
    assert sent(p, "settings_patch")[-1]["patch"] == {"scope": "preset", "host": "jobs.acme.test", "preset": "manual"}
