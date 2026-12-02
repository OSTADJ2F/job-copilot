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
