"""The panel shell (Task 18): the header (connection, job, site, mode, pause), the four views, and a push that does
not disturb what the user is typing."""


def sent(p, kind=None):
    return [m for m in p.evaluate("window.__sent") if kind is None or m["kind"] == kind]


def test_mode_menu_sends_preset(panel_page):
    p = panel_page("linked_manual")
    trigger = p.get_by_role("button", name="Mode: Manual")
    trigger.click()
    assert p.get_by_role("menuitemradio", name="Manual").get_attribute("aria-checked") == "true"
    p.get_by_role("menuitemradio", name="Auto").click()
    assert sent(p, "settings_patch") == [{"kind": "settings_patch",
                                          "patch": {"scope": "preset", "host": "jobs.acme.test", "preset": "auto"}}]
    trigger.click()
    p.get_by_role("menuitem", name="Custom…").click()                   # goes to Settings, sends nothing
    assert p.get_by_role("tab", name="Settings").get_attribute("aria-selected") == "true"
    assert len(sent(p, "settings_patch")) == 1


def test_pause_toggle_sends_cmd_and_shows_state(panel_page):
    p = panel_page("linked_manual")
    pause = p.get_by_role("switch", name="Pause tab")
    assert pause.get_attribute("aria-checked") == "false"
    pause.click()
    assert sent(p, "cmd") == [{"kind": "cmd", "tabId": 7, "action": "pause_tab"}]
    p.evaluate("window.__push({...window.__states.paused})")             # the background's answer
    p.wait_for_selector("text=Paused on this tab")
    assert pause.get_attribute("aria-checked") == "true"
    pause.click()
    assert sent(p, "cmd")[-1] == {"kind": "cmd", "tabId": 7, "action": "unpause_tab"}


def test_header_shows_job_site_and_connection(panel_page):
    p = panel_page("linked_manual")
    p.wait_for_selector("text=Backend Engineer")
    head = p.locator("header").inner_text()
    assert "Acme" in head and "jobs.acme.test" in head
    assert p.locator("[aria-label='Helper connected']").count() == 1
    q = panel_page("matched")
    q.wait_for_selector("text=Looks like:")
    assert "Data Engineer" in q.locator("header").inner_text()
    assert q.get_by_role("button", name="Change").count() == 0
    d = panel_page("disconnected")
    d.wait_for_selector("text=Helper not connected")
    assert d.locator("[aria-label='Helper not connected']").count() == 1


def test_change_picks_another_job(panel_page):
    p = panel_page("linked_manual")
    p.get_by_role("button", name="Change").click()
    p.wait_for_function("window.__sent.some((m) => m.kind === 'jobs_load')")
    (load,) = sent(p, "jobs_load")
    p.evaluate("""(rid) => window.__push({kind: 'reply', rid, ok: true, result: {jobs: [
      {id: 3, key: 'k3', company: 'Acme', title: 'Backend Engineer', status: 'saved', applied_at: null, url: null},
      {id: 4, key: 'k4', company: 'Globex', title: 'Platform Engineer', status: 'saved', applied_at: null, url: null},
      {id: 5, key: 'k5', company: 'Initech', title: 'Old job', status: 'rejected', applied_at: null, url: null}]}})""",
               load["rid"])
    p.get_by_role("button", name="Globex — Platform Engineer").click()
    assert sent(p, "change_job") == [{"kind": "change_job", "tabId": 7, "key": "k4"}]
    assert p.get_by_role("button", name="Initech — Old job").count() == 0           # only open jobs, not this one


def test_tabs_switch_without_losing_focus_on_push(panel_page):
    p = panel_page("linked_manual")
    tabs = [t.inner_text() for t in p.get_by_role("tab").all()]
    assert tabs == ["Page", "Jobs", "Answers", "Settings"]
    p.get_by_role("tab", name="Jobs").click()
    assert p.get_by_role("tab", name="Jobs").get_attribute("aria-selected") == "true"
    p.get_by_role("tab", name="Settings").click()
    box = p.get_by_role("textbox").first
    box.click()
    p.keyboard.type("half a thou")
    p.evaluate("window.__push({...window.__states.linked_manual, paused: true})")
    p.wait_for_selector("text=Paused on this tab")
    p.keyboard.type("ght")
    assert box.input_value() == "half a thought"
    assert p.evaluate("document.activeElement === document.querySelector('[role=tabpanel] input')")
    assert p.locator("#dock").count() == 1                              # the slot the Documents dock fills


def test_site_off_shows_turn_on(panel_page):
    p = panel_page("site_off")
    p.wait_for_selector("text=Job Copilot is off on jobs.acme.test")
    p.get_by_role("button", name="Turn on").click()
    assert sent(p, "settings_patch") == [{"kind": "settings_patch",
                                          "patch": {"scope": "preset", "host": "jobs.acme.test", "preset": "manual"}}]
    assert p.get_by_role("button", name="Mode: Off").count() == 1
