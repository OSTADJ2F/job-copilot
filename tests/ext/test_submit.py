"""Submit capture (content/submit.ts) and the background's record of it (background/record.ts): what the user sent, and
whether the page after it confirms the application."""

SETUP = """async () => {
  window.caps = []; window.subs = [];
  window.addEventListener('submit', (e) => { window.subs.push(e.defaultPrevented); e.preventDefault(); });   // the page's own handler
  __jc.fill.trackUserEdits();
  await __jc.snapshot.snapshotFields(document, 0, {openComboboxes: false});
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
    p.evaluate("""() => { document.body.innerHTML = '<h1>Thank you</h1><p>Your application has been received.</p>'; }""")
    p.wait_for_function("window.got.length > 0")
    assert "Your application has been received." in p.evaluate("window.got[0]")
    p.evaluate("document.body.insertAdjacentHTML('beforeend', '<p>More</p>')")
    p.wait_for_timeout(700)
    assert len(p.evaluate("window.got")) == 1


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


# ---- the background: captures of one submit become one `submitted`; the page after it is confirmed

RECORD = """(cfg) => {
  const log = {asks: [], changed: 0};
  window.__cfg = cfg;
  const deps = {
    ask: async (type, payload) => {
      log.asks.push([type, payload]);
      let r = (window.__cfg.replies || {})[type];
      if (Array.isArray(r)) r = r.shift();
      if (r === undefined) throw Object.assign(new Error('no reply for ' + type), {code: 'internal'});
      if (r.error) throw Object.assign(new Error(r.error), {code: 'internal'});
      return r;
    },
    job: () => window.__cfg.job === undefined ? {job_id: 42, key: 'k'} : window.__cfg.job,
    resume: () => window.__cfg.resume,
    pageText: async () => window.__cfg.text ?? null,
    changed: () => { log.changed++; },
    now: () => window.__cfg.now ?? Date.now(),
  };
  window.__log = log;
  window.__rec = new __jc.bgRecord.Records(deps);
  window.__until = async (cond) => { for (let i = 0; !cond(); i++) { if (i > 400) throw new Error('timed out'); await new Promise((r) => setTimeout(r, 5)); } };
}"""


def cap(frame, values, label="Q", url="https://acme.example.test/apply"):
    return {"kind": "submit", "doc": f"d{frame}", "url": url, "values": values,
            "fields": {k: {"label": label, "kind": "text", "user_edited": True} for k in values}}


def rec(page_for, **cfg):
    p = page_for("plain_article.html")
    p.evaluate(RECORD, cfg)
    return p


def asks(p, type):
    return [a[1] for a in p.evaluate("window.__log.asks") if a[0] == type]


def test_captures_of_one_submit_are_one_submitted_call_with_the_top_frames_url(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 1}], "confirm": [{"confirmed": False}]}, resume="original", text="Hello")
    p.evaluate("""() => {
      window.__rec.onSubmit(7, 2, {kind: 'submit', doc: 'b', url: 'https://frame.test/', values: {'2:1': 'x'}, fields: {'2:1': {label: 'B', kind: 'text', user_edited: true}}});
      window.__rec.onSubmit(7, 0, {kind: 'submit', doc: 'a', url: 'https://top.test/', values: {'0:1': 'y'}, fields: {'0:1': {label: 'A', kind: 'text', user_edited: false}}});
      window.__rec.onCommitted(7, 0); }""")
    p.evaluate("window.__until(() => window.__log.asks.some((a) => a[0] === 'confirm'))")
    sub = asks(p, "submitted")
    assert len(sub) == 1
    assert sub[0]["job_id"] == 42 and sub[0]["url"] == "https://top.test/" and sub[0]["resume"] == "original"
    assert sub[0]["values"] == {"2:1": "x", "0:1": "y"} and set(sub[0]["fields"]) == {"2:1", "0:1"}
    order = [a[0] for a in p.evaluate("window.__log.asks")]
    assert order.index("submitted") < order.index("confirm")           # what was sent is recorded before the check


def test_the_combine_timer_sends_submitted_by_itself(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}]})
    p.evaluate("(m) => window.__rec.onSubmit(7, 0, m)", cap(0, {"0:1": "a"}))
    p.evaluate("window.__until(() => window.__log.asks.length === 1)")
    assert len(asks(p, "submitted")) == 1


def test_navigation_after_a_submit_confirms_and_marks_applied(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}], "confirm": [{"confirmed": True, "status": "applied"}]},
            text="Thank you for applying")
    p.evaluate("window.__rec.onSubmit(7, 0, {kind: 'submit', doc: 'a', url: 'u', values: {}, fields: {}})")
    p.evaluate("window.__rec.onCommitted(7, 0)")
    p.evaluate("window.__until(() => window.__rec.decorate(7, null)?.record?.applied)")
    assert asks(p, "confirm") == [{"job_id": 42, "text": "Thank you for applying"}]
    view = p.evaluate("window.__rec.decorate(7, null)")
    assert view["job"]["job_id"] == 42 and view["record"] == {"applied": True}   # a tab with no form still shows it


def test_a_confirmation_that_is_not_one_changes_nothing_and_the_next_submit_is_watched(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}, {"saved": 0}],
                               "confirm": [{"confirmed": False}, {"confirmed": True, "status": "applied"}]}, text="Fix the errors")
    sub = "{kind: 'submit', doc: 'a', url: 'u', values: {}, fields: {}}"
    p.evaluate(f"window.__rec.onSubmit(7, 0, {sub})")
    p.evaluate("window.__rec.onChanged(7, 'Email is required')")
    p.evaluate("window.__until(() => window.__log.asks.filter((a) => a[0] === 'confirm').length === 1)")
    p.evaluate("window.__until(() => !window.__rec.decorate(7, null).record.checking)")
    assert p.evaluate("window.__rec.decorate(7, null).record") == {"applied": False}
    p.evaluate("window.__cfg.now = Date.now() + 5000")   # the user fixes the form and submits again
    p.evaluate("window.__rec.onSubmit(7, 0, %s)" % sub)
    p.evaluate("window.__rec.onChanged(7, 'Thank you')")
    p.evaluate("window.__until(() => window.__rec.decorate(7, null).record.applied)")
    assert len(asks(p, "confirm")) == 2


def test_nothing_is_confirmed_after_the_watch_window(page_for):
    p = rec(page_for, replies={"submitted": [{"saved": 0}]}, now=0)
    p.evaluate("window.__rec.onSubmit(7, 0, {kind: 'submit', doc: 'a', url: 'u', values: {}, fields: {}})")
    p.evaluate("window.__cfg.now = 31000")
    p.evaluate("window.__rec.onChanged(7, 'Thank you')")
    p.wait_for_timeout(150)
    assert asks(p, "confirm") == []


def test_mark_applied_asks_the_helper_without_a_check(page_for):
    p = rec(page_for, replies={"mark_applied": [{"confirmed": True, "status": "applied"}]})
    p.evaluate("window.__rec.markApplied(7)")
    assert p.evaluate("window.__rec.decorate(7, null).record") == {"applied": True}
    assert [a[0] for a in p.evaluate("window.__log.asks")] == ["mark_applied"]


def test_mark_applied_on_a_closed_job_shows_why(page_for):
    p = rec(page_for, replies={"mark_applied": [{"confirmed": True, "status": "closed", "note": "the job is closed; left as it is"}]})
    p.evaluate("window.__rec.markApplied(7)")
    assert p.evaluate("window.__rec.decorate(7, null).record") == {"applied": False, "note": "the job is closed; left as it is"}


def test_a_tab_without_a_job_records_nothing(page_for):
    p = rec(page_for, job=None)
    p.evaluate("window.__rec.onSubmit(7, 0, {kind: 'submit', doc: 'a', url: 'u', values: {}, fields: {}})")
    p.evaluate("window.__rec.onCommitted(7, 0)")
    assert p.evaluate("window.__rec.decorate(7, null)") is None


def test_the_panel_offers_mark_applied_until_applied(page_for):
    p = page_for("plain_article.html")
    r = p.evaluate("""() => {
      const sent = [];
      const a = __jc.panelRecord.recordSection(undefined, 3, (c) => sent.push(c));
      a.querySelector('button').click();
      const b = __jc.panelRecord.recordSection({applied: true}, 3, () => {});
      return [a.textContent, sent, b.textContent, b.querySelector('button') === null] }""")
    assert r == ["Mark applied", [{"kind": "mark_applied", "tabId": 3}], "Applied ✓", True]
