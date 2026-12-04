"""Submit capture (content/submit.ts) and the background's record of it (background/record.ts): what the user sent, and
whether the page after it confirms the application."""

SETUP = """async () => {
  window.caps = []; window.subs = [];
  window.addEventListener('submit', (e) => { window.subs.push(e.defaultPrevented); e.preventDefault(); });   // the page's own handler
  __jc.fill.trackUserEdits();
  await __jc.snapshot.snapshotFields(document, 0);
  __jc.submit.watchSubmit((m) => window.caps.push(m));
}"""


def started(page_for):
    p = page_for("submit_form.html")
    p.evaluate(SETUP)
    return p


def ids(p):
    return p.evaluate("""() => Object.fromEntries([...document.querySelectorAll('[data-jc-id]')]
        .map((e) => [__jc.snapshot.describedField(e.dataset.jcId).label, e.dataset.jcId]))""")


def test_submit_click_captures_values_without_preventing(page_for):
    p = started(page_for)
    p.fill("#first_name", "Sam")
    p.fill("#why", "Because Acme builds payments.")
    p.select_option("#country", "Canada")
    p.check("input[value=yes]")
    p.check("#privacy")
    p.click("#send")
    caps = p.evaluate("window.caps")
    assert len(caps) == 1                                   # the click and the submit event it causes count once
    assert p.evaluate("window.subs") == [False]             # the form's submit event still fired, not prevented by us
    c, ids_ = caps[0], ids(p)
    assert c["url"] == "https://site.test/" and c["doc"]
    assert c["values"][ids_["First name"]] == "Sam"
    assert c["values"][ids_["Why Acme?"]] == "Because Acme builds payments."
    assert c["values"][ids_["Country"]] == "Canada"
    assert c["values"][ids_["Willing to relocate?"]] == "Yes"
    assert not any("privacy" in f["label"].lower() for f in c["fields"].values())   # consent: never captured
    assert not any("privacy" in k for k in map(str, c["values"]))
    f = c["fields"][ids_["First name"]]
    assert f == {"label": "First name", "kind": "text", "user_edited": True}
    assert c["fields"][ids_["Willing to relocate?"]]["options"] == ["Yes", "No"]
    assert c["fields"][ids_["Years of Python"]]["user_edited"] is False


def test_the_plan_source_is_recorded_and_a_user_edit_is_told_apart(page_for):
    p = started(page_for)
    i = ids(p)
    p.evaluate("""async (i) => await __jc.fill.applyItems([
        {id: i['Years of Python'], action: 'fill', value: '5', source: 'inferred'},
        {id: i['Why Acme?'], action: 'fill', value: 'Drafted text.', source: 'drafted'},
        {id: i['First name'], action: 'fill', value: 'Sam', source: 'profile'}], {doc: __jc.fill.DOC})""", i)
    p.fill("#why", "Edited by me.")
    p.click("#send")
    c = p.evaluate("window.caps")[0]
    years, why, first = (c["fields"][i[k]] for k in ("Years of Python", "Why Acme?", "First name"))
    assert (years["source"], years["user_edited"], c["values"][i["Years of Python"]]) == ("inferred", False, "5")
    assert (why["source"], why["user_edited"], c["values"][i["Why Acme?"]]) == ("drafted", True, "Edited by me.")
    assert (first["source"], first["user_edited"]) == ("profile", False)


def test_edited_fill_is_captured_as_user_edited(page_for):
    # a value the user edited in the panel and the extension then wrote is the user's answer
    p = started(page_for)
    i = ids(p)
    p.evaluate("""async (i) => await __jc.fill.applyItems([
        {id: i['Why Acme?'], action: 'fill', value: 'My own words.', source: 'drafted', edited: true},
        {id: i['First name'], action: 'fill', value: 'Sam', source: 'profile'}], {doc: __jc.fill.DOC})""", i)
    p.click("#send")
    c = p.evaluate("window.caps")[0]
    why, first = (c["fields"][i[k]] for k in ("Why Acme?", "First name"))
    assert (why["source"], why["user_edited"], c["values"][i["Why Acme?"]]) == ("drafted", True, "My own words.")
    assert first["user_edited"] is False


def test_a_file_input_is_captured_by_name_only(page_for):
    p = started(page_for)
    p.set_input_files("#resume", files=[{"name": "cv.pdf", "mimeType": "application/pdf", "buffer": b"%PDF secret"}])
    p.click("#send")
    c, i = p.evaluate("window.caps")[0], ids(p)
    assert c["values"][i["Résumé"]] == "cv.pdf"
    assert "secret" not in str(c)


def test_next_and_ordinary_buttons_are_not_submits(page_for):
    p = started(page_for)
    for sel in ("#next", "#back", "#save", "#other"):
        p.click(sel)
    assert p.evaluate("window.caps") == []


def test_a_button_that_says_submit_counts_even_outside_a_form(page_for):
    p = started(page_for)
    p.click("#fake")
    assert len(p.evaluate("window.caps")) == 1


def test_untrusted_clicks_do_not_count(page_for):
    p = started(page_for)
    p.evaluate("document.querySelector('#fake').click()")
    # the browser fires the form's submit event as trusted even for a script's click: only the user's gesture counts
    p.evaluate("Object.defineProperty(navigator, 'userActivation', {value: {isActive: false}})")
    p.evaluate("document.querySelector('#send').click()")
    assert p.evaluate("window.caps") == []
    assert p.evaluate("window.subs") == [False]


def test_two_submits_a_second_apart_count_twice(page_for):
    p = started(page_for)
    p.click("#fake")
    p.wait_for_timeout(1100)
    p.click("#fake")
    assert len(p.evaluate("window.caps")) == 2


def test_change_watch_reports_a_replaced_page_once(page_for):
    p = page_for("submit_form.html")
    p.evaluate("""() => { window.got = []; __jc.submit.armChange((t) => window.got.push(t)); }""")
    p.evaluate("""() => { document.body.innerHTML = '<h1>Thank you</h1><p>Your application has been received.</p>'
        + '<p>We will review it.</p><p>You can close this page.</p><p>Good luck.</p>'; }""")
    p.wait_for_function("window.got.length > 0")
    assert "Your application has been received." in p.evaluate("window.got[0]")
    p.evaluate("document.body.insertAdjacentHTML('beforeend', '<p>More</p>')")
    p.wait_for_timeout(700)
    assert len(p.evaluate("window.got")) == 1   # a small change after a report is not a new report


def test_change_watch_goes_on_after_a_report(page_for):
    p = page_for("submit_form.html")
    p.evaluate("""() => { window.got = []; __jc.submit.armChange((t) => window.got.push(t)); }""")
    p.evaluate("""() => { document.body.innerHTML = '<h1>Submitting</h1><p>Please wait while we send your application.</p>'; }""")
    p.wait_for_function("window.got.length === 1")
    p.evaluate("""() => { document.body.innerHTML = '<h1>Thank you</h1><p>Your application has been received.</p>'; }""")
    p.wait_for_function("window.got.length === 2")
    assert "has been received" in p.evaluate("window.got[1]")


def test_change_watch_reports_a_dialog(page_for):
    p = page_for("submit_form.html")
    p.evaluate("""() => { window.got = []; __jc.submit.armChange((t) => window.got.push(t)); }""")
    p.evaluate("""() => { document.body.insertAdjacentHTML('beforeend', '<div role="dialog">Application sent</div>'); }""")
    p.wait_for_function("window.got.length > 0")
    assert "Application sent" in p.evaluate("window.got[0]")


def test_change_watch_ignores_small_changes(page_for):
    p = page_for("submit_form.html")
    p.evaluate("""() => { window.got = []; __jc.submit.armChange((t) => window.got.push(t)); }""")
    p.evaluate("document.querySelector('h1').textContent = 'Apply for Backend Developer (2)'")
    p.wait_for_timeout(900)
    assert p.evaluate("window.got") == []


def test_a_submit_button_in_a_form_without_tagged_fields_records_nothing(page_for):
    p = started(page_for)
    p.evaluate("""() => document.body.insertAdjacentHTML('beforeend',
        '<form id="news" onsubmit="return false"><button type="submit" id="subscribe">Subscribe</button></form>')""")
    p.click("#subscribe")
    assert p.evaluate("window.caps") == []


def test_apply_now_on_a_page_with_no_tagged_fields_records_nothing(page_for):
    p = page_for("plain_article.html")
    p.evaluate("""() => { window.caps = []; __jc.submit.watchSubmit((m) => window.caps.push(m));
        document.body.insertAdjacentHTML('beforeend', '<button id="go">Apply now</button>'); }""")
    p.click("#go")
    assert p.evaluate("window.caps") == []


STEPS = """() => { window.steps = [];
  __jc.submit.watchSubmit(() => {}, document, (m) => window.steps.push(m));
  document.getElementById('application').insertAdjacentHTML('beforeend',
    '<button type="button" id="savecont">Save and Continue</button><div role="button" id="review" tabindex="0">Review</div>');
}"""


def test_next_continue_and_review_clicks_send_a_step_capture_never_a_submit(page_for):
    p = started(page_for)
    p.evaluate(STEPS)
    p.fill("#first_name", "Sam")
    for sel in ("#next", "#savecont", "#review"):
        p.click(sel)
    steps, i = p.evaluate("window.steps"), ids(p)
    assert len(steps) == 3 and p.evaluate("window.caps") == []           # not a submit
    assert all(s["values"][i["First name"]] == "Sam" and s["doc"] for s in steps)
    assert steps[0]["fields"][i["First name"]] == {"label": "First name", "kind": "text", "user_edited": True}
    assert not any("privacy" in f["label"].lower() for f in steps[0]["fields"].values())   # consent: never captured
    p.evaluate("document.querySelector('#savecont').click()")             # a script's click: nothing
    p.click("#back")                                                       # nor Back
    assert len(p.evaluate("window.steps")) == 3


def test_a_step_button_where_no_field_was_tagged_sends_nothing(page_for):
    p = page_for("plain_article.html")
    p.evaluate("""() => { window.steps = []; __jc.submit.watchSubmit(() => {}, document, (m) => window.steps.push(m));
        document.body.insertAdjacentHTML('beforeend', '<button id="go">Next</button>'); }""")
    p.click("#go")
    assert p.evaluate("window.steps") == []


def test_a_submit_with_no_fields_left_counts_when_the_document_held_some(page_for):
    # Workday's or Easy Apply's review step: the earlier steps' fields are gone, Submit is on a read-only page
    p = started(page_for)
    p.evaluate("""() => { document.getElementById('application').innerHTML =
        '<p>Review your application</p><button type="button" id="final">Submit application</button>'; }""")
    p.click("#final")
    caps = p.evaluate("window.caps")
    assert len(caps) == 1 and caps[0]["held"] is True and caps[0]["values"] == {} and caps[0]["fields"] == {}
    p.wait_for_timeout(1100)
    p.evaluate("document.body.insertAdjacentHTML('beforeend', '<button type=button id=other2>Show details</button>')")
    p.click("#other2")                                                     # any other button: still nothing
    assert len(p.evaluate("window.caps")) == 1


def test_a_submit_button_in_an_unrelated_form_is_not_a_submit_while_our_fields_show(page_for):
    # a newsletter box's "Submit" on a page still showing the application's fields: none of ours
    p = started(page_for)
    p.evaluate("""() => document.body.insertAdjacentHTML('beforeend',
        '<form id="news" onsubmit="return false"><input name="email"><button type="submit" id="sub">Submit</button></form>')""")
    p.click("#sub")
    assert p.evaluate("window.caps") == []


def test_consent_choices_are_left_out_and_other_terms_are_kept(page_for):
    p = started(page_for)
    p.check("input[value=c]")
    p.fill("#terms_pref", "Permanent")
    p.click("#send")
    c, i = p.evaluate("window.caps")[0], ids(p)
    assert i["Data use"] not in c["values"] and i["Data use"] not in c["fields"]   # a consent choice
    assert c["values"][i["Preferred contract terms"]] == "Permanent"                # the broad word alone is not consent


# ---- the background: captures of one submit become one `submitted`; the page after it is confirmed

RECORD = """(cfg) => {
  const log = {asks: [], texts: [], changed: 0};
  window.__cfg = cfg;
  const deps = {
    ask: async (type, payload) => {
      log.asks.push([type, payload]);
      await (window.__cfg.gates || {})[type];
      let r = (window.__cfg.replies || {})[type];
      if (Array.isArray(r)) r = r.shift();
      if (r === undefined) throw Object.assign(new Error('no reply for ' + type), {code: 'internal'});
      if (r.error) throw Object.assign(new Error(r.error), {code: 'internal'});
      return r;
    },
    job: () => window.__cfg.job === undefined ? {job_id: 42, key: 'k', status: 'applying'} : window.__cfg.job,
    docs: () => window.__cfg.docs || ['a', 'b'],
    resume: () => window.__cfg.resume,
    cover: () => window.__cfg.cover ?? null,
    applied: (job) => { (log.applied = log.applied || []).push(job.key); },
    // a submit with a passive scan: its fields go in, and the application starts (cfg.submitted: the job it starts)
    submitted: async (t, f, m) => { (log.submitted = log.submitted || []).push([f, m.doc, m.scanned.map((x) => x.id)]);
      if (window.__cfg.submitted === undefined) return null;
      (window.__cfg.docs ||= ['a', 'b']).push(m.doc);
      await window.__linkGate; window.__cfg.job = window.__cfg.submitted; return window.__cfg.job; },
    pageText: async (tab, frame) => { log.texts.push(frame); const t = window.__cfg.text; return Array.isArray(t) ? t.shift() : t ?? null; },
    changed: () => { log.changed++; },
    now: () => window.__cfg.now ?? Date.now(),
  };
  window.__log = log;
  window.__rec = new __jc.bgRecord.Records(deps);
  window.__until = async (cond) => { for (let i = 0; !cond(); i++) { if (i > 400) throw new Error('timed out'); await new Promise((r) => setTimeout(r, 5)); } };
}"""
FIELD = {"1:1": {"label": "Q", "kind": "text", "user_edited": True}}


def cap(doc="a", values=None, fields=None, url="https://acme.example.test/apply"):
    values = {"1:1": "x"} if values is None else values
    return {"kind": "submit", "doc": doc, "url": url, "values": values, "fields": FIELD if fields is None else fields}


def rec(page_for, **cfg):
    p = page_for("plain_article.html")
    p.evaluate(RECORD, cfg)
    return p


def submit(p, frame=0, m=None):
    p.evaluate("([f, m]) => window.__rec.onSubmit(7, f, m)", [frame, m or cap()])


def commit(p, frame=0, kind="link", quals=None):
    p.evaluate("([f, k, q]) => window.__rec.onCommitted(7, f, k, q)", [frame, kind, quals or []])


def asks(p, type):
    return [a[1] for a in p.evaluate("window.__log.asks") if a[0] == type]


VIEW = ("{status: 'idle', amber: [], red: [], questions: [], autoFill: true, "
        "job: {job_id: 42, key: 'k', status: 'applying'}}")


def record_of(p):
    return p.evaluate(f"window.__rec.decorate(7, {VIEW})")


def test_captures_of_one_submit_are_one_submitted_call_with_the_top_frames_url(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 1}], "confirm": [{"confirmed": False}]}, resume="original",
            cover="pdf", text="Hello")
    submit(p, 2, cap("b", {"2:1": "x"}, {"2:1": {"label": "B", "kind": "text", "user_edited": True}}, "https://frame.test/"))
    submit(p, 0, cap("a", {"0:1": "y"}, {"0:1": {"label": "A", "kind": "text", "user_edited": False}}, "https://top.test/"))
    commit(p)
    p.evaluate("window.__until(() => window.__log.asks.some((a) => a[0] === 'confirm'))")
    sub = asks(p, "submitted")
    assert len(sub) == 1
    assert sub[0]["job_id"] == 42 and sub[0]["url"] == "https://top.test/" and sub[0]["resume"] == "original"
    assert sub[0]["cover"] == "pdf"
    assert sub[0]["values"] == {"2:1": "x", "0:1": "y"} and set(sub[0]["fields"]) == {"2:1", "0:1"}
    order = [a[0] for a in p.evaluate("window.__log.asks")]
    assert order.index("submitted") < order.index("confirm")           # what was sent is recorded before the check


def test_the_combine_timer_sends_submitted_by_itself(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}]})
    submit(p)
    p.evaluate("window.__until(() => window.__log.asks.length === 1)")
    assert len(asks(p, "submitted")) == 1


def test_a_capture_is_taken_only_from_a_document_of_the_tabs_application_and_its_job(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}] * 4}, docs=["a"])
    submit(p, 0, cap("zzz"))                                           # a document that is not one of the form's
    p.evaluate("window.__cfg.job = null")
    submit(p)                                                          # the tab has no job (the old one is not used)
    p.evaluate("window.__cfg.job = {job_id: 42, key: 'k', status: 'applied'}")
    submit(p)                                                          # the job is applied already
    p.evaluate("window.__cfg.job = {job_id: 42, key: 'k', status: 'applying'}")
    submit(p, 0, cap("a", {}, {}))                                     # nothing captured
    commit(p)
    p.wait_for_timeout(150)
    assert p.evaluate("window.__log.asks") == []


def test_submits_for_a_job_that_was_applied_here_are_ignored(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}] * 2, "confirm": [{"confirmed": True, "status": "applied"}]},
            text="Application received")
    submit(p)
    commit(p)
    p.evaluate("window.__until(() => window.__rec.decorate(7, null)?.record?.applied)")
    n = len(p.evaluate("window.__log.asks"))
    submit(p)                                                          # "Apply now" on the page afterwards, same job
    p.wait_for_timeout(150)
    assert len(p.evaluate("window.__log.asks")) == n


def test_navigation_after_a_submit_confirms_and_marks_applied(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}], "confirm": [{"confirmed": True, "status": "applied"}]},
            text="Thank you for applying")
    submit(p)
    commit(p)
    p.evaluate("window.__until(() => window.__rec.decorate(7, null)?.record?.applied)")
    assert asks(p, "confirm") == [{"job_id": 42, "text": "Thank you for applying"}]
    view = p.evaluate("window.__rec.decorate(7, null)")
    assert view["job"]["job_id"] == 42 and view["job"]["status"] == "applied"   # a tab with no form still shows it
    assert view["record"] == {"applied": True}


def test_typed_and_back_forward_navigations_send_nothing_to_claude(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}]}, text="Some other page")
    submit(p)
    for kind, quals in (("typed", []), ("auto_bookmark", []), ("generated", []), ("link", ["forward_back"])):
        commit(p, 0, kind, quals)
    p.wait_for_timeout(200)
    assert asks(p, "confirm") == [] and p.evaluate("window.__log.texts") == []


def test_a_navigation_long_after_the_submit_is_not_read(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}]}, text="Some page", now=0)
    submit(p)
    p.evaluate("window.__cfg.now = 31000")
    commit(p)
    p.wait_for_timeout(150)
    assert asks(p, "confirm") == []


def test_a_confirmation_inside_the_forms_iframe_is_seen(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}], "confirm": [{"confirmed": True, "status": "applied"}]},
            text="Application received")
    submit(p, 2, cap("b"))
    commit(p, 3)                                                       # a frame that sent nothing: not read
    p.wait_for_timeout(100)
    assert p.evaluate("window.__log.texts") == []
    commit(p, 2)
    p.evaluate("window.__until(() => window.__rec.decorate(7, null)?.record?.applied)")
    assert p.evaluate("window.__log.texts") == [2]


def test_a_confirmation_that_is_not_one_changes_nothing_and_the_next_submit_is_watched(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}, {"saved": 0}],
                               "confirm": [{"confirmed": False}, {"confirmed": True, "status": "applied"}]})
    submit(p)
    p.evaluate("window.__rec.onChanged(7, 'Email is required')")
    p.evaluate("window.__until(() => window.__log.asks.filter((a) => a[0] === 'confirm').length === 1)")
    p.evaluate("window.__until(() => !window.__rec.decorate(7, %s).record.checking)" % VIEW)
    assert record_of(p)["record"] == {"applied": False}
    submit(p)                                                          # the user fixes the form and submits again
    p.evaluate("window.__rec.onChanged(7, 'Thank you')")
    p.evaluate("window.__until(() => window.__rec.decorate(7, null)?.record?.applied)")
    assert len(asks(p, "confirm")) == 2


def test_an_interstitial_judged_false_then_the_real_confirmation_is_confirmed(page_for):
    gate = "window.__cfg.gates = {confirm: new Promise((r) => { window.__open = r; })}"
    p = rec(page_for, replies={"submitted": [{"saved": 0}], "confirm": [{"confirmed": False}, {"confirmed": True, "status": "applied"}]},
            text=["Submitting...", "Application received"])
    p.evaluate(gate)
    submit(p)
    commit(p)                                                          # the interstitial: its check is in flight ...
    p.evaluate("window.__until(() => window.__log.asks.some((a) => a[0] === 'confirm'))")
    p.evaluate("window.__rec.onChanged(7, 'Application received')")   # ... when the real page shows in place: queued
    p.evaluate("window.__open()")
    p.evaluate("window.__until(() => window.__rec.decorate(7, null)?.record?.applied)")
    assert [a["text"] for a in asks(p, "confirm")] == ["Submitting...", "Application received"]


def test_a_redirect_chain_is_followed(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}], "confirm": [{"confirmed": False}, {"confirmed": True, "status": "applied"}]},
            text=["Redirecting...", "Thank you for applying"])
    submit(p)
    commit(p)
    p.evaluate("window.__until(() => window.__log.asks.filter((a) => a[0] === 'confirm').length === 1)")
    p.wait_for_timeout(100)
    commit(p)
    p.evaluate("window.__until(() => window.__rec.decorate(7, null)?.record?.applied)")


def test_nothing_is_confirmed_after_the_watch_window(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}]}, now=0)
    submit(p)
    p.evaluate("window.__cfg.now = 31000")
    p.evaluate("window.__rec.onChanged(7, 'Thank you')")
    p.wait_for_timeout(150)
    assert asks(p, "confirm") == []


def test_mark_applied_acts_on_the_job_asked_for_without_a_check(page_for):
    p = rec(page_for, replies={"mark_applied": [{"confirmed": True, "status": "applied"}]})
    p.evaluate("window.__rec.markApplied(7, 99)")                      # not the tab's job: ignored
    assert p.evaluate("window.__log.asks") == []
    p.evaluate("window.__rec.markApplied(7, 42)")
    assert [a for a in p.evaluate("window.__log.asks")] == [["mark_applied", {"job_id": 42}]]
    assert p.evaluate("window.__rec.decorate(7, null).record") == {"applied": True}


def test_mark_applied_on_a_closed_job_shows_why(page_for):
    p = rec(page_for, replies={"mark_applied": [{"confirmed": True, "status": "closed", "note": "the job is closed; left as it is"}]})
    p.evaluate("window.__rec.markApplied(7, 42)")
    v = record_of(p)
    assert v["record"] == {"applied": False, "note": "the job is closed; left as it is"} and v["job"]["status"] == "closed"


def test_the_record_belongs_to_its_job_and_lasts_ten_minutes_without_a_form(page_for):
    p = rec(page_for, replies={"mark_applied": [{"confirmed": True, "status": "applied"}]}, now=0)
    p.evaluate("window.__rec.markApplied(7, 42)")
    other = "{status: 'idle', amber: [], red: [], questions: [], autoFill: true, job: {job_id: 43, key: 'k2', status: 'applying'}}"
    assert p.evaluate(f"window.__rec.decorate(7, {other})") == p.evaluate(f"({other})")   # another job: untouched
    assert p.evaluate("window.__rec.decorate(7, null)")["record"] == {"applied": True}
    p.evaluate("window.__cfg.now = 11 * 60 * 1000")
    assert p.evaluate("window.__rec.decorate(7, null)") is None                    # no form, and long ago
    assert record_of(p)["record"] == {"applied": True}                             # still told on the job's own form


def test_a_tab_without_a_job_or_a_submit_has_no_record(page_for):
    p = rec(page_for, job=None)
    submit(p)
    commit(p)
    assert p.evaluate("window.__rec.decorate(7, null)") is None


def test_closing_a_tab_sends_what_was_captured(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}]})
    submit(p)
    p.evaluate("window.__rec.remove(7)")
    p.evaluate("window.__until(() => window.__log.asks.length === 1)")
    assert len(asks(p, "submitted")) == 1


def test_the_panel_offers_mark_applied_only_while_saved_or_applying(page_for):
    p = page_for("plain_article.html")
    r = p.evaluate("""() => {
      const sent = [], out = [];
      const show = (status, rec) => __jc.panelRecord.recordSection({job_id: 4, key: 'k', status}, rec, 3, (c) => sent.push(c));
      const a = show('applying', undefined);
      a.querySelector('button').click();
      for (const [status, rec] of [['saved'], ['applying'], ['closed'], ['applied'], ['interview'], ['applying', {applied: true}]]) {
        const s = show(status, rec);
        out.push([status, s.textContent, s.querySelector('button') !== null]);
      }
      return [a.textContent, sent, out] }""")
    assert r == ["Mark applied", [{"kind": "mark_applied", "tabId": 3, "job_id": 4}],
                 [["saved", "Mark applied", True], ["applying", "Mark applied", True], ["closed", "", False],
                  ["applied", "Applied ✓", False], ["interview", "Applied ✓", False], ["applying", "Applied ✓", False]]]


def test_a_form_less_page_that_is_not_a_confirmation_still_shows_the_record_for_the_job(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}], "confirm": [{"confirmed": False}]})
    submit(p)
    assert p.evaluate("window.__rec.decorate(7, null)")["record"] == {"applied": False}      # at once: Mark applied is there
    p.evaluate("window.__rec.onChanged(7, 'Thanks, we will be in touch')")
    p.evaluate("window.__until(() => window.__log.asks.some((a) => a[0] === 'confirm'))")
    p.evaluate("window.__until(() => !window.__rec.decorate(7, null).record.checking)")
    v = p.evaluate("window.__rec.decorate(7, null)")
    assert v["record"] == {"applied": False} and v["job"]["job_id"] == 42 and v["job"]["status"] == "applying"
    p.evaluate("window.__cfg.job = {job_id: 43, key: 'k2', status: 'applying'}")             # the tab moved on to another job
    assert p.evaluate("window.__rec.decorate(7, null)") is None
    p.evaluate("window.__cfg.job = {job_id: 42, key: 'k', status: 'applying'}; window.__cfg.now = Date.now() + 11 * 60 * 1000")
    assert p.evaluate("window.__rec.decorate(7, null)") is None


def step(doc="a", values=None, fields=None, frame=0):
    return {"kind": "step", "doc": doc, "url": "https://acme.example.test/apply", "values": values or {},
            "fields": fields or {}, "frame": frame}


def on_step(p, m):
    p.evaluate("(m) => window.__rec.onStep(7, m.frame, m)", m)


NAME_F = {"label": "First name", "kind": "text", "user_edited": False, "source": "profile"}
CITY_F = {"label": "City", "kind": "text", "user_edited": True}
WHY_F = {"label": "Why Acme?", "kind": "textarea", "user_edited": False, "source": "drafted"}


def test_step_captures_are_merged_into_the_submit_latest_value_winning(page_for):
    # Easy Apply / Workday: each Next sends what the step held; the review page's Submit has no fields left
    p = rec(page_for, replies={"submitted": [{"saved": 3}]}, docs=["a", "b"])
    on_step(p, step("a", {"0:1": "Sam"}, {"0:1": NAME_F}))
    on_step(p, step("a", {"0:1": "Samuel", "0:2": "Toronto"}, {"0:1": NAME_F, "0:2": CITY_F}))   # Back, edit, Next
    on_step(p, step("b", {"0:1": "Drafted."}, {"0:1": WHY_F}))             # a new document: its IDs restart
    assert p.evaluate("window.__log.asks") == [] and p.evaluate("window.__rec.decorate(7, null)") is None   # not a submit
    submit(p, 0, cap("b", {}, {}) | {"held": True})
    p.evaluate("window.__until(() => window.__log.asks.length === 1)")
    sub = asks(p, "submitted")[0]
    assert sub["values"] == {"0:1@a": "Samuel", "0:2": "Toronto", "0:1": "Drafted."}
    assert sub["fields"] == {"0:1@a": NAME_F, "0:2": CITY_F, "0:1": WHY_F}
    assert p.evaluate("window.__rec.decorate(7, null)")["record"] == {"applied": False}   # the watch is on


def test_a_submits_own_values_win_and_later_submits_keep_the_earlier_ones(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}, {"saved": 0}]}, docs=["a"])
    on_step(p, step("a", {"0:1": "Sam", "0:2": "Toronto"}, {"0:1": NAME_F, "0:2": CITY_F}))
    submit(p, 0, cap("a", {"0:2": "Montreal", "0:3": "x"}, {"0:2": CITY_F, "0:3": FIELD["1:1"]}))
    p.evaluate("window.__until(() => window.__log.asks.length === 1)")
    assert asks(p, "submitted")[0]["values"] == {"0:1": "Sam", "0:2": "Montreal", "0:3": "x"}
    p.wait_for_timeout(1100)
    submit(p, 0, cap("a", {"0:3": "y"}, {"0:3": FIELD["1:1"]}))          # the form came back with an error: again
    p.evaluate("window.__until(() => window.__log.asks.length === 2)")
    assert asks(p, "submitted")[1]["values"] == {"0:1": "Sam", "0:2": "Montreal", "0:3": "y"}


def test_step_captures_take_the_submit_gate_and_go_with_the_tabs_job(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}] * 3}, docs=["a"])
    on_step(p, step("zzz", {"0:1": "x"}, {"0:1": NAME_F}))                 # not a document of the tab's form
    on_step(p, step("a", {}, {}))                                          # nothing captured
    p.evaluate("window.__cfg.job = {job_id: 42, key: 'k', status: 'applied'}")
    on_step(p, step("a", {"0:1": "x"}, {"0:1": NAME_F}))                   # the job is applied already
    p.evaluate("window.__cfg.job = {job_id: 43, key: 'k2', status: 'applying'}")
    on_step(p, step("a", {"0:9": "other job"}, {"0:9": CITY_F}))           # another job's step
    p.evaluate("window.__cfg.job = {job_id: 42, key: 'k', status: 'applying'}")
    on_step(p, step("a", {"0:1": "Sam"}, {"0:1": NAME_F}))
    submit(p, 0, cap("a", {}, {}) | {"held": True})
    p.evaluate("window.__until(() => window.__log.asks.length === 1)")
    assert asks(p, "submitted")[0]["values"] == {"0:1": "Sam"}


def test_step_captures_are_dropped_on_relink_and_a_submit_with_nothing_sends_nothing(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}]}, docs=["a"])
    on_step(p, step("a", {"0:1": "Sam"}, {"0:1": NAME_F}))
    p.evaluate("window.__rec.dropSteps(7)")                                # relink, Change, another site
    submit(p, 0, cap("a", {}, {}) | {"held": True})
    p.wait_for_timeout(2300)                                               # past the combine timer
    assert asks(p, "submitted") == []
    assert p.evaluate("window.__rec.decorate(7, null)")["record"] == {"applied": False}   # still watched: Mark applied
    p.evaluate("window.__rec.onChanged(7, 'Application received')")
    p.evaluate("window.__until(() => window.__log.asks.some((a) => a[0] === 'confirm'))")


def test_a_relink_inside_the_combine_window_still_records_the_submit_with_its_steps(page_for):
    # the review page's Submit, then a relink (or another site) before the 2 s combine timer: what was sent is recorded
    p = rec(page_for, replies={"submitted": [{"saved": 1}]}, docs=["a"])
    on_step(p, step("a", {"0:1": "Sam"}, {"0:1": NAME_F}))
    submit(p, 0, cap("a", {}, {}) | {"held": True})
    p.evaluate("window.__rec.dropSteps(7)")
    p.wait_for_timeout(2300)
    assert [s["values"] for s in asks(p, "submitted")] == [{"0:1": "Sam"}]


def test_a_submit_with_no_fields_and_no_held_flag_is_still_ignored(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}]}, docs=["a"])
    on_step(p, step("a", {"0:1": "Sam"}, {"0:1": NAME_F}))
    submit(p, 0, cap("a", {}, {}))
    p.wait_for_timeout(150)
    assert p.evaluate("window.__rec.decorate(7, null)") is None


def test_a_review_step_with_no_fields_through_the_real_background(page_for, dom_bundle):
    # step 1 (Next), then a read-only review page: the view keeps the job and Mark applied, and Submit records step 1
    from tests.ext.test_session import FAKE_BACKGROUND_CHROME, PANEL, SAY, STARTED, fld, form
    url = "https://jobs.example.test/apply"
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, {"ping": {}, "link": {"found": True, "key": "url:1"}, "start_application": STARTED,
                                        "fill_plan": "computed", "submitted": {"saved": 1},
                                        "digest": {"key": "url:1", "cached": True, "found": True, "digest": {"title": "T"}}})
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(PANEL)
    p.evaluate(SAY, [form(0, [fld("0:0", "First name")], doc="dW") | {"url": url}, 0])
    p.wait_for_function("window.__posted.some((m) => m.type === 'fill_plan')")
    p.evaluate(SAY, [step("dW", {"0:0": "Sam"}, {"0:0": NAME_F}) | {"url": url}, 0])
    p.evaluate(SAY, [form(0, [], doc="dW") | {"url": url}, 0])             # the review step: no fields
    p.wait_for_function("window.__pushes.at(-1).app && window.__pushes.at(-1).app.formless")
    assert p.evaluate("window.__pushes.at(-1).app.job.job_id") == 42
    p.evaluate(SAY, [cap("dW", {}, {}, url) | {"held": True}, 0])
    p.wait_for_function("window.__posted.some((m) => m.type === 'submitted')", timeout=5000)
    sub = [m for m in p.evaluate("window.__posted") if m["type"] == "submitted"]
    assert len(sub) == 1 and sub[0]["values"] == {"0:0": "Sam"} and sub[0]["job_id"] == 42
    p.wait_for_function("window.__pushes.at(-1).app.record && window.__pushes.at(-1).app.record.applied === false")
    # the tab reads the posting again (a relink): what the steps held goes, so a later submit records nothing old
    p.evaluate(SAY, [step("dW", {"0:0": "Old"}, {"0:0": NAME_F}) | {"url": url}, 0])
    p.evaluate(SAY, [{"kind": "page", "url": url, "text": "Posting", "jsonld": [], "hint": None}, 0])
    p.wait_for_function("window.__posted.filter((m) => m.type === 'digest').length === 1")
    p.wait_for_timeout(1100)
    p.evaluate(SAY, [cap("dW", {}, {}, url) | {"held": True}, 0])
    p.wait_for_timeout(2300)
    assert len([m for m in p.evaluate("window.__posted") if m["type"] == "submitted"]) == 1


def test_the_record_stays_on_a_page_after_the_submit_that_relinked_the_tab(page_for):
    # Lever's /thanks matches a posting pattern: its digest relinks the tab, which has no job while it links again
    p = rec(page_for, replies={"submitted": [{"saved": 0}]})
    submit(p)
    p.evaluate("window.__cfg.job = null")
    v = p.evaluate("window.__rec.decorate(7, null)")
    assert v is not None and v["job"]["job_id"] == 42 and v["record"] == {"applied": False}   # Mark applied stays
    p.evaluate("window.__cfg.job = {job_id: 43, key: 'k2', status: 'applying'}")             # linked to another job
    assert p.evaluate("window.__rec.decorate(7, null)") is None


def test_an_applied_job_is_forgotten_by_the_start_cache(page_for):
    p = rec(page_for, replies={"mark_applied": [{"confirmed": True, "status": "applied"}]})
    p.evaluate("window.__rec.markApplied(7, 42)")
    assert p.evaluate("window.__log.applied") == ["k"]


# ---- an application filled by hand, never scanned

def test_hand_filled_application_is_recorded(page_for):
    p = page_for("submit_form.html")
    p.evaluate("""() => { window.caps = []; window.addEventListener('submit', (e) => e.preventDefault());
      __jc.fill.trackUserEdits();
      __jc.submit.watchSubmit((m) => window.caps.push(m), document, undefined, () => 4); }""")   # frame 4; no scan ran
    assert p.evaluate("document.querySelectorAll('[data-jc-id]').length") == 0
    p.fill("#first_name", "Sam")
    p.fill("#why", "Because Acme builds payments.")
    p.select_option("#country", "Canada")
    p.click("#send")
    caps = p.evaluate("window.caps")
    assert len(caps) == 1
    c = caps[0]
    count = p.evaluate("__jc.snapshot.freshCount(document).fields")
    assert len(c["scanned"]) == count and all(f["id"].startswith("4:") for f in c["scanned"])   # every field, passively
    by = {f["label"]: f for f in c["scanned"]}
    assert by["First name"]["value"] == "Sam" and by["Country"]["value"] == "Canada"
    assert c["values"][by["First name"]["id"]] == "Sam"
    for label in ("First name", "Why Acme?"):                                  # what the user typed is theirs
        assert c["fields"][by[label]["id"]]["user_edited"] is True
    assert c["fields"][by["Years of Python"]["id"]]["user_edited"] is False
    assert not any("privacy" in f["label"].lower() for f in c["fields"].values())   # consent: still never captured


def test_no_passive_scan_without_the_frame_id_or_on_a_page_that_is_no_application(page_for):
    p = page_for("submit_form.html")
    p.evaluate("""() => { window.caps = []; window.addEventListener('submit', (e) => e.preventDefault());
      __jc.submit.watchSubmit((m) => window.caps.push(m), document, undefined, () => undefined); }""")
    p.click("#send")
    assert p.evaluate("window.caps") == [] and p.evaluate("document.querySelectorAll('[data-jc-id]').length") == 0
    q = page_for("plain_article.html")                                          # a search box's submit is none of ours
    q.evaluate("""() => { window.caps = []; document.body.insertAdjacentHTML('beforeend',
        '<form id=f><input name=q><button id=go>Search</button></form>');
      document.getElementById('f').addEventListener('submit', (e) => e.preventDefault());
      __jc.submit.watchSubmit((m) => window.caps.push(m), document, undefined, () => 0); }""")
    q.click("#go")
    assert q.evaluate("window.caps") == [] and q.evaluate("document.querySelectorAll('[data-jc-id]').length") == 0


SCANNED = [{"id": "0:9", "frame": 0, "kind": "text", "label": "Q", "required": False, "value": "x"}]


def test_a_hand_filled_submit_starts_the_application_and_its_page_after_is_checked(page_for):
    p = rec(page_for, job=None, submitted={"job_id": 42, "key": "k", "status": "applying"},
            replies={"submitted": [{"saved": 1}], "confirm": [{"confirmed": True, "status": "applied"}]}, text="Thanks!")
    p.evaluate("() => { window.__linkGate = new Promise((r) => { window.__openLink = r; }); }")
    submit(p, 0, cap("h", {"0:9": "x"}, {"0:9": {"label": "Q", "kind": "text", "user_edited": True}}) | {"scanned": SCANNED})
    commit(p)                                                    # the page after it, while the application starts
    p.wait_for_timeout(50)
    assert asks(p, "submitted") == [] and asks(p, "confirm") == []
    assert p.evaluate("window.__log.submitted") == [[0, "h", ["0:9"]]]
    p.evaluate("() => window.__openLink()")
    p.evaluate("window.__until(() => window.__log.asks.some((a) => a[0] === 'confirm'))")
    sub = asks(p, "submitted")
    assert len(sub) == 1 and sub[0]["job_id"] == 42 and sub[0]["values"] == {"0:9": "x"}
    p.evaluate("window.__until(() => (window.__log.applied || []).length)")


def test_a_hand_filled_submit_with_no_job_found_records_nothing(page_for):
    p = rec(page_for, job=None, replies={"submitted": [{"saved": 1}]})
    submit(p, 0, cap("h", {"0:9": "x"}, {"0:9": {"label": "Q", "kind": "text", "user_edited": True}}) | {"scanned": SCANNED})
    p.wait_for_timeout(50)
    assert p.evaluate("window.__log.submitted") == [[0, "h", ["0:9"]]] and asks(p, "submitted") == []
