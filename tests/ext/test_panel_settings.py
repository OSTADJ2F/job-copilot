"""The Settings view (Task 23): every behaviour is a setting, for all sites or one; each control sends one patch."""
import json

import pytest


def sent(p, kind="settings_patch"):
    return [m for m in p.evaluate("window.__sent") if m["kind"] == kind]


def patches(p):
    return [m["patch"] for m in sent(p)]


def settings(p, state="linked_manual"):
    p.get_by_role("tab", name="Settings").click()
    p.wait_for_selector(".settings-section")
    return p


def section(p, name):
    return p.locator(f"section.settings-section[aria-label='{name}']")


def test_preset_card_sends_preset_for_scope(panel_page):
    p = settings(panel_page("linked_manual"))
    b = section(p, "Behaviour")
    assert b.get_by_role("radio", name="Manual").get_attribute("aria-checked") == "true"     # the defaults are Manual
    b.get_by_role("radio", name="Auto Reads").click()
    b.get_by_role("radio", name="This site (jobs.acme.test)").click()
    # the site's own: fill auto over Manual matches no preset
    assert "Custom" in b.inner_text()
    b.get_by_role("radio", name="Assist Reads").click()
    assert patches(p) == [{"scope": "preset", "preset": "auto"},
                          {"scope": "preset", "preset": "assist", "host": "jobs.acme.test"}]


def test_customize_switch_sends_single_key(panel_page):
    p = settings(panel_page("linked_manual"))
    b = section(p, "Behaviour")
    b.get_by_role("button", name="Customize").click()
    b.get_by_role("combobox", name="When the page adds fields").select_option("fill")
    b.get_by_role("radiogroup", name="Read application forms").get_by_role("radio", name="By itself").click()
    b.get_by_role("switch", name="Replace").click()
    assert patches(p) == [{"scope": "defaults", "patch": {"pageChanges": "fill"}},
                          {"scope": "defaults", "patch": {"scan": "auto"}},
                          {"scope": "defaults", "patch": {"replacePrefilled": True}}]
    p.evaluate("""() => { const s = structuredClone(window.__states.linked_manual);
      s.settings.defaults.pageChanges = 'fill'; window.__push(s); }""")
    p.wait_for_selector("text=Custom: your switches match no preset.")
    assert b.get_by_role("radio", name="Manual Reads").get_attribute("aria-checked") == "false"
    b.get_by_role("radio", name="This site (jobs.acme.test)").click()
    b.get_by_role("switch", name="Pause").click()
    assert patches(p)[-1] == {"scope": "site", "host": "jobs.acme.test", "patch": {"pauseWhenTyping": False}}


def test_reset_site(panel_page):
    p = settings(panel_page("linked_manual"))
    b = section(p, "Behaviour")
    assert b.get_by_role("button", name="Reset to defaults").count() == 0          # only for the site
    b.get_by_role("radio", name="This site (jobs.acme.test)").click()
    b.get_by_role("button", name="Reset to defaults").click()
    assert patches(p) == [{"scope": "site", "host": "jobs.acme.test", "patch": "reset"}]


def test_ui_switches(panel_page):
    p = settings(panel_page("linked_manual"))
    u = section(p, "On the page")
    u.get_by_role("radio", name="Always").click()
    u.get_by_role("radio", name="Outside").click()
    u.locator(".setting-row", has_text="Launcher").get_by_role("switch").click()
    u.locator(".setting-row", has_text="Coloured outlines").get_by_role("switch").click()
    assert patches(p) == [{"scope": "ui", "patch": {"badges": "always"}}, {"scope": "ui", "patch": {"badgeSide": "outside"}},
                          {"scope": "ui", "patch": {"launcher": False}}, {"scope": "ui", "patch": {"outlines": False}}]


def test_category_skip(panel_page):
    p = settings(panel_page("linked_manual"))
    f = section(p, "Fields")
    f.get_by_role("radiogroup", name="Equal opportunity").get_by_role("radio", name="Skip").click()
    assert patches(p) == [{"scope": "categories", "patch": {"eeo": "skip"}}]


def test_rules_list_remove(panel_page):
    p = settings(panel_page("linked_manual"))
    f = section(p, "Fields")
    rows = f.locator(".rules li")
    assert rows.count() == 2
    assert "Gender — never fill on every site" in rows.nth(0).inner_text()
    assert "Pronouns — never fill on jobs.acme.test" in rows.nth(1).inner_text()
    rows.nth(1).get_by_role("button", name="Remove").click()
    rows.nth(0).get_by_role("button", name="Remove").click()
    assert patches(p) == [{"scope": "rule", "remove": {"sig": "s-Pronouns", "site": "jobs.acme.test"}},
                          {"scope": "rule", "remove": {"sig": "s-Gender"}}]


def test_documents_switches(panel_page):
    p = settings(panel_page("linked_manual"))
    d = section(p, "Document settings")
    d.get_by_role("radiogroup", name="Cover letter").get_by_role("radio", name="By itself").click()
    d.get_by_role("radiogroup", name="After a résumé parser").get_by_role("radio", name="Never").click()
    assert patches(p) == [{"scope": "defaults", "patch": {"coverLetter": "auto"}},
                          {"scope": "defaults", "patch": {"restoreAfterParser": "never"}}]


def test_model_select(panel_page):
    p = settings(panel_page("linked_manual"))
    p.get_by_role("combobox", name="Claude model").select_option("haiku")
    assert sent(p, "model_set") == [{"kind": "model_set", "model": "haiku"}]
    assert "version 0.4.0" in section(p, "Data").inner_text()


def test_find_a_setting(panel_page):
    p = settings(panel_page("linked_manual"))
    p.get_by_role("textbox", name="Find a setting").fill("launcher")
    visible = p.locator(".settings-section").evaluate_all("(ss) => ss.filter((s) => !s.hidden).map((s) => s.getAttribute('aria-label'))")
    assert visible == ["On the page"]


def test_import_cleans_bad_file(panel_page, tmp_path):
    p = settings(panel_page("linked_manual"))
    bad = tmp_path / "bad.json"
    for body in ("{not json", '{"foo": 1}', "[1, 2]", '"x"'):
        bad.write_text(body, encoding="utf-8")
        p.get_by_label("Import settings").set_input_files(str(bad))
        p.wait_for_selector("text=bad.json isn't a Job Copilot settings file; nothing changed.")
    assert patches(p) == []
    good = tmp_path / "mine.json"
    good.write_text(json.dumps({"v": 1, "defaults": {"fill": "auto", "scan": "bogus"}, "sites": {"x.test": {"enabled": False}},
                                "categories": {"eeo": "skip", "zzz": "skip"}, "rules": [{"sig": "s", "label": "Q", "action": "never"},
                                                                                       {"sig": 5}]}), encoding="utf-8")
    p.get_by_label("Import settings").set_input_files(str(good))
    p.wait_for_selector("text=Settings from mine.json are in.")
    got = patches(p)
    assert got[0]["scope"] == "defaults" and got[0]["patch"]["fill"] == "auto" and got[0]["patch"]["scan"] == "manual"
    assert {"scope": "site", "host": "x.test", "patch": {"enabled": False}} in got
    assert [g for g in got if g["scope"] == "rule"] == [{"scope": "rule", "add": {"sig": "s", "label": "Q", "action": "never"}}]
    cats = next(g for g in got if g["scope"] == "categories")["patch"]
    assert cats["eeo"] == "skip" and "zzz" not in cats


def test_export_downloads_json(panel_page):
    p = settings(panel_page("linked_manual"))
    with p.expect_download() as d:
        section(p, "Data").get_by_role("button", name="Export").click()
    assert d.value.suggested_filename == "job-copilot-settings.json"
    data = json.loads(open(d.value.path(), encoding="utf-8").read())
    assert data["v"] == 1 and data["sites"] == {"jobs.acme.test": {"fill": "auto"}} and len(data["rules"]) == 2
    assert "migrated" not in data and "onboarded" not in data
