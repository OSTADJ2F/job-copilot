"""The Page view's Form card (Task 21): the form as a list to pick, edit, fill, skip and undo each field, and the
questions answered in place (ported from test_questions.py)."""
import pytest


def sent(p, kind=None):
    return [m for m in p.evaluate("window.__sent") if kind is None or m["kind"] == kind]


def cmds(p):
    return [{k: v for k, v in m.items() if k not in ("kind", "tabId")} for m in sent(p, "cmd")]


def row(p, label):
    return p.locator(f".field-row[aria-label='{label}']")


def menu(p, label, item):
    row(p, label).get_by_role("button", name=f"More for {label}").click()
    p.get_by_role("menuitem", name=item, exact=True).click()


def test_found_offers_scan(panel_page):
    p = panel_page("form_found")
    p.wait_for_selector("text=Form found · 14 fields")
    p.get_by_role("button", name="Scan", exact=True).click()
    assert cmds(p) == [{"action": "scan"}]


def test_no_form_offers_scan_anyway(panel_page):
    p = panel_page("no_form")
    p.wait_for_selector("text=No form on this page")
    p.get_by_role("button", name="Scan anyway").click()
    assert cmds(p) == [{"action": "scan"}]


def test_rows_grouped_and_counted(panel_page):
    p = panel_page("form_suggested")
    p.wait_for_selector(".group")
    # sources: amber for inferred and drafted
    assert "chip-warn" in row(p, "Sponsorship?").locator(".chip").get_attribute("class")
    assert "chip-warn" not in row(p, "Email").locator(".chip").get_attribute("class")
    groups = p.locator(".group").evaluate_all("(gs) => gs.map((g) => g.getAttribute('aria-label'))")
    assert groups == ["Contact", "Work authorization", "Questions", "Equal opportunity"]
    assert p.get_by_role("radio").all_inner_texts() == ["All 9", "Ready 7", "Needs you 1", "Filled 0", "Skipped 1"]
    p.get_by_role("radio", name="Needs you 1").click()
    assert p.locator(".question-row").count() == 1 and p.locator(".field-row").count() == 0
    p.get_by_role("radio", name="Skipped 1").click()
    assert p.locator(".field-row").evaluate_all("(rs) => rs.map((r) => r.getAttribute('aria-label'))") == ["LinkedIn"]


def test_tick_sends_select_and_group_tick_sends_ids(panel_page):
    p = panel_page("form_suggested")
    p.get_by_role("checkbox", name="Select Phone").check()
    p.get_by_role("checkbox", name="Select First name").uncheck()
    p.get_by_role("checkbox", name="Select all Equal opportunity").check()
    p.get_by_role("checkbox", name="Select all Contact").check()
    assert cmds(p) == [{"action": "select", "ids": ["0:3"]}, {"action": "unselect", "ids": ["0:1"]},
                       {"action": "select", "ids": ["0:7"]}, {"action": "select", "ids": ["0:1", "0:2", "0:3", "0:9"]}]
    assert p.get_by_role("checkbox", name="Select LinkedIn").count() == 0          # the user's field: no tick


def test_fill_selected_count_matches_ticks(panel_page):
    p = panel_page("form_suggested")
    p.get_by_role("button", name="Fill selected (4)").click()
    p.evaluate("""() => { const s = structuredClone(window.__states.form_suggested);
      s.form.entries.find((e) => e.id === '0:3').selected = true; window.__push(s); }""")
    p.get_by_role("button", name="Fill selected (5)").wait_for()
    p.get_by_role("button", name="More ways to fill").click()
    p.get_by_role("menuitem", name="Fill all").click()
    p.get_by_role("button", name="More ways to fill").click()
    p.get_by_role("menuitem", name="Replace values the site prefilled").click()
    assert cmds(p) == [{"action": "fill_selected"}, {"action": "fill_all"}, {"action": "fill_all", "replaceSite": True}]


def test_inline_edit_sends_edit_and_keeps_focus_through_pushes(panel_page):
    p = panel_page("form_suggested")
    row(p, "Email").get_by_role("button", name="Edit Email: sam@example.test").click()
    box = p.get_by_role("textbox", name="Value for Email")
    assert p.evaluate("document.activeElement.getAttribute('aria-label')") == "Value for Email"
    box.fill("sam@work.test")
    p.evaluate("window.__push(structuredClone(window.__states.form_suggested))")
    p.evaluate("window.__push(structuredClone(window.__states.form_suggested))")
    assert box.input_value() == "sam@work.test"
    assert p.evaluate("document.activeElement.getAttribute('aria-label')") == "Value for Email"
    box.press("Enter")
    assert cmds(p) == [{"action": "edit", "ids": ["0:2"], "value": "sam@work.test"}]
    # a field with options edits with a select
    row(p, "Gender").get_by_role("button", name="Edit Gender: Decline to state").click()
    p.get_by_role("combobox", name="Value for Gender").select_option("Woman")
    row(p, "Gender").get_by_role("button", name="Save").click()
    assert cmds(p)[-1] == {"action": "edit", "ids": ["0:7"], "value": "Woman"}
    row(p, "First name").get_by_role("button", name="Edit First name: Sam").click()
    p.keyboard.press("Escape")
    assert p.get_by_role("textbox", name="Value for First name").count() == 0


def test_row_menu_actions(panel_page):
    p = panel_page("form_suggested")
    menu(p, "First name", "Fill")
    menu(p, "Phone", "Skip")
    menu(p, "Email", "Scroll to field")
    menu(p, "Sponsorship?", "Why this value")
    p.wait_for_selector("text=You are a Canadian citizen (profile).")
    menu(p, "Gender", "Never fill this question on this site")
    menu(p, "Gender", "Never fill this question anywhere")
    menu(p, "Why Acme?", "Always ask me")
    assert cmds(p) == [{"action": "fill", "ids": ["0:1"]}, {"action": "skip", "ids": ["0:3"]},
                       {"action": "never", "ids": ["0:7"], "site": True}, {"action": "never", "ids": ["0:7"]},
                       {"action": "ask_always", "ids": ["0:6"]}]
    assert sent(p, "scroll_to") == [{"kind": "scroll_to", "tabId": 7, "frame": 0, "id": "0:2"}]
    assert sent(p, "settings_patch") == []                   # the rule is written where the field is known
    q = panel_page("form_done_mixed")
    menu(q, "First name", "Undo")
    menu(q, "Phone", "Include")
    assert cmds(q) == [{"action": "undo", "ids": ["0:1"]}, {"action": "include", "ids": ["0:3"]}]
    q.get_by_role("button", name="Undo", exact=True).click()                       # the whole last run
    assert cmds(q)[-1] == {"action": "undo_last"}


def test_progress_and_stop(panel_page):
    p = panel_page("form_filling")
    bar = p.get_by_role("progressbar")
    assert (bar.get_attribute("aria-valuenow"), bar.get_attribute("aria-valuemax")) == ("5", "12")
    p.wait_for_selector("text=Filling 5 / 12")
    assert p.get_by_role("button", name="Scan", exact=True).is_disabled()
    assert p.get_by_role("button", name="Fill selected (4)").is_disabled()
    p.get_by_role("button", name="Stop").click()
    assert cmds(p) == [{"action": "stop"}]
    p.evaluate("""() => { const s = structuredClone(window.__states.form_filling); s.form.run.paused = true; window.__push(s); }""")
    p.get_by_role("button", name="Resume").click()
    assert cmds(p)[-1] == {"action": "resume"}


def test_new_fields_notice_scans_fresh(panel_page):
    p = panel_page("form_new_fields")
    p.wait_for_selector("text=3 new fields on the page")
    p.get_by_role("button", name="Scan new").click()
    assert cmds(p) == [{"action": "scan_fresh"}]


def test_user_and_site_rows(panel_page):
    p = panel_page("form_suggested")
    assert "Yours — kept" in row(p, "LinkedIn").inner_text()
    assert row(p, "LinkedIn").get_by_role("button", name="Edit LinkedIn: linkedin.com/in/sam").count() == 0
    assert "Site's value differs" in row(p, "City").inner_text() and "Toronto" in row(p, "City").inner_text()
    q = panel_page("form_done_mixed")
    assert "the site filled it already" in row(q, "Sponsorship?").inner_text()
    assert "grey" in row(q, "Sponsorship?").get_attribute("class")
    assert "the field rejected it" in row(q, "Email").inner_text()
    assert row(q, "First name").get_by_role("img", name="Filled").count() == 1


# ---- questions, answered in the list (ported from test_questions.py)

ASK = """([qs, answering]) => { const s = structuredClone(window.__states.linked_manual);
  s.form = {found: true, fields: qs.length, fresh: 0, scanned: true, entries: qs.map((q) => ({id: q.id, frame: 0,
    sig: 's' + q.id, label: q.question, kind: q.kind, required: false, category: 'question', status: 'question',
    selected: false, skipped: false, owner: 'none', question: q.question, ...(q.options ? {options: q.options} : {})}))};
  s.app = {...s.app, answering};
  window.__push(s); }"""


def q(kind="text", options=None, question="Why us?", id="0:1"):
    return {"id": id, "kind": kind, "question": question, **({"options": options} if options else {})}


def ask(p, questions, answering=None):
    p.evaluate(ASK, [questions, answering or []])
    if questions:
        p.wait_for_selector(f"[role=group][aria-label='{questions[-1]['question']}']")


def answers(p):
    return [(m["field_id"], m["answer"]) for m in sent(p, "answer")]


@pytest.mark.parametrize("kind, options, control", [
    ("text", None, "input[type=text]"), ("textarea", None, "textarea"), ("radio", ["Yes", "No"], "button.option"),
    ("select", list("abcde"), "button.option"), ("select", list("abcdef"), "select"), ("combobox", None, "input[type=text]"),
    ("checkbox_group", ["a", "b"], "input[type=checkbox]"), ("radio", None, "input[type=text]"),
])
def test_which_control_a_question_gets(panel_page, kind, options, control):
    p = panel_page("linked_manual")
    ask(p, [q(kind, options)])
    assert p.locator(f".question-row {control}").count() >= 1


def test_option_buttons_submit_the_exact_option_text(panel_page):
    p = panel_page("linked_manual")
    ask(p, [q("radio", ["Yes", "No, I need <b>sponsorship</b>"], "Authorized?")])
    assert p.locator("button.option").all_inner_texts() == ["Yes", "No, I need <b>sponsorship</b>"]
    assert p.locator(".question-row b").count() == 0
    p.get_by_role("button", name="No, I need").click()
    assert answers(p) == [("0:1", "No, I need <b>sponsorship</b>")]
    assert sent(p, "answer")[0] == {"kind": "answer", "tabId": 7, "field_id": "0:1", "field_kind": "radio",
                                    "question": "Authorized?", "answer": "No, I need <b>sponsorship</b>",
                                    "options": ["Yes", "No, I need <b>sponsorship</b>"]}


def test_select_and_checkbox_group(panel_page):
    p = panel_page("linked_manual")
    ask(p, [q("select", list("abcdefg"), "Country", "0:1"), q("checkbox_group", ["Python", "Go", "Rust"], "Languages", "0:2")])
    country = p.locator("[aria-label='Country'].question-row")
    assert country.get_by_role("button", name="Save").is_disabled()
    country.get_by_role("combobox").select_option("e")
    country.get_by_role("button", name="Save").click()
    langs = p.locator("[aria-label='Languages'].question-row")
    assert langs.get_by_role("button", name="Save").is_disabled()
    langs.get_by_label("Rust").check()
    langs.get_by_label("Python").check()
    langs.get_by_role("button", name="Save").click()
    assert answers(p) == [("0:1", "e"), ("0:2", ["Python", "Rust"])]


@pytest.mark.parametrize("kind, tag", [("text", "input[type=text]"), ("textarea", "textarea")])
def test_free_text_submits_trimmed_text_and_never_empty(panel_page, kind, tag):
    p = panel_page("linked_manual")
    ask(p, [q(kind)])
    box, save = p.locator(f".question-row {tag}"), p.locator(".question-row").get_by_role("button", name="Save")
    assert save.is_disabled()
    box.fill("   ")
    assert save.is_disabled()
    box.fill("  Because <i>reasons</i>  ")
    save.click()
    assert answers(p) == [("0:1", "Because <i>reasons</i>")] and p.locator(".question-row i").count() == 0


def test_enter_submits_once_and_locks(panel_page):
    p = panel_page("linked_manual")
    ask(p, [q("text", None, "Phone?", "0:5")])
    box = p.locator(".question-row input[type=text]")
    box.fill("555")
    box.press("Enter")
    box.press("Enter")
    assert answers(p) == [("0:5", "555")] and box.is_disabled()
    ask(p, [q("radio", ["Yes", "No"], "Authorized?", "0:1")])
    p.get_by_role("button", name="Yes").dblclick()
    assert answers(p)[1:] == [("0:1", "Yes")] and p.get_by_role("button", name="No").is_disabled()


def test_a_question_being_saved_renders_disabled(panel_page):
    p = panel_page("linked_manual")
    ask(p, [q("radio", ["Yes", "No"], "Authorized?", "0:1"), q("text", None, "Phone?", "0:5")], answering=["0:1"])
    assert p.locator("button.option").evaluate_all("(bs) => bs.map((b) => b.disabled)") == [True, True]
    assert p.locator(".question-row input[type=text]").is_enabled()


def test_focus_and_draft_survive_pushes_and_a_view_switch(panel_page):
    p = panel_page("linked_manual")
    above, phone, pick = q("text", None, "Name?", "0:1"), q("text", None, "Phone?", "0:5"), \
        q("checkbox_group", ["a", "b"], "Pick", "0:7")
    ask(p, [above, phone, pick])
    box = p.locator("[aria-label='Phone?'].question-row input[type=text]")
    box.fill("555-12")
    ask(p, [phone, pick])                                       # "Name?" was answered: the phone input moves up
    assert box.input_value() == "555-12"
    assert p.evaluate("document.activeElement.getAttribute('aria-label')") == "Phone?"
    p.locator("[aria-label='Pick'].question-row").get_by_label("b").check()
    p.get_by_role("tab", name="Jobs").click()                    # away and back: the drafts are kept
    p.get_by_role("tab", name="Page").click()
    assert box.input_value() == "555-12"
    assert p.locator("[aria-label='Pick'].question-row").get_by_label("b").is_checked()
    ask(p, [pick])
    ask(p, [phone])                                              # the phone question left the list: its draft went
    assert box.input_value() == ""


def test_a_field_left_alone_offers_no_fill_or_edit(panel_page):
    q = panel_page("form_done_mixed")
    r = row(q, "Sponsorship?")
    assert r.get_by_role("button", name="Edit Sponsorship?", exact=False).count() == 0
    r.get_by_role("button", name="More for Sponsorship?").click()
    items = [i.inner_text() for i in q.get_by_role("menuitem").all()]
    assert "Fill" not in items and "Edit value" not in items and "Always ask me" not in items
    assert "Scroll to field" in items
