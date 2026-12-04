"""Filling fields through generic widget handlers, with read-back, refusals, user-edit tracking and outlines."""

WORKDAY = "https://acme.wd3.myworkdayjobs.com/en-US/careers/job/apply"
LINKEDIN = "https://www.linkedin.com/jobs/view/4012345678/"
# lets any focus hand-back a widget scheduled (animation frames, then a timer) run before asserting
AFTER_FRAMES = "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 0))))"
GREEN, AMBER, RED = "rgb(22, 163, 74)", "rgb(245, 158, 11)", "rgb(220, 38, 38)"


def fields(target):
    return {f["label"]: f for f in target.evaluate("__jc.snapshot.snapshotFields(document, 0, {probe: true})")}


def fill(target, field, value):
    return target.evaluate("([f, v]) => __jc.fill.fillField(f, v)", [field, value])


def fake_field(fid, kind="text", label="x"):
    return {"id": fid, "frame": 0, "kind": kind, "label": label, "required": False, "value": ""}


def test_controlled_input_keeps_value(page_for):
    p = page_for("controlled_input.html")
    name = fields(p)["Full name"]
    assert fill(p, name, "Ada Lovelace") == {"id": name["id"], "ok": True, "got": "Ada Lovelace"}
    p.focus("#full_name")
    p.evaluate("document.getElementById('full_name').blur()")      # the component re-renders its state on blur
    assert p.input_value("#full_name") == "Ada Lovelace"


def test_select_by_text(page_for):
    p = page_for("linkedin_easy_apply.html", LINKEDIN)
    sel = fields(p)["What is your level of proficiency in English?"]
    p.evaluate("window.__changes = 0; document.querySelector('[role=dialog] select')"
               ".addEventListener('change', () => window.__changes++)")
    assert fill(p, sel, "Professional") == {"id": sel["id"], "ok": True, "got": "Professional"}
    assert p.evaluate("document.querySelector('[role=dialog] select').value") == "Professional"
    assert p.evaluate("window.__changes") == 1
    assert fill(p, sel, "native OR bilingual")["got"] == "Native or bilingual"    # case-insensitive after exact
    miss = fill(p, sel, "Fluent")
    assert miss["ok"] is False and miss["error"] == "no matching option" and miss["got"] == "Native or bilingual"
    # an exact match wins over an earlier case-insensitive one
    p = page_for("plain_article.html")
    p.evaluate("""() => document.body.insertAdjacentHTML('beforeend',
      '<label for=s>Answer</label><select id=s><option value=a>yes</option><option value=b>Yes</option></select>')""")
    assert fill(p, fields(p)["Answer"], "Yes")["ok"] and p.input_value("#s") == "b"


def test_radio_choice(page_for):
    p = page_for("linkedin_easy_apply.html", LINKEDIN)
    radio = fields(p)["Are you legally authorized to work in Canada?"]
    assert fill(p, radio, "Yes") == {"id": radio["id"], "ok": True, "got": "Yes"}
    assert p.is_checked("[role=dialog] input[value=Yes]") and not p.is_checked("[role=dialog] input[value=No]")
    assert p.locator("[role=alertdialog]").count() == 0
    # Workday's zero-size radios: the change event reaches the page, so its follow-up question appears
    p = page_for("workday_step.html", WORKDAY)
    prev = fields(p)["Have you previously been employed by Acme?"]
    assert fill(p, prev, "yes")["got"] == "Yes"
    assert p.is_visible("#input-10")
    # Indeed's 1 px radios inside their labels
    p = page_for("indeed_apply.html", "https://smartapply.indeed.com/beta/indeedapply/form/questions/1")
    commute = fields(p)["Will you be able to reliably commute to Toronto, ON for this job?"]
    assert fill(p, commute, "Yes, I am planning to relocate")["ok"] and p.is_checked("#input-q_1-1")
    assert fill(p, commute, "Maybe")["error"] == "no matching option" and p.is_checked("#input-q_1-1")


def test_react_select_picks_option(page_for):
    p = page_for("react_select.html")
    p.evaluate("document.querySelector('.field-wrapper').style.marginTop = '3000px'")
    p.focus("#first_name")
    loc = fields(p)["Location (City)"]
    assert p.evaluate("window.scrollY") == 0      # the snapshot's probe puts the view back where it was
    assert fill(p, loc, "Toronto, ON, Canada") == {"id": loc["id"], "ok": True, "got": "Toronto, ON, Canada"}
    assert p.inner_text(".select__single-value") == "Toronto, ON, Canada"
    assert p.input_value("input[name=candidate-location]") == "Toronto, ON, Canada"
    # focus goes back where the user had it, and the page never scrolled
    assert p.evaluate("document.activeElement.id") == "first_name" and p.evaluate("window.scrollY") == 0
    assert fields(p)["Location (City)"]["value"] == "Toronto, ON, Canada"      # the snapshot reads the same value


def test_workday_dropdown_choice(page_for):
    p = page_for("workday_step.html", WORKDAY)
    by = fields(p)
    country = by["Country"]
    assert fill(p, country, "Canada") == {"id": country["id"], "ok": True, "got": "Canada"}
    assert p.inner_text("#input-4") == "Canada" and p.locator("[role=listbox]").count() == 0
    # the first option starting with the value is picked, but it is not the value: never ok
    assert fill(p, country, "United States") == {"id": country["id"], "ok": False, "got": "United States of America",
                                                 "error": "inexact pick: United States of America"}
    # nothing matches: Escape closes the list, the choice is unchanged, focus is handed back
    miss = fill(p, country, "Narnia")
    assert miss["ok"] is False and miss["got"] == "United States of America" and miss["error"] == "no matching option"
    p.evaluate(AFTER_FRAMES)
    assert p.locator("[role=listbox]").count() == 0 and p.evaluate("document.activeElement === document.body")
    # the split date: three plain inputs
    for part, v in (("Month", "01"), ("Day", "15"), ("Year", "2027")):
        assert fill(p, by[f"Expected Start Date ({part})"], v)["ok"]
    assert [p.input_value(f"#input-8-dateSection{s}-input") for s in ("Month", "Day", "Year")] == ["01", "15", "2027"]


# an editable combobox that lists every option while typing (no filtering), like a short typeahead; the
# chosen option shows in the input and its hidden id field
RELOCATE = """() => { document.body.insertAdjacentHTML('beforeend', `
  <label for="reloc">Open to relocation?</label>
  <input id="reloc" role="combobox" aria-autocomplete="list" aria-controls="reloc-lb" aria-expanded="false">
  <input type="hidden" id="reloc-id">
  <ul id="reloc-lb" role="listbox" hidden><li role="option">Yes</li><li role="option">Yes, within Canada</li>
    <li role="option">No</li></ul>`);
  const box = document.getElementById('reloc'), lb = document.getElementById('reloc-lb');
  const show = (on) => { lb.hidden = !on; box.setAttribute('aria-expanded', String(on)); };
  box.addEventListener('input', () => show(true));
  box.addEventListener('keydown', (e) => { if (e.key === 'Escape') show(false); });
  for (const o of lb.children) o.addEventListener('click', () => {
    box.value = o.textContent; document.getElementById('reloc-id').value = o.textContent; show(false); }); }"""

# a button combobox showing a stale answer, whose "No" option is ignored by the widget
STALE = """() => { document.body.insertAdjacentHTML('beforeend', `
  <span id="sp-l">Sponsorship needed?</span>
  <button type="button" id="sp" aria-haspopup="listbox" aria-labelledby="sp-l" aria-expanded="false"
          aria-controls="sp-lb">Not applicable</button>
  <ul id="sp-lb" role="listbox" hidden><li role="option">Not applicable</li><li role="option">No</li>
    <li role="option">Yes</li></ul>`);
  const b = document.getElementById('sp'), lb = document.getElementById('sp-lb');
  const show = (on) => { lb.hidden = !on; b.setAttribute('aria-expanded', String(on)); };
  b.addEventListener('click', () => show(lb.hidden));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') show(false); });
  for (const o of lb.children) o.addEventListener('click', () => {
    if (o.textContent !== 'No') b.textContent = o.textContent; show(false); }); }"""


def test_combobox_readback_is_exact(page_for):
    p = page_for("plain_article.html")
    p.evaluate(RELOCATE)
    p.evaluate(STALE)
    by = fields(p)
    reloc, spons = by["Open to relocation?"], by["Sponsorship needed?"]
    # a stale value that merely starts like the target is not the target
    assert fill(p, spons, "No") == {"id": spons["id"], "ok": False, "got": "Not applicable",
                                    "error": "value did not stick"}
    # options were shown and none was picked: never ok, and the typed query doesn't stay in the box
    assert fill(p, reloc, "Narnia") == {"id": reloc["id"], "ok": False, "got": "", "error": "no matching option"}
    assert p.input_value("#reloc") == "" and p.input_value("#reloc-id") == ""
    assert p.evaluate("document.getElementById('reloc-lb').hidden")
    assert fill(p, reloc, "Yes, within Canada") == {"id": reloc["id"], "ok": True, "got": "Yes, within Canada"}
    assert fill(p, reloc, "yes,  WITHIN canada") == {"id": reloc["id"], "ok": True, "got": "Yes, within Canada"}
    # a free-text typeahead that never shows a popup: the typed text is the value
    p.evaluate("document.body.insertAdjacentHTML('beforeend', "
               "'<label for=city>City</label><input id=city role=combobox aria-autocomplete=list>')")
    city = fields(p)["City"]
    assert fill(p, city, "Toronto") == {"id": city["id"], "ok": True, "got": "Toronto"}


def test_ambiguous_comma_part_picks_nothing(page_for):
    # "Yes, I will relocate" is not a location: two options start with "Yes", so nothing is clicked
    p = page_for("plain_article.html")
    p.evaluate(RELOCATE)
    reloc = fields(p)["Open to relocation?"]
    assert fill(p, reloc, "Yes, I will relocate") == {"id": reloc["id"], "ok": False, "got": "",
                                                       "error": "ambiguous option"}
    assert p.input_value("#reloc") == "" and p.input_value("#reloc-id") == ""
    assert p.evaluate("document.getElementById('reloc-lb').hidden")
    # exactly one option starts with the first comma part: picked, but reported as inexact
    assert fill(p, reloc, "No, not now") == {"id": reloc["id"], "ok": False, "got": "No", "error": "inexact pick: No"}


def test_empty_value_touches_nothing(page_for):
    p = page_for("workday_step.html", WORKDAY)
    by = fields(p)
    country = by["Country"]
    assert fill(p, country, "Mexico")["ok"]
    opens = p.evaluate("window.__listboxOpens")
    assert fill(p, country, "") == {"id": country["id"], "ok": False, "error": "no value"}
    assert fill(p, country, []) == {"id": country["id"], "ok": False, "error": "no value"}
    assert p.inner_text("#input-4") == "Mexico" and p.evaluate("window.__listboxOpens") == opens
    p.fill("#input-5", "Ada")
    assert fill(p, by["Given Name(s)"], "  ")["error"] == "no value" and p.input_value("#input-5") == "Ada"
    assert fill(p, by["Have you previously been employed by Acme?"], [])["error"] == "no value"


def test_checkbox_group_validated_first_and_consent_left_alone(page_for):
    p = page_for("consent.html")
    p.evaluate("""() => document.getElementById('application').insertAdjacentHTML('beforeend', `
      <fieldset><legend>Contact preferences</legend>
        <label><input type="checkbox" name="c1" checked> Email me job alerts</label>
        <label><input type="checkbox" name="c2"> Text me interview reminders</label>
        <label><input type="checkbox" name="c3" checked> I agree to the privacy policy</label></fieldset>`)""")
    group = fields(p)["Contact preferences"]
    state = "() => [1, 2, 3].map(i => document.querySelector(`input[name=c${i}]`).checked)"
    # an unknown option: nothing changes
    r = fill(p, group, ["Text me interview reminders", "Carrier pigeon"])
    assert r["ok"] is False and r["error"] == "option not found: Carrier pigeon"
    assert p.evaluate(state) == [True, False, True]
    # the requested option is ticked; boxes the extension did not tick (the site's, the consent box) stay as they are
    assert fill(p, group, ["Text me interview reminders"]) == {"id": group["id"], "ok": True,
        "got": ["Email me job alerts", "Text me interview reminders", "I agree to the privacy policy"]}
    assert p.evaluate(state) == [True, True, True]


def test_consent_option_refused_in_every_kind(page_for):
    p = page_for("plain_article.html")
    p.evaluate("""() => document.body.insertAdjacentHTML('beforeend', `
      <fieldset><legend>Data processing</legend>
        <label><input type="radio" name="dp" value="a"> I agree to the privacy policy</label>
        <label><input type="radio" name="dp" value="b"> Ask me later</label></fieldset>
      <label for="t">Terms</label><select id="t"><option>Choose</option><option>I accept the terms</option>
        <option>Not now</option></select>`)""")
    p.evaluate(RELOCATE)
    by = fields(p)
    assert fill(p, by["Data processing"], "I agree to the privacy policy") == {
        "id": by["Data processing"]["id"], "ok": False, "error": "refused"}
    assert not p.is_checked("input[value=a]")
    assert fill(p, by["Terms"], "I accept the terms")["error"] == "refused" and p.input_value("#t") == "Choose"
    assert fill(p, by["Open to relocation?"], "I consent to relocation")["error"] == "refused"
    # the only option starting with the value is a consent one: not clicked
    p.evaluate("document.getElementById('reloc-lb').insertAdjacentHTML('beforeend', "
               "'<li role=option>Maybe, I acknowledge the risks</li>')")
    assert fill(p, by["Open to relocation?"], "Maybe")["error"] == "refused"
    assert p.input_value("#reloc") == "" and p.evaluate("document.getElementById('reloc-lb').hidden")


def test_consent_checkbox_refused(page_for):
    p = page_for("consent.html")
    consent = fields(p)["I agree to the privacy policy"]
    assert fill(p, consent, True) == {"id": consent["id"], "ok": False, "error": "refused"}
    assert not p.is_checked("#privacy_consent")
    # Ruling 15: a consent option inside a checkbox group is refused; the other options are still ticked
    p.evaluate("""() => document.getElementById('application').insertAdjacentHTML('beforeend', `
      <fieldset><legend>Contact preferences</legend>
        <label><input type="checkbox" name="c1"> Email me job alerts</label>
        <label><input type="checkbox" name="c2"> Text me interview reminders</label>
        <label><input type="checkbox" name="c3"> I acknowledge the terms of use</label></fieldset>`)""")
    group = fields(p)["Contact preferences"]
    assert group["kind"] == "checkbox_group"
    r = fill(p, group, ["Email me job alerts", "I acknowledge the terms of use"])
    assert r["ok"] is False and r["error"] == "refused" and r["got"] == ["Email me job alerts"]
    assert [p.is_checked(f"input[name=c{i}]") for i in (1, 2, 3)] == [True, False, False]


NOT_CONSENT_QUESTIONS = ["Certifications", "Are you AWS certified?", "Do you hold a PMP certification?",
                         "experience with data processing pipelines", "Privacy engineering experience",
                         "Terms of employment preferred", "Do you have experience with data retention policies?"]
CONSENT_QUESTIONS = ["I certify that the information is accurate", "Do you consent to us keeping your data?",
                     "I have read the Privacy Policy", "I agree to the Terms of Service",
                     # second person (Ruling 26)
                     "Do you certify that the information provided is accurate?",
                     "Do you acknowledge that you have read our applicant notice?", "Privacy acknowledgement",
                     "Do you agree to the terms?", "Do you agree to be contacted by text message?"]


def test_consent_question_pattern_is_narrow(page_for):
    p = page_for("plain_article.html")
    p.evaluate("document.body.insertAdjacentHTML('beforeend', '<input id=t data-jc-id=\"0:9\">')")
    for label in NOT_CONSENT_QUESTIONS:
        assert fill(p, fake_field("0:9", label=label), "AWS SA Pro")["ok"] is True, label
    p.evaluate("document.getElementById('t').value = ''")
    for label in CONSENT_QUESTIONS:
        assert fill(p, fake_field("0:9", label=label), "x") == {"id": "0:9", "ok": False, "error": "refused"}, label
    assert p.input_value("#t") == ""


def test_password_refused(page_for):
    p = page_for("login.html")
    p.evaluate("document.getElementById('password').dataset.jcId = '0:99'")
    assert fill(p, fake_field("0:99", label="Password"), "hunter2") == {"id": "0:99", "ok": False, "error": "refused"}
    assert p.input_value("#password") == ""


def test_buttons_never_clicked(page_for):
    # a Next button posing as a field
    p = page_for("linkedin_easy_apply.html", LINKEDIN)
    p.evaluate("document.querySelector('[data-easy-apply-next-button]').dataset.jcId = '0:90'")
    assert fill(p, fake_field("0:90", "combobox"), "Next")["error"] == "refused"
    assert "What is your desired salary (CAD)?" not in fields(p)
    # a submit button
    p = page_for("consent.html")
    p.evaluate("""() => { const f = document.getElementById('application');
      f.addEventListener('submit', (e) => { e.preventDefault(); window.__submitted = true; });
      f.querySelector('button[type=submit]').dataset.jcId = '0:91'; }""")
    assert fill(p, fake_field("0:91", "combobox"), "Submit application")["error"] == "refused"
    # an option rendered inside a submit-type button is never clicked
    p.evaluate("""() => document.getElementById('application').insertAdjacentHTML('beforeend', `
      <label for="team">Team</label>
      <input id="team" role="combobox" aria-autocomplete="list" aria-controls="team-lb">
      <div id="team-lb" role="listbox"><button><span role="option">Platform</span></button></div>`)""")
    r = fill(p, fields(p)["Team"], "Platform")
    assert r["ok"] is False and r["error"] == "refused"
    assert p.evaluate("window.__submitted") is None


def test_failed_readback_reports_not_ok(page_for):
    p = page_for("plain_article.html")
    p.evaluate("""() => { document.body.insertAdjacentHTML('beforeend', '<label for=zip>Postal code</label><input id=zip>');
      const z = document.getElementById('zip');
      z.addEventListener('input', () => { z.value = ''; }); }""")
    r = fill(p, fields(p)["Postal code"], "M5V 2T6")
    assert r["ok"] is False and r["got"] == ""


def test_contenteditable_and_shadow_root(page_for):
    p = page_for("plain_article.html")
    p.evaluate("""() => { document.body.insertAdjacentHTML('beforeend', '<div contenteditable="true" aria-label="Cover note"></div>');
      window.__inputs = 0; document.querySelector('[contenteditable]').addEventListener('input', () => window.__inputs++); }""")
    note = fields(p)["Cover note"]
    assert fill(p, note, "Hello there") == {"id": note["id"], "ok": True, "got": "Hello there"}
    assert p.evaluate("window.__inputs") == 1
    p = page_for("shadow_form.html")
    by = fields(p)
    assert fill(p, by["Years of experience"], "7")["ok"] and fill(p, by["Willing to relocate?"], "No")["ok"]
    assert p.evaluate("""() => document.querySelector('acme-apply-form').shadowRoot
      .querySelector('acme-field-group').shadowRoot.getElementById('years').value""") == "7"


def test_user_edit_tracked(page_for):
    p = page_for("workday_step.html", WORKDAY)
    by = fields(p)
    p.evaluate("__jc.fill.trackUserEdits()")

    def edited(label):
        return p.evaluate("(id) => __jc.fill.userEdited(id)", by[label]["id"])

    assert not edited("Given Name(s)")
    p.fill("#input-5", "My Own")                                   # trusted typing
    assert edited("Given Name(s)")
    # the script's own fills are not user edits, though Chrome marks a radio's change event trusted
    assert fill(p, by["Have you previously been employed by Acme?"], "No")["ok"]
    assert fill(p, by["Family Name"], "Lovelace")["ok"]
    assert fill(p, by["Country"], "Canada")["ok"]
    assert not edited("Have you previously been employed by Acme?") and not edited("Family Name")
    assert not edited("Country")
    # an option clicked in a popup counts for the combobox that owns it (the popup opened by a script)
    p.evaluate("document.getElementById('input-4').click()")
    assert not edited("Country")
    p.locator("[role=option]", has_text="Mexico").click()
    assert edited("Country")


def test_keyboard_pick_tracked(page_for):
    # type-ahead, arrows and Enter fire only keydown events
    p = page_for("workday_step.html", WORKDAY)
    country = fields(p)["Country"]
    p.evaluate("__jc.fill.trackUserEdits()")
    p.focus("#input-4")
    p.keyboard.press("Shift")
    p.keyboard.press("Tab")                                         # moving through the form is not an edit
    assert not p.evaluate("(id) => __jc.fill.userEdited(id)", country["id"])
    p.focus("#input-4")
    for key in ("ArrowDown", "ArrowDown", "ArrowDown", "Enter"):    # open, Canada, Mexico, pick
        p.keyboard.press(key)
    assert p.inner_text("#input-4") == "Mexico"
    assert p.evaluate("(id) => __jc.fill.userEdited(id)", country["id"])


def test_user_edit_during_a_fill_tracked(page_for):
    p = page_for("react_select.html")
    loc = fields(p)["Location (City)"]
    p.evaluate("__jc.fill.trackUserEdits()")
    edited = "(id) => __jc.fill.userEdited(id)"
    assert fill(p, loc, "Toronto, ON, Canada")["ok"] and not p.evaluate(edited, loc["id"])   # our own typing and click
    # the user types into the field while the script is still typing into it
    p.evaluate("([f, v]) => { window.__pending = __jc.fill.fillField(f, v); }", [loc, "Vancouver, BC, Canada"])
    p.wait_for_function("document.activeElement && document.activeElement.id === 'candidate-location'")
    p.keyboard.type("Z")
    p.evaluate("window.__pending")
    assert p.evaluate(edited, loc["id"])


def test_outline_field_and_chosen_option(page_for):
    p = page_for("linkedin_easy_apply.html", LINKEDIN)
    by = fields(p)
    years, radio = by["How many years of work experience do you have with Python?"], by[
        "Are you legally authorized to work in Canada?"]
    rects = "() => [...document.querySelectorAll('[role=dialog] *')].map(e => JSON.stringify(e.getBoundingClientRect()))"
    before = p.evaluate(rects)
    style = "(sel) => { const s = getComputedStyle(document.querySelector(sel)); return [s.outlineColor, s.outlineStyle, s.outlineOffset]; }"
    p.evaluate("(f) => __jc.mark.outline(f, 'green')", years)
    assert p.evaluate(style, "[role=dialog] input[type=text]") == [GREEN, "solid", "2px"]
    # a group: the chosen option's container, not the whole group
    fill(p, radio, "Yes")
    p.evaluate("(f) => __jc.mark.outline(f, 'amber')", radio)
    assert p.evaluate(style, "[data-test-text-selectable-option='0']")[0] == AMBER
    assert p.evaluate(style, "[role=dialog] fieldset")[1] == "none"
    # outlining again replaces the colour; a new choice moves the outline
    fill(p, radio, "No")
    p.evaluate("(f) => __jc.mark.outline(f, 'red')", radio)
    assert p.evaluate(style, "[data-test-text-selectable-option='1']")[0] == RED
    assert p.evaluate(style, "[data-test-text-selectable-option='0']")[1] == "none"
    assert p.evaluate(rects) == before                               # outlines never move anything
    # a group with nothing chosen: the whole group
    p = page_for("workday_step.html", WORKDAY)
    prev = fields(p)["Have you previously been employed by Acme?"]
    p.evaluate("(f) => __jc.mark.outline(f, 'red')", prev)
    assert p.evaluate(style, "fieldset[data-automation-id=previousWorker]")[0] == RED


def test_scroll_to_field(page_for):
    p = page_for("workday_step.html", WORKDAY)
    p.evaluate("document.querySelector('[data-automation-id=formField-phone-number]').style.marginTop = '3000px'")
    phone = fields(p)["Phone Number"]
    assert p.evaluate("window.scrollY") == 0
    assert p.evaluate("(id) => __jc.mark.scrollToField(id)", phone["id"]) is True
    p.wait_for_function("() => { const r = document.getElementById('input-7').getBoundingClientRect();"
                        " return r.top >= 0 && r.bottom <= innerHeight; }")
    assert p.evaluate("(id) => __jc.mark.scrollToField(id)", "0:999") is False


# ---- stopping a fill, and the user's activity (Task 8)

def test_abort_stops_before_the_next_field(page_for):                         # G4
    p = page_for("lever_apply.html")
    ids = [f["id"] for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0)") if f["kind"] in ("text", "email", "tel")][:3]
    out = p.evaluate("""async (ids) => {
      const items = ids.map((id) => ({id, action: 'fill', value: 'x@y.test', source: 'profile'}));
      const run = __jc.fill.applyItems(items, {run: 7});
      __jc.fill.abortRun(7);                       // before the first await resolves
      return (await run).map((r) => r.state); }""", ids)
    assert out[0] in ("filled", "failed") and out[1:] == ["stopped", "stopped"]
    # another run is not affected
    out = p.evaluate("""(ids) => __jc.fill.applyItems(ids.slice(1).map((id) => ({id, action: 'fill', value: 'a@b.test',
        source: 'profile'})), {run: 8}).then((r) => r.map((x) => x.state))""", ids)
    assert out == ["filled", "filled"]


def test_focus_needing_fill_waits_while_user_is_in_another_field(page_for):
    p = page_for("workday_step.html", WORKDAY)
    by = {f["label"]: f for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0)")}   # passive: nothing opened
    p.focus("#input-5")                                                      # the user is typing a name
    out = p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'Canada', source: 'profile'}])",
                     by["Country"]["id"])
    assert out == [{"id": by["Country"]["id"], "state": "stopped"}]
    assert p.evaluate("document.activeElement.id") == "input-5"
    assert p.evaluate("window.__listboxOpens || 0") == 0
    # a text field still fills (no focus needed), and with focus on nothing the combobox fills too
    p.evaluate("document.activeElement.blur()")
    out = p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'Canada', source: 'profile'}])",
                     by["Country"]["id"])
    assert out[0]["state"] == "filled"


def test_activity_reports_user_typing_not_ours(page_for):
    p = page_for("lever_apply.html")
    by = fields(p)
    p.evaluate("() => { window.__act = []; __jc.fill.watchActivity(document, (id) => window.__act.push(id ?? null)); }")
    p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'Sam', source: 'profile'}])", by["Full name"]["id"])
    assert p.evaluate("window.__act.length") == 0
    p.click("input[name=email]")
    p.keyboard.type("ab")
    acts = p.evaluate("window.__act")
    assert len(acts) >= 1 and set(acts) == {by["Email"]["id"]}
    p.click("h1, h2, h3, p >> nth=0")                                        # a click outside any field: no report
    assert p.evaluate("window.__act.length") == len(acts)


def test_a_click_into_a_text_field_is_not_an_edit(page_for):
    # clicking (or tabbing) into a text field to read or select it leaves it the extension's to fill; typing takes it
    p = page_for("lever_apply.html")
    by = fields(p)
    email = by["Email"]["id"]
    p.evaluate("""() => { __jc.fill.trackUserEdits(); window.__act = [];
      __jc.fill.watchActivity(document, (id, focus) => window.__act.push([id ?? null, !!focus])); }""")
    p.click("input[name=email]")
    assert p.evaluate("window.__act") == [[email, True]]            # still reported: a running fill pauses
    assert not p.evaluate("(id) => __jc.fill.userEdited(id)", email)
    p.keyboard.type("a")
    assert p.evaluate("window.__act")[-1] == [email, False]
    assert p.evaluate("(id) => __jc.fill.userEdited(id)", email)


def test_a_fill_never_writes_into_an_element_now_asking_another_question(page_for):
    # a page that renders its next question into the same element keeps our tag on it: the value is for the old one
    p = page_for("lever_apply.html")
    by = fields(p)
    email = by["Email"]["id"]
    apply = "(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'sam@example.com', source: 'profile'}])"
    p.evaluate("""() => document.querySelector('input[name=email]').closest('label')
      .querySelector('.application-label').firstChild.textContent = 'Referral code'""")
    out = p.evaluate(apply, email)
    assert out[0]["state"] == "failed" and out[0]["error"] == "not found"
    assert p.evaluate("document.querySelector('input[name=email]').value") == ""
    # the same question (its label only tidied) still fills
    p.evaluate("""() => document.querySelector('input[name=email]').closest('label')
      .querySelector('.application-label').firstChild.textContent = 'Email address'""")
    assert p.evaluate(apply, email)[0]["state"] == "filled"
