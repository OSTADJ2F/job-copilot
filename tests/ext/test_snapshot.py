"""Field snapshot: labels, kinds, options, visibility and stable IDs on real-ish application forms."""
import re

WORKDAY = "https://acme.wd3.myworkdayjobs.com/en-US/careers/job/apply"
LINKEDIN = "https://www.linkedin.com/jobs/view/4012345678/"
COUNTRIES = ["Canada", "Mexico", "United Kingdom", "United States of America"]
# lets any focus hand-back a widget scheduled (animation frames, then a timer) run before asserting
AFTER_FRAMES = "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 0))))"


def snap(target, frame=0):
    return target.evaluate("(f) => __jc.snapshot.snapshotFields(document, f)", frame)


def by_label(fields):
    return {f["label"]: f for f in fields}


def starting(fields, prefix):
    return next(f for f in fields if f["label"].startswith(prefix))


LEVER_LABELS = [
    ("Resume/CV", "file", True), ("Full name", "text", True), ("Email", "email", True), ("Phone", "text", False),
    ("Current location", "text", True), ("Current company", "text", False), ("LinkedIn URL", "text", False),
    ("GitHub URL", "text", False), ("Portfolio URL", "text", False),
    ("Language Skill(s) (Check all that apply)", "checkbox_group", True),
    ("Preferred Name | What would you like us to call you?", "text", False),
    ("Name Pronunciation | How do you pronounce your name?", "text", False),
    ("Are you legally authorized to work in the country for which you are applying?", "radio", True),
    ("Will you now or in the future require sponsorship for employment visa status (e.g., H-1B, etc.)?", "radio", True),
    ('Which university are you currently attending or did you last attend? Please select "Other (School Not Listed)"'
     " if your school is not listed.", "select", True),
    ("Please tell us how you heard about this opportunity.", "select", True),
    ("What has been your favorite project or proudest accomplishment? Why?", "textarea", False),
    ("Why do you want to work at Palantir?", "textarea", False),
    ("As part of our interview process, we may use AI notetakers to transcribe conversations for accuracy and"
     " efficiency. Please see our candidate privacy policy for more information on how we process your data. Your"
     " decision to opt in or out of this tooling will not impact your candidacy.", "radio", True),
    ("Are you a Singapore citizen?", "radio", True), ("Are you a Singapore permanent resident?", "radio", True),
    ("Additional information", "textarea", False),
]


def test_lever_labels_kinds_required(page_for):
    fields = snap(page_for("lever_apply.html"))
    assert [(f["label"], f["kind"], f["required"]) for f in fields] == LEVER_LABELS
    by = by_label(fields)
    assert {"label": "Full name", "kind": "text", "required": True}.items() <= by["Full name"].items()
    assert by["Current location"]["maxlength"] == 100 and by["Full name"]["value"] == ""
    assert by["LinkedIn URL"]["section"] == "Links" and by["Full name"]["section"] == "Submit your application"
    langs = starting(fields, "Language Skill(s)")
    assert len(langs["options"]) == 33 and langs["options"][0] == "English (ENG)" and langs["value"] == []
    spons = starting(fields, "Will you now or in the future")
    assert spons["options"] == ["Yes", "No"] and spons["value"] is None
    heard = starting(fields, "Please tell us how you heard")
    assert "BuiltIn" in heard["options"] and "Select..." not in heard["options"] and heard["value"] == ""
    assert all(f["frame"] == 0 and re.fullmatch(r"0:\d+", f["id"]) for f in fields)


def test_ashby_labels_and_hidden_native_inputs(page_for):
    fields = snap(page_for("ashby_apply.html"))
    by = by_label(fields)
    assert by["Legal Name"]["kind"] == "text" and by["Legal Name"]["required"]
    assert by["Phone"]["kind"] == "tel" and by["Email"]["kind"] == "email"
    # 1 px clipped file inputs behind "Upload File" buttons are still fields
    assert by["Resume"]["kind"] == "file" and by["Resume"]["required"] and ".pdf" in by["Resume"]["accept"]
    assert by["Cover Letter"]["kind"] == "file" and not by["Cover Letter"]["required"]
    # the <label for> points at nothing, so the label comes from the text before the field
    loc = by["Where do you plan on working from (for payroll tax purposes)?"]
    assert loc["kind"] == "combobox" and loc["options"] == []
    yes_no = by["Do you have a minimum of 7 years of experience building software?"]
    assert yes_no["kind"] == "checkbox" and yes_no["value"] is False
    sms = by["SMS"]
    assert sms["kind"] == "radio" and sms["options"] == [
        "Yes - I consent to receiving SMS text messages", "No - I do not consent to receiving SMS text messages"]
    assert by["Please elaborate on your experience building software in AWS (with Terraform)"]["kind"] == "textarea"


def test_radio_group_one_field_with_options(page_for):
    fields = snap(page_for("linkedin_easy_apply.html", LINKEDIN))
    radios = [f for f in fields if f["kind"] == "radio"]
    assert len(radios) == 1 and radios[0]["options"] == ["Yes", "No"]
    assert radios[0]["label"] == "Are you legally authorized to work in Canada?" and radios[0]["required"]
    # only the modal's fields: the page behind it (global search included) is aria-hidden
    assert [(f["label"], f["kind"]) for f in fields] == [
        ("Are you legally authorized to work in Canada?", "radio"),
        ("What is your level of proficiency in English?", "select"),
        ("How many years of work experience do you have with Python?", "text"),
    ]
    sel = by_label(fields)["What is your level of proficiency in English?"]
    assert sel["options"] == ["None", "Conversational", "Professional", "Native or bilingual"] and sel["value"] == ""


def test_workday_dropdown_is_combobox_with_options(page_for):
    p = page_for("workday_step.html", WORKDAY)
    fields = snap(p)
    by = by_label(fields)
    country = by["Country"]
    assert country["kind"] == "combobox" and country["required"]
    assert country["options"] == ["Canada", "Mexico", "United Kingdom", "United States of America"]
    assert country["value"] == ""                              # "Select One" is a prompt, not a value
    # one click-open, then Escape: the listbox is gone, nothing was chosen, focus is back where it was
    assert p.evaluate("document.querySelector('[role=listbox]')") is None
    assert p.evaluate("document.getElementById('input-4').textContent") == "Select One"
    assert p.evaluate("document.activeElement === document.body")
    # the split date: three inputs named by their group
    assert [by[f"Expected Start Date ({part})"]["kind"] for part in ("Month", "Day", "Year")] == ["text"] * 3
    assert by["Expected Start Date (Year)"]["maxlength"] == 4
    # zero-size native radios behind visible labels are one field; the hidden follow-up question is skipped
    prev = by["Have you previously been employed by Acme?"]
    assert prev["kind"] == "radio" and prev["options"] == ["Yes", "No"] and prev["required"]
    assert "Previous Employee ID" not in by
    assert not any("Save and Continue" in f["label"] for f in fields)


def test_combobox_options_from_click_open(page_for):
    p = page_for("test_form.html")
    p.focus("#first_name")
    relocate = by_label(snap(p))["Open to relocation?"]
    assert relocate["kind"] == "combobox" and relocate["options"] == ["Yes", "No"] and relocate["required"]
    assert p.evaluate("document.activeElement.id") == "first_name"
    assert p.evaluate("document.getElementById('relocate-shown').innerText") == ""


def test_combobox_probe_leaves_the_page_alone(page_for):
    # a typeahead with nothing to show: no Escape is sent, so LinkedIn's modal doesn't ask to discard
    p = page_for("linkedin_easy_apply.html", LINKEDIN)
    p.evaluate("""() => document.querySelector('.jobs-easy-apply-form-section__grouping').insertAdjacentHTML('beforeend',
      '<label for=city>City</label><input id=city role=combobox aria-autocomplete=list aria-expanded=false>')""")
    assert by_label(snap(p))["City"]["options"] == []
    assert p.evaluate("document.querySelector('[role=alertdialog]')") is None
    # opening a combobox far down the page doesn't scroll the user's view
    p = page_for("workday_step.html", WORKDAY)
    p.evaluate("document.querySelector('[data-automation-id=formField-countryDropdown]').style.marginTop = '3000px'")
    assert by_label(snap(p))["Country"]["options"][0] == "Canada"
    assert p.evaluate("window.scrollY") == 0


def test_combobox_probe_keeps_the_scroll_position(page_for):
    # react-select's own mousedown focuses its input without preventScroll; the probe puts the view back
    p = page_for("react_select.html")
    p.evaluate("document.querySelector('.field-wrapper').style.marginTop = '3000px'")
    snap(p)
    assert p.evaluate("[window.__menuOpens, window.scrollY]") == [1, 0]
    # the same inside a scrolled container
    p = page_for("react_select.html")
    p.evaluate("""() => { const form = document.getElementById('application-form'), box = document.createElement('div');
      box.id = 'box'; box.style.cssText = 'height: 200px; overflow: auto'; form.before(box); box.append(form);
      document.querySelector('.field-wrapper').style.marginTop = '1000px'; }""")
    snap(p)
    assert p.evaluate("[window.__menuOpens, document.getElementById('box').scrollTop, window.scrollY]") == [1, 0, 0]


def test_focus_restored_after_the_widget_hands_it_back(page_for):
    # Workday's popup closes in a later commit and refocuses its button two frames after Escape;
    # the snapshot waits for that, then puts focus back where the user had it
    p = page_for("workday_step.html", WORKDAY)
    p.focus("#input-5")
    assert by_label(snap(p))["Country"]["options"] == COUNTRIES
    p.evaluate(AFTER_FRAMES)
    assert p.evaluate("document.activeElement.id") == "input-5"
    assert p.evaluate("document.querySelector('[role=listbox]')") is None


def test_each_combobox_probed_once(page_for):
    p = page_for("workday_step.html", WORKDAY)
    assert by_label(snap(p))["Country"]["options"] == COUNTRIES
    assert by_label(snap(p))["Country"]["options"] == COUNTRIES          # remembered, not reopened
    assert p.evaluate("window.__listboxOpens") == 1
    p = page_for("react_select.html")
    snap(p)
    snap(p)
    assert p.evaluate("window.__menuOpens") == 1                         # an empty result is remembered too


def test_combobox_the_user_is_on_is_left_alone(page_for):
    p = page_for("react_select.html")
    p.focus("#candidate-location")
    assert by_label(snap(p))["Location (City)"]["options"] == []
    assert p.evaluate("window.__menuOpens || 0") == 0
    assert p.evaluate("document.activeElement.id") == "candidate-location"
    # a popup the user opened is read as it is, and stays open
    p = page_for("workday_step.html", WORKDAY)
    p.click("#input-4")
    assert by_label(snap(p))["Country"]["options"] == COUNTRIES
    assert p.evaluate("window.__listboxOpens") == 1 and p.locator("[role=listbox]").count() == 1


def test_open_comboboxes_false_never_interacts(page_for):
    p = page_for("workday_step.html", WORKDAY)
    fields = p.evaluate("__jc.snapshot.snapshotFields(document, 0, {openComboboxes: false})")
    assert by_label(fields)["Country"]["options"] == []
    assert p.evaluate("window.__listboxOpens || 0") == 0
    p.click("#input-4")                                                  # rendered options are still read
    fields = p.evaluate("__jc.snapshot.snapshotFields(document, 0, {openComboboxes: false})")
    assert by_label(fields)["Country"]["options"] == COUNTRIES


def test_combobox_values_read_as_displayed(page_for):
    # react-select empties its input on a pick and shows the choice beside it
    p = page_for("react_select.html")
    p.fill("#candidate-location", "Toronto")
    p.locator("[role=option]", has_text="Toronto, ON, Canada").click()
    assert by_label(snap(p))["Location (City)"]["value"] == "Toronto, ON, Canada"
    # a button combobox: its prompt reads as no value, its choice as the value
    p = page_for("workday_step.html", WORKDAY)
    assert by_label(snap(p))["Country"]["value"] == ""
    p.click("#input-4")
    p.locator("[role=option]", has_text="Canada").click()
    assert by_label(snap(p))["Country"]["value"] == "Canada"


def test_empty_combobox_value_never_label_or_hint_text(page_for):
    p = page_for("plain_article.html")
    p.evaluate("""() => document.body.insertAdjacentHTML('beforeend', `
      <div class="field">
        <div id="city-label">City</div>
        <input id="city" role="combobox" aria-autocomplete="list" aria-labelledby="city-label">
        <span class="hint">Start typing your city</span>
      </div>`)""")
    city = by_label(snap(p))["City"]
    assert city["kind"] == "combobox" and city["value"] == ""


def test_combobox_value_bounded_to_its_own_control(page_for):
    # two toggle-less react-select-style comboboxes in one label-free row: a chosen value belongs to its own field
    p = page_for("plain_article.html")
    p.evaluate("""() => document.body.insertAdjacentHTML('beforeend', `
      <div class="row">
        <div class="select__control"><div class="select__single-value">Toronto, ON, Canada</div>
          <input id="home" role="combobox" aria-autocomplete="list" aria-label="Home city"></div>
        <div class="select__control"><input id="work" role="combobox" aria-autocomplete="list" aria-label="Work city"></div>
      </div>`)""")
    by = by_label(snap(p))
    assert by["Home city"]["value"] == "Toronto, ON, Canada" and by["Work city"]["value"] == ""


def test_one_failing_combobox_probe_never_fails_the_snapshot(page_for):
    p = page_for("plain_article.html")
    p.evaluate("""() => { document.body.insertAdjacentHTML('beforeend', `
        <label for="team">Team</label><input id="team" role="combobox" aria-autocomplete="list">
        <label for="nick">Nickname</label><input id="nick">`);
      const team = document.getElementById('team');
      window.__probes = 0;
      team.addEventListener('pointerdown', () => window.__probes++);
      team.focus = () => { throw new Error('site focus override blew up'); }; }""")
    by = by_label(snap(p))
    assert by["Team"]["options"] == [] and by["Nickname"]["kind"] == "text"
    p.evaluate("delete document.getElementById('team').focus")      # the failure wasn't remembered: retried once
    snap(p)
    snap(p)
    assert p.evaluate("window.__probes") == 2


def test_field_removed_mid_snapshot_is_skipped(page_for):
    # opening a combobox re-renders the page and drops a later field: the snapshot skips it
    p = page_for("plain_article.html")
    p.evaluate("""() => { document.body.insertAdjacentHTML('beforeend', `
        <label for="team">Team</label><input id="team" role="combobox" aria-autocomplete="list">
        <span id="nick-label">Nickname</span><input id="nick" aria-labelledby="nick-label">`);
      document.getElementById('team').addEventListener('pointerdown', () => document.getElementById('nick').remove()); }""")
    assert [f["label"] for f in snap(p)] == ["Team"]


def test_react_select_lazy_options_left_unchosen(page_for):
    p = page_for("react_select.html")
    loc = by_label(snap(p))["Location (City)"]
    # an async search list shows options only after typing: none are read and nothing is typed or picked
    assert loc["kind"] == "combobox" and loc["options"] == [] and loc["required"] and loc["value"] == ""
    assert p.evaluate("document.querySelector('.select__menu')") is None
    assert p.evaluate("document.querySelector('input[name=candidate-location]').value") == ""
    assert p.evaluate("document.getElementById('candidate-location').getAttribute('aria-expanded')") == "false"


def test_shadow_root_fields_found(page_for):
    p = page_for("shadow_form.html")
    fields = snap(p)
    by = by_label(fields)
    assert by["First name"]["kind"] == "text" and by["First name"]["required"]
    assert by["Email"]["kind"] == "email" and by["Email"]["section"] == "Your details"
    assert by["Years of experience"]["kind"] == "number"          # a shadow root inside a shadow root
    assert by["Willing to relocate?"]["options"] == ["Yes", "No"]
    ids = p.evaluate("""() => {
      const r = document.querySelector('acme-apply-form').shadowRoot;
      return [r.getElementById('fn').dataset.jcId,
              r.querySelector('acme-field-group').shadowRoot.getElementById('years').dataset.jcId]; }""")
    assert ids == [by["First name"]["id"], by["Years of experience"]["id"]]


def test_greenhouse_iframe_fields(page_for, dom_bundle):
    p = page_for("greenhouse_iframe.html", "https://careers.acme.test/jobs/4012345")
    assert snap(p) == []                                  # the host page has no fields of its own
    frame = p.frames[1]
    frame.wait_for_selector("#first_name")
    frame.add_script_tag(path=str(dom_bundle))
    fields = snap(frame, 1)
    by = by_label(fields)
    assert by["First Name"]["id"].startswith("1:") and by["First Name"]["frame"] == 1 and by["First Name"]["required"]
    assert by["Email"]["kind"] == "text" and by["Phone"]["required"] is False
    assert by["Resume/CV"]["kind"] == "file" and by["Resume/CV"]["required"] and by["Resume/CV"]["accept"]
    assert by["LinkedIn Profile"]["kind"] == "text"
    auth = by["Are you legally authorized to work in Canada?"]
    assert auth["kind"] == "select" and auth["options"] == ["Yes", "No"] and auth["required"]
    assert by["Why do you want to work at Acme?"]["kind"] == "textarea"
    assert by["Gender"]["options"] == ["Male", "Female", "Decline To Self Identify"]
    assert by["Gender"]["section"] == "U.S. Equal Employment Opportunity Information"


def test_indeed_apply_fields(page_for):
    fields = snap(page_for("indeed_apply.html", "https://smartapply.indeed.com/beta/indeedapply/form/questions/1"))
    assert [(f["label"], f["kind"]) for f in fields] == [
        ("How many years of Python experience do you have?", "number"),
        ("Will you be able to reliably commute to Toronto, ON for this job?", "radio"),
        ("What is the highest level of education you have completed?", "select"),
        ("Please list 2-3 dates and time ranges that you could do an interview. (optional)", "textarea"),
    ]
    commute = fields[1]
    assert commute["options"] == ["Yes, I can make the commute", "Yes, I am planning to relocate", "No"]
    assert commute["required"] and fields[3]["required"] is False


HIDDEN = """
<section id="t">
  <h2>Visibility cases</h2>
  <label for="a1">Display none</label><input id="a1" style="display:none">
  <div style="display:none"><label>Wrapper hidden <input name="a2"></label></div>
  <label for="a3">Visibility hidden</label><input id="a3" style="visibility:hidden">
  <label for="a4">Zero size</label><input id="a4" style="width:0;height:0;padding:0;border:0">
  <div aria-hidden="true"><label for="a5">Aria hidden</label><input id="a5"></div>
  <label for="a6">Disabled</label><input id="a6" disabled>
  <fieldset disabled><legend>Off</legend><label>Inside a disabled fieldset <input name="a7"></label></fieldset>
  <input type="hidden" name="token" value="x">
  <label for="a8">Password</label><input id="a8" type="password">
  <div style="display:none"><p>Hidden choice</p>
    <label><input type="radio" name="gone" value="1">One</label><label><input type="radio" name="gone" value="2">Two</label></div>
  <div style="display:none"><label for="a9">Hidden upload</label><input type="file" id="a9"></div>

  <label for="k1">Kept text</label><input id="k1">
  <p>Pick a shift</p>
  <div class="pills">
    <input type="radio" name="shift" id="k2" value="am" style="position:absolute;opacity:0;width:0;height:0">
    <label for="k2">Morning</label>
    <input type="radio" name="shift" id="k3" value="pm" style="display:none"><label for="k3">Evening</label>
  </div>
  <label class="switch"><input type="checkbox" name="remote" style="display:none"><span>Open to remote</span></label>
  <div class="upload"><label for="k4">Portfolio file</label><button type="button">Upload</button>
    <input type="file" id="k4" style="display:none"></div>
</section>"""


def test_hidden_and_disabled_skipped(page_for):
    p = page_for("plain_article.html")
    p.evaluate("(html) => document.body.insertAdjacentHTML('beforeend', html)", HIDDEN)
    fields = snap(p)
    assert [(f["label"], f["kind"]) for f in fields] == [
        ("Kept text", "text"), ("Pick a shift", "radio"), ("Open to remote", "checkbox"), ("Portfolio file", "file")]
    assert by_label(fields)["Pick a shift"]["options"] == ["Morning", "Evening"]


def test_ids_stable_across_snapshots(page_for):
    p = page_for("test_form.html")
    first = snap(p)
    ids = [f["id"] for f in first]
    assert len(set(ids)) == len(ids) and all(re.fullmatch(r"0:\d+", i) for i in ids)
    assert [f["id"] for f in snap(p)] == ids
    by = by_label(first)
    assert p.evaluate("document.getElementById('first_name').dataset.jcId") == by["First Name"]["id"]
    # groups without a fieldset: the ID is on the first input, and every member carries data-jc-group
    spons = by["Will you require sponsorship?"]
    assert p.evaluate("document.querySelector('input[name=spons]').dataset.jcId") == spons["id"]
    assert p.evaluate("[...document.querySelectorAll('input[name=spons]')].map(e => e.dataset.jcGroup)") == [
        spons["id"]] * 2
    # a new field gets a fresh ID; a removed field's ID is never handed out again
    p.evaluate("""() => { document.getElementById('first_name').remove();
      document.getElementById('f').insertAdjacentHTML('afterbegin', '<label for=nick>Nickname</label><input id=nick>'); }""")
    again = by_label(snap(p))
    assert again["Nickname"]["id"] not in ids
    assert again["Email"]["id"] == by["Email"]["id"] and again["Languages"]["id"] == by["Languages"]["id"]
    # a copied node (a site cloning a row) does not share its original's ID
    p.evaluate("""() => { const e = document.getElementById('email');
      const c = e.cloneNode(); c.id = 'email2'; e.after(c); }""")
    cloned = snap(p)
    assert len({f["id"] for f in cloned}) == len(cloned)
    assert p.evaluate("document.getElementById('email').dataset.jcId") == by["Email"]["id"]


def test_fieldset_group_id_on_fieldset(page_for):
    p = page_for("linkedin_easy_apply.html", LINKEDIN)
    radio = snap(p)[0]
    assert p.evaluate("document.querySelector('[role=dialog] fieldset').dataset.jcId") == radio["id"]
    assert p.evaluate("[...document.querySelectorAll('[role=dialog] input[type=radio]')].map(e => e.dataset.jcGroup)") \
        == [radio["id"]] * 2


def test_login_page_has_password(page_for):
    p = page_for("login.html")
    assert p.evaluate("__jc.snapshot.hasPassword(document)") is True
    assert [f["label"] for f in snap(p)] == ["Email address", "Keep me signed in"]     # the password is never listed
    assert page_for("lever_apply.html").evaluate("__jc.snapshot.hasPassword(document)") is False
    hidden_pw = page_for("plain_article.html")
    hidden_pw.evaluate("document.body.insertAdjacentHTML('beforeend', '<input type=password style=display:none>')")
    assert hidden_pw.evaluate("__jc.snapshot.hasPassword(document)") is False


# ---- contracts of the fixtures that later tasks (fill, field fix, sessions, upload) rely on

def test_fixture_controlled_input_needs_native_setter(page_for):
    p = page_for("controlled_input.html")
    assert by_label(snap(p))["Full name"]["kind"] == "text"
    # a plain assignment is undone on blur; the native setter plus an input event sticks
    p.evaluate("() => { const e = document.getElementById('full_name'); e.value = 'Plain'; "
               "e.dispatchEvent(new Event('input', {bubbles: true})); e.focus(); e.blur(); }")
    assert p.input_value("#full_name") == ""
    p.evaluate("""() => { const e = document.getElementById('full_name');
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, 'Native');
      e.dispatchEvent(new Event('input', {bubbles: true})); e.focus(); e.blur(); }""")
    assert p.input_value("#full_name") == "Native"


def test_fixture_react_select_accepts_only_an_option_click(page_for):
    p = page_for("react_select.html")
    p.fill("#candidate-location", "Toro")
    assert p.locator("[role=option]").all_inner_texts() == ["Toronto, ON, Canada", "Toronto, OH, United States"]
    p.locator("#first_name").focus()                       # leaving without picking drops the typed text
    assert p.input_value("#candidate-location") == "" and p.locator(".select__single-value").count() == 0
    p.fill("#candidate-location", "Toronto")
    p.locator("[role=option]", has_text="Toronto, ON, Canada").click()
    assert p.inner_text(".select__single-value") == "Toronto, ON, Canada"
    assert p.input_value("input[name=candidate-location]") == "Toronto, ON, Canada"


def test_fixture_contracts_consent_parser_workday_easy_apply(page_for):
    consent = by_label(snap(page_for("consent.html")))["I agree to the privacy policy"]
    assert consent["kind"] == "checkbox" and consent["value"] is False

    p = page_for("resume_parser.html")
    by = by_label(snap(p))
    assert by["Resume/CV"]["kind"] == "file" and by["First Name"]["kind"] == "text"
    p.set_input_files("#resume", files=[{"name": "r.pdf", "mimeType": "application/pdf", "buffer": b"%PDF"}])
    assert p.input_value("#first_name") == "PARSED"

    p = page_for("workday_step.html", WORKDAY)
    p.click("#input-4")
    p.locator("[role=option]", has_text="Canada").click()
    assert p.inner_text("#input-4") == "Canada" and p.locator("[role=listbox]").count() == 0

    p = page_for("linkedin_easy_apply.html", LINKEDIN)
    before = [f["label"] for f in snap(p)]
    p.click("[data-easy-apply-next-button]")
    after = [f["label"] for f in snap(p)]
    assert after != before and "What is your desired salary (CAD)?" in after
