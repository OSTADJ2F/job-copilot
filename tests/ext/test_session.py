"""Application session: form detection, refills that keep the user's edits, new pages of multi-step forms,
Apply clicks on postings, and the background's linking, planning and routing (with a fake helper and frames)."""
import pytest

from tests.ext.conftest import FIX

LINKEDIN ="https://www.linkedin.com/jobs/view/4012345678/"
LINKEDIN_SEARCH = "https://www.linkedin.com/jobs/search/?currentJobId=4012345678"
WORKDAY = "https://acme.wd3.myworkdayjobs.com/en-US/careers/job/apply"
GREEN, AMBER, RED = "rgb(22, 163, 74)", "rgb(245, 158, 11)", "rgb(220, 38, 38)"
FORM = "__jc.detect.isApplicationForm(document, location.href)"


def fields(p):
    return {f["label"]: f for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0)")}


def mark(p, fid):
    """The outline colour of the element marked for this field, or None."""
    return p.evaluate("""(id) => { const e = document.querySelector(`[data-jc-mark="${CSS.escape(id)}"]`);
      return e ? getComputedStyle(e).outlineColor : null; }""", fid)


# ---- detection

def test_application_form_detection(page_for):
    assert page_for("lever_apply.html").evaluate(FORM) is True              # 3+ fields and a file input
    assert page_for("ashby_apply.html").evaluate(FORM) is True
    assert page_for("linkedin_easy_apply.html", LINKEDIN).evaluate(FORM) is True   # the Easy Apply dialog
    assert page_for("linkedin_easy_apply.html").evaluate(FORM) is True      # its 3 fields alone have no file or submit
    assert page_for("login.html").evaluate(FORM) is False
    assert page_for("login.html", "https://jobs.lever.co/acme/1/apply").evaluate(FORM) is False   # a password wins
    assert page_for("plain_article.html").evaluate(FORM) is False
    assert page_for("plain_article.html", "https://jobs.lever.co/acme/1/apply").evaluate(FORM) is True   # apply URL
    assert page_for("plain_article.html", "https://site.test/applying-for-jobs").evaluate(FORM) is False
    # a job board's own pages (search, postings) never count by their fields; only its apply flows do
    assert page_for("lever_apply.html", LINKEDIN_SEARCH).evaluate(FORM) is False
    assert page_for("linkedin_search.html", LINKEDIN_SEARCH).evaluate(FORM) is False


def test_detection_is_synchronous_and_never_opens_a_combobox(page_for):
    p = page_for("workday_step.html")
    signals = p.evaluate("__jc.snapshot.formSignals(document)")
    assert signals["fields"] >= 3 and signals["file"] is False and signals["submit"] is False
    assert p.evaluate(f"[{FORM}, window.__listboxOpens || 0]") == [False, 0]
    p = page_for("workday_step.html", WORKDAY)
    assert p.evaluate(f"(() => {{ const r = {FORM}; return [r === true, window.__listboxOpens || 0]; }})()") == [True, 0]
    # fields in site chrome (a header search box) don't make a page a form
    p = page_for("plain_article.html")
    p.evaluate("""() => document.body.insertAdjacentHTML('afterbegin', '<header><input aria-label=a><input aria-label=b>'
      + '<input aria-label=c><button type=submit>Go</button></header>')""")
    assert p.evaluate("__jc.snapshot.formSignals(document).fields") == 0 and p.evaluate(FORM) is False


# ---- applying a plan in one frame

def test_refill_skips_user_edited_field(page_for):
    p = page_for("lever_apply.html")
    name = fields(p)["Full name"]
    p.evaluate("__jc.fill.trackUserEdits()")
    p.fill("input[name=name]", "My Own")                                    # trusted user edit
    out = p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'Other', source: 'profile'}])", name["id"])
    assert p.input_value("input[name=name]") == "My Own"
    assert out == [{"id": name["id"], "state": "user"}] and mark(p, name["id"]) is None
    # nor asked of the user again
    out = p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'ask_user', question: 'Name?'}])", name["id"])
    assert out == [{"id": name["id"], "state": "user"}] and mark(p, name["id"]) is None


def test_refill_keeps_an_edit_to_a_field_the_page_rendered_again(page_for):
    # going Back a step re-renders the field as a new element (a new ID): the user's edit still stands
    p = page_for("lever_apply.html")
    name = fields(p)["Full name"]
    p.evaluate("__jc.fill.trackUserEdits()")
    p.fill("input[name=name]", "My Own")
    p.evaluate("""() => { const old = document.querySelector('input[name=name]'), copy = old.cloneNode();
      copy.removeAttribute('data-jc-id'); copy.value = 'My Own'; old.replaceWith(copy); }""")
    again = fields(p)["Full name"]
    assert again["id"] != name["id"]
    out = p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'Other', source: 'profile'}])", again["id"])
    assert out == [{"id": again["id"], "state": "user"}] and p.input_value("input[name=name]") == "My Own"
    # another field the user never touched is filled
    email = fields(p)["Email"]
    out = p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'a@b.test', source: 'profile'}])", email["id"])
    assert out == [{"id": email["id"], "state": "filled"}]


def test_an_edit_before_the_first_snapshot_is_kept(page_for):
    p = page_for("workday_step.html", WORKDAY)
    p.evaluate("__jc.fill.trackUserEdits()")                               # at content-script load
    p.fill("#input-5", "My Own")                                           # typed before any snapshot
    p.click("label[for=input-9-yes]")                                      # a radio, through its label
    p.click("#input-4")
    p.locator("[role=option]", has_text="Mexico").click()                  # an option of a custom dropdown
    by = fields(p)
    items = [{"id": by[label]["id"], "action": "fill", "value": value, "source": "profile"} for label, value in
             [("Given Name(s)", "Other"), ("Have you previously been employed by Acme?", "No"), ("Country", "Canada"),
              ("Family Name", "Lovelace")]]
    out = p.evaluate("(items) => __jc.fill.applyItems(items)", items)
    assert [r["state"] for r in out] == ["user", "user", "user", "filled"]
    assert p.input_value("#input-5") == "My Own" and p.is_checked("#input-9-yes") and p.inner_text("#input-4") == "Mexico"
    assert p.evaluate("(id) => __jc.fill.userEdited(id)", by["Given Name(s)"]["id"]) is True


def test_an_edit_before_the_first_snapshot_survives_a_rerender(page_for):
    p = page_for("lever_apply.html")
    p.evaluate("__jc.fill.trackUserEdits()")
    p.fill("input[name=name]", "My Own")
    p.keyboard.press("Tab")                                                # the user moves on, still no snapshot
    first = fields(p)["Full name"]                                         # the snapshot tags the edited element
    p.evaluate("""() => { const old = document.querySelector('input[name=name]'), copy = old.cloneNode();
      copy.removeAttribute('data-jc-id'); copy.value = 'My Own'; old.replaceWith(copy); }""")   # the step renders again
    again = fields(p)["Full name"]
    assert again["id"] != first["id"]
    out = p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'Other', source: 'profile'}])", again["id"])
    assert out == [{"id": again["id"], "state": "user"}] and p.input_value("input[name=name]") == "My Own"


def test_apply_items_made_for_another_document_are_dropped(page_for):
    p = page_for("lever_apply.html")
    name = fields(p)["Full name"]
    items = [{"id": name["id"], "action": "fill", "value": "Sam Rivera", "source": "profile"}]
    assert p.evaluate("(items) => __jc.fill.applyItems(items, {doc: 'another page'})", items) == []
    assert p.input_value("input[name=name]") == ""
    out = p.evaluate("(items) => __jc.fill.applyItems(items, {doc: __jc.fill.DOC})", items)
    assert out == [{"id": name["id"], "state": "filled"}] and p.input_value("input[name=name]") == "Sam Rivera"


def test_refill_leaves_a_field_already_holding_the_value(page_for):
    p = page_for("lever_apply.html")
    email = fields(p)["Email"]
    p.evaluate("window.__inputs = 0; document.querySelector('input[name=email]').addEventListener('input', () => window.__inputs++)")
    items = [{"id": email["id"], "action": "fill", "value": "sam@example.test", "source": "profile"}]
    assert p.evaluate("(items) => __jc.fill.applyItems(items)", items) == [{"id": email["id"], "state": "filled"}]
    assert p.evaluate("(items) => __jc.fill.applyItems(items)", items) == [{"id": email["id"], "state": "same"}]
    assert p.evaluate("window.__inputs") == 1 and mark(p, email["id"]) == GREEN


def test_apply_items_outlines_by_source_and_fixes_what_did_not_stick(page_for):
    p = page_for("lever_apply.html")
    by = fields(p)
    name, email, phone, company = by["Full name"], by["Email"], by["Phone"], by["Current company"]
    heard = by["Please tell us how you heard about this opportunity."]
    items = [{"id": name["id"], "action": "fill", "value": "Sam Rivera", "source": "profile"},
             {"id": email["id"], "action": "fill", "value": "sam@example.test", "source": "inferred", "reason": "r"},
             {"id": phone["id"], "action": "ask_user", "question": "Your phone?"},
             {"id": heard["id"], "action": "fill", "value": "Billboard", "source": "answers"},
             {"id": company["id"], "action": "leave", "reason": "optional"},
             {"id": "0:999", "action": "fill", "value": "x", "source": "profile"}]
    out = p.evaluate("""async (items) => { const asks = [];
      const res = await __jc.fill.applyItems(items, {ask: async (r) => { asks.push(r); return []; }});
      return {res, asks}; }""", items)
    assert out["res"] == [{"id": name["id"], "state": "filled"}, {"id": email["id"], "state": "filled"},
                          {"id": phone["id"], "state": "ask"},
                          {"id": heard["id"], "state": "failed", "error": "value did not stick"},
                          {"id": company["id"], "state": "left"}, {"id": "0:999", "state": "failed", "error": "not found"}]
    # the stubborn select went to field fix once, with what the fill saw
    assert len(out["asks"]) == 1 and out["asks"][0]["target"] == "Billboard"
    assert out["asks"][0]["attempts"][0].startswith("fill: no matching option")
    assert [mark(p, f["id"]) for f in (name, email, phone, heard, company)] == [GREEN, AMBER, RED, RED, None]
    # without an `ask` a failed fill is outlined red at once
    p = page_for("lever_apply.html")
    heard = fields(p)["Please tell us how you heard about this opportunity."]
    out = p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'Billboard', source: 'profile'}])", heard["id"])
    assert out == [{"id": heard["id"], "state": "failed", "error": "no matching option"}] and mark(p, heard["id"]) == RED


# ---- the content session (one frame)

SESSION = """([quiet]) => { window.__sent = [];
  window.__session = new __jc.session.FormSession(document, {frame: async () => 0, send: (m) => window.__sent.push(m)},
    {quietMs: quiet, capMs: 2000});
  window.__session.start(); }"""


def test_new_field_set_triggers_new_form_message(page_for):
    p = page_for("linkedin_easy_apply.html", LINKEDIN)
    p.evaluate(SESSION, [150])
    p.wait_for_function("window.__sent.length === 1")
    first = p.evaluate("window.__sent[0]")
    assert {k: first[k] for k in ("kind", "frame", "url", "has_password")} == {
        "kind": "form", "frame": 0, "url": LINKEDIN, "has_password": False}
    assert len(first["fields"]) == 3 and "Apply to Acme" in first["text"] and first["jsonld"] == []
    p.wait_for_timeout(700)                  # the snapshot's own attribute writes are not changes: no loop
    assert p.evaluate("window.__sent.length") == 1
    p.evaluate("window.__easyApplyNext()")   # the user clicked Next: step 2 replaces step 1 in the dialog
    p.wait_for_function("window.__sent.length === 2")
    second = p.evaluate("window.__sent[1]")
    assert "What is your desired salary (CAD)?" in [f["label"] for f in second["fields"]]
    assert not {f["id"] for f in first["fields"]} & {f["id"] for f in second["fields"]}
    p.wait_for_timeout(700)
    assert p.evaluate("window.__sent.length") == 2
    # the dialog closes: the form is reported gone once, and the board's page behind it is never sent
    p.evaluate("""() => { document.querySelector('[role=dialog]').remove();
      document.querySelector('.application-outlet').removeAttribute('aria-hidden'); }""")
    p.wait_for_function("window.__sent.length === 3")
    assert p.evaluate("window.__sent[2].fields") == []
    p.evaluate("document.body.append(document.createElement('div'))")
    p.wait_for_timeout(700)
    assert p.evaluate("window.__sent.length") == 3


def test_session_stays_quiet_where_there_is_no_form(page_for):
    for name in ("plain_article.html", "login.html"):
        p = page_for(name)
        p.evaluate(SESSION, [100])
        p.evaluate("document.body.append(document.createElement('div'))")
        p.wait_for_timeout(400)
        assert p.evaluate("window.__sent.length") == 0, name


def test_a_form_that_appears_later_is_found(page_for):
    p = page_for("plain_article.html")
    p.evaluate(SESSION, [100])
    p.evaluate("""() => document.body.insertAdjacentHTML('beforeend', '<form><label>First <input name=a></label>'
      + '<label>Last <input name=b></label><label>Email <input name=c type=email></label><button>Send</button></form>')""")
    p.wait_for_function("window.__sent.length === 1")
    assert len(p.evaluate("window.__sent[0].fields")) == 3


def test_session_fill_then_rechecks_for_fields_its_fill_revealed(page_for):
    # Workday: answering "previously employed" reveals a follow-up question, which gets its own form message
    p = page_for("workday_step.html", WORKDAY)
    p.evaluate(SESSION, [100])
    p.wait_for_function("window.__sent.length === 1")
    prev = next(f for f in p.evaluate("window.__sent[0].fields") if f["label"] == "Have you previously been employed by Acme?")
    out = p.evaluate("(id) => window.__session.fill([{id, action: 'fill', value: 'Yes', source: 'profile'}])", prev["id"])
    assert out == [{"id": prev["id"], "state": "filled"}]
    p.wait_for_function("window.__sent.length === 2")
    assert len(p.evaluate("window.__sent[1].fields")) == len(p.evaluate("window.__sent[0].fields")) + 1


def test_a_read_never_overlaps_a_fill(page_for):
    # the first fill's re-check falls while a second fill (field fix waiting on Claude) is still running
    p = page_for("lever_apply.html")
    p.evaluate(SESSION, [50])
    p.wait_for_function("window.__sent.length === 1")
    r = p.evaluate("""async () => {
      const s = window.__session, reads = [], read = s.read.bind(s);
      s.read = async () => { reads.push(s.busy); return read(); };
      const id = (label) => window.__sent[0].fields.find((f) => f.label.startsWith(label)).id;
      await s.fill([{id: id('Full name'), action: 'fill', value: 'A', source: 'profile'}]);
      const slowAsk = async () => { await new Promise((r) => setTimeout(r, 400)); return []; };
      await s.fill([{id: id('Please tell us'), action: 'fill', value: 'Billboard', source: 'profile'}], slowAsk);
      await new Promise((r) => setTimeout(r, 150));
      return reads; }""")
    assert len(r) >= 1 and set(r) == {0}


def test_settle_waits_for_quiet_ignores_attributes_and_busy_and_is_capped(page_for):
    p = page_for("plain_article.html")
    r = p.evaluate("""async () => {
      const calls = []; let busy = false; const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const stop = __jc.session.watchSettle(document, () => calls.push(Date.now()), () => busy, {quietMs: 100, capMs: 400});
      document.body.setAttribute('data-x', '1'); await wait(250);
      const afterAttr = calls.length;
      busy = true; document.body.append(document.createElement('div')); await wait(250); busy = false;
      const afterBusy = calls.length;
      document.body.append(document.createElement('div')); await wait(250);
      const afterChild = calls.length;
      const t0 = Date.now(); const id = setInterval(() => document.body.append(document.createElement('i')), 30);
      await wait(700); clearInterval(id); stop();
      const capped = calls.slice(afterChild).map((t) => t - t0);
      return [afterAttr, afterBusy, afterChild, capped.length >= 1 && capped[0] >= 350 && capped[0] < 600]; }""")
    assert r == [0, 0, 1, True]


def test_apply_click_ignores_filter_toggles_and_search_or_navigation_chrome(page_for):
    # LinkedIn's "Easy Apply" search filter pill on /jobs/search?currentJobId=...: a toggle, not an Apply
    p = page_for("posting_jsonld.html")
    p.evaluate("""() => { window.__n = 0;
      document.body.insertAdjacentHTML('afterbegin', '<header id=site><a id=hdr href="#h">Apply</a></header>'
        + '<nav><a id=nav href="#n">Easy Apply jobs</a></nav>'
        + '<div role=search><button type=button id=insearch>Easy Apply</button></div>'
        + '<div role=toolbar><button type=button id=intool>Easy Apply</button></div>');
      document.querySelector('main').insertAdjacentHTML('beforeend',
        '<button type=button id=pill aria-pressed=false>Easy Apply</button>'
        + '<button type=button id=chk role=checkbox aria-checked=false>Easy Apply</button>'
        + '<div role=tablist><button type=button id=tab role=tab aria-selected=false>Apply</button></div>'
        + '<article><header><h1>Backend Developer</h1><button type=button id=real>Apply for this job</button></header></article>');
      __jc.session.watchApplyClicks(document, () => window.__n++); }""")
    for sel in ("#hdr", "#nav", "#insearch", "#intool", "#pill", "#chk", "#tab"):
        p.click(sel)
    assert p.evaluate("window.__n") == 0
    p.click("#real")                                                       # the posting's own header: an Apply
    assert p.evaluate("window.__n") == 1


def test_apply_click_reported_and_not_blocked(page_for):
    p = page_for("posting_jsonld.html")
    p.context.route("https://site.test/apply/1", lambda r: r.fulfill(status=200, content_type="text/html", body="<p>Form</p>"))
    p.evaluate("""() => { document.querySelector('main').insertAdjacentHTML('beforeend',
        '<button type=button id=save>Save job</button><button type=button id=easy><span>Easy Apply</span></button>'
        + '<a id=apply href="/apply/1">Apply now</a>');
      sessionStorage.setItem('applied', '0');
      __jc.session.watchApplyClicks(document, () => sessionStorage.setItem('applied', String(+sessionStorage.getItem('applied') + 1))); }""")
    p.click("#save")
    assert p.evaluate("sessionStorage.getItem('applied')") == "0"
    p.click("#easy span")                                                   # a click inside the button counts
    assert p.evaluate("sessionStorage.getItem('applied')") == "1"
    with p.expect_navigation():
        p.click("#apply")
    assert p.url == "https://site.test/apply/1"                            # the click still navigates
    assert p.evaluate("sessionStorage.getItem('applied')") == "2"
    # not on a page that isn't a posting
    p = page_for("plain_article.html")
    p.evaluate("""() => { document.body.insertAdjacentHTML('beforeend', '<button type=button id=b>Apply</button>');
      window.__n = 0; __jc.session.watchApplyClicks(document, () => window.__n++); }""")
    p.click("#b")
    assert p.evaluate("window.__n") == 0


# ---- the real content script, with a fake `chrome`

FAKE_CHROME = """() => { window.__msgs = []; window.__listeners = [];
  window.chrome = { runtime: {
    sendMessage: (m) => { window.__msgs.push(m); return Promise.resolve(m.kind === 'frame' ? 3 : m.kind === 'field_fix' ? [] : undefined); },
    onMessage: { addListener: (f) => window.__listeners.push(f) } } }; }"""
COMMAND = "([cmd]) => new Promise((reply) => window.__listeners[0](cmd, {}, reply))"


def test_content_script_wiring(browser, dom_bundle):
    url = "https://jobs.lever.co/acme/1234/apply"
    ctx = browser.new_context()
    try:
        body = (FIX / "forms" / "lever_apply.html").read_text(encoding="utf-8")
        ctx.route(url, lambda r: r.fulfill(status=200, content_type="text/html", body=body))
        p = ctx.new_page()
        p.goto(url)
        p.evaluate("document.body.insertAdjacentHTML('afterbegin', '<h2>Software Engineer</h2>')")
        p.evaluate(FAKE_CHROME)
        p.add_script_tag(path=str(dom_bundle.parent / "content.js"))
        p.wait_for_function("window.__msgs.some((m) => m.kind === 'form')", timeout=6000)
        msgs = p.evaluate("window.__msgs")
        kinds = [m["kind"] for m in msgs]
        assert kinds.index("page") < kinds.index("form") and "frame" in kinds   # the posting goes for its digest first
        sent = next(m for m in msgs if m["kind"] == "form")
        assert sent["url"] == url and sent["frame"] == 3 and all(f["id"].startswith("3:") for f in sent["fields"])
        # for linking: the page title, its headings, and its text without what form controls and labels say
        assert sent["title"] == "Lever apply" and sent["headings"] == ["Software Engineer"]   # h1-h3 only
        assert "Submit your application" in sent["text"] and "Full name" not in sent["text"]
        assert "LinkedIn URL" not in sent["text"] and "BuiltIn" not in sent["text"]
        assert len(sent["doc"]) >= 8
        name = next(f for f in sent["fields"] if f["label"] == "Full name")
        # the background's fill command for this document: applied, results as the reply
        item = {"id": name["id"], "action": "fill", "value": "Sam Rivera", "source": "profile"}
        fill = {"kind": "fill", "doc": sent["doc"], "items": [item]}
        assert p.evaluate(COMMAND, [fill | {"doc": "an earlier page"}]) == []              # a plan for another document
        assert p.input_value("input[name=name]") == ""
        assert p.evaluate(COMMAND, [fill]) == [{"id": name["id"], "state": "filled"}]
        assert p.input_value("input[name=name]") == "Sam Rivera"
        p.fill("input[name=name]", "My Own")                                # edits are tracked from page load
        assert p.evaluate(COMMAND, [fill]) == [{"id": name["id"], "state": "user"}]
        assert p.input_value("input[name=name]") == "My Own"
        assert p.evaluate(COMMAND, [{"kind": "scroll_to", "id": name["id"]}]) is True
        # an Apply click on a posting page is reported
        p.evaluate("""() => document.body.insertAdjacentHTML('afterbegin', '<a id=ap href="#top">Apply for this job</a>')""")
        p.click("#ap")
        assert p.evaluate("window.__msgs.filter((m) => m.kind === 'apply_clicked').map((m) => m.url)") == [url]
        assert p.url == url + "#top"                                        # and the link still did its job
        # a Next click sends what the step holds (read only; never a submit)
        p.evaluate("""() => document.querySelector('[data-jc-id]').closest('form, body')
            .insertAdjacentHTML('beforeend', '<button type=button id=nx>Next</button>')""")
        p.click("#nx")
        steps = p.evaluate("window.__msgs.filter((m) => m.kind === 'step')")
        assert len(steps) == 1 and steps[0]["values"][name["id"]] == "My Own" and steps[0]["doc"] == sent["doc"]
        assert not [m for m in p.evaluate("window.__msgs") if m["kind"] == "submit"]
    finally:
        ctx.close()


def test_a_frame_id_request_that_failed_is_asked_again(browser, dom_bundle):
    # the worker restarted mid-call: the frame must still report its form later, not keep the failure forever
    url = "https://jobs.lever.co/acme/1234/apply"
    ctx = browser.new_context()
    try:
        body = (FIX / "forms" / "lever_apply.html").read_text(encoding="utf-8")
        ctx.route(url, lambda r: r.fulfill(status=200, content_type="text/html", body=body))
        p = ctx.new_page()
        p.goto(url)
        p.evaluate("""() => { window.__msgs = []; window.__listeners = []; let failed = false;
          window.chrome = { runtime: {
            sendMessage: (m) => { window.__msgs.push(m);
              if (m.kind === 'frame' && !failed) { failed = true; return Promise.reject(new Error('worker restarted')); }
              return Promise.resolve(m.kind === 'frame' ? 3 : undefined); },
            onMessage: { addListener: (f) => window.__listeners.push(f) } } }; }""")
        p.add_script_tag(path=str(dom_bundle.parent / "content.js"))
        p.wait_for_function("window.__msgs.some((m) => m.kind === 'frame')", timeout=6000)
        p.wait_for_timeout(200)
        p.evaluate("document.body.append(document.createElement('div'))")   # the page changes: the frame reads again
        p.wait_for_function("window.__msgs.some((m) => m.kind === 'form')", timeout=6000)
        assert p.evaluate("window.__msgs.filter((m) => m.kind === 'frame').length") == 2
        assert p.evaluate("window.__msgs.find((m) => m.kind === 'form').frame") == 3
    finally:
        ctx.close()


FAKE_BACKGROUND_CHROME = """(replies) => {
  const on = (name) => ({ addListener: (f) => { (window.__on[name] ||= []).push(f); } });
  const helperListeners = [];
  window.__helperSays = (m) => helperListeners.forEach((f) => f(m));
  window.__on = {}; window.__posted = []; window.__toFrames = []; window.__pushes = [];
  // a reply by type; {byUrl: {...}} picks one by the request's url; {delay} holds it; {error, code} fails it
  const answer = (m) => { let r = replies[m.type]; if (r && r.byUrl) r = r.byUrl[m.url]; if (r && r.byKey) r = r.byKey[m.key];
    if (m.type === 'site_settings') r = m.get ? (r ?? {settings: {}}) : {host: m.host, auto_digest: m.auto_digest ?? true, auto_fill: m.auto_fill ?? true};
    if (m.type === 'model' && !m.get) r = {model: m.model};
    if (r === undefined) return;
    const result = m.type === 'fill_plan' && r === 'computed' ? {items: m.fields.map((f) => ({id: f.id, action: 'fill', value: 'v', source: 'profile'})), counts: {}} : r;
    const reply = r.error ? {id: m.id, ok: false, error: r.error, code: r.code, reset_at: r.reset_at} : {id: m.id, ok: true, result};
    setTimeout(() => helperListeners.forEach((f) => f(reply)), r.delay || 0); };
  window.chrome = {
    runtime: { onMessage: on('message'), onConnect: on('connect'), lastError: undefined, id: 'jcext',
      getURL: (path) => 'chrome-extension://jcext/' + path,
      connectNative: () => ({ postMessage: (m) => { window.__posted.push(m); answer(m); },
        onMessage: { addListener: (f) => helperListeners.push(f) }, onDisconnect: on('nativeDisconnect') }) },
    sidePanel: { setPanelBehavior: () => Promise.resolve() },
    action: { setBadgeText: () => Promise.resolve() },
    windows: { onFocusChanged: on('focus') },
    webNavigation: { onCommitted: on('committed') },
    // what a restarted worker finds kept (window.__stored), after window.__storageDelay ms
    storage: { session: {
      get: async () => { await new Promise((r) => setTimeout(r, window.__storageDelay || 0)); return { ...(window.__stored || {}) }; },
      set: async (o) => { window.__stored = { ...(window.__stored || {}), ...o }; },
      remove: async (k) => { if (window.__stored) delete window.__stored[k]; } } },
    tabs: { onActivated: on('activated'), onCreated: on('created'), onRemoved: on('removed'), onUpdated: on('updated'),
      query: async () => [{ id: 7, windowId: 1, active: true }],
      get: async (id) => ({ id, openerTabId: (window.__openerOf || {})[id] }),
      sendMessage: async (tabId, cmd, opts) => { window.__toFrames.push([tabId, opts.frameId, cmd]);
        if (cmd.kind === 'read_page') return window.__readPage ?? null;
        return cmd.kind === 'fill' ? cmd.items.map((i) => ({id: i.id, state: 'filled'})) : true; } },
  };
}"""
PANEL = """() => { const port = { name: 'panel', sender: { id: 'jcext', url: 'chrome-extension://jcext/panel.html' },
    postMessage: (m) => window.__pushes.push(m),
    onMessage: { addListener: (f) => { window.__panelSays = f; } }, onDisconnect: { addListener: () => {} } };
  window.__on.connect.forEach((f) => f(port)); window.__panelSays({kind: 'hello', windowId: 1}); }"""
SAY = "([m, frameId, tabId]) => new Promise((reply) => { const r = window.__on.message[0](m, {tab: {id: tabId ?? 7, url: m.url}, frameId}, reply); if (r !== true) setTimeout(() => reply(null), 50); })"


def test_background_wiring(page_for, dom_bundle):
    url = "https://jobs.lever.co/acme/1234/apply"
    replies = {"ping": {"version": "x"}, "start_application": STARTED, "field_fix": {"actions": [{"do": "click", "selector": "#x"}]},
               "digest": {"key": "url:jobs.lever.co/acme/1234", "cached": False, "found": True,
                          "digest": {"title": "Backend Developer", "company": "Acme"}}, "fill_plan": "computed"}
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, replies)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(PANEL)
    page = {"kind": "page", "url": url, "text": "Backend Developer at Acme", "jsonld": [], "hint": None}
    p.evaluate(SAY, [page, 0])
    assert p.evaluate(SAY, [{"kind": "frame"}, 3]) == 3
    p.evaluate(SAY, [form(3, [fld("3:0", "Full name"), fld("3:1", "Email")]) | {"url": url}, 3])
    p.wait_for_function("window.__toFrames.length === 1")
    types = [m["type"] for m in p.evaluate("window.__posted")]
    # linked through the tab's own digest; the job's résumé state is asked for at once (no reply here: it waits)
    assert types == ["ping", "site_settings", "model", "digest", "start_application", "resume_diff", "fill_plan"]
    tab, frame, cmd = p.evaluate("window.__toFrames[0]")
    assert (tab, frame, cmd["kind"], cmd["doc"], [i["id"] for i in cmd["items"]]) == (7, 3, "fill", "d0", ["3:0", "3:1"])
    p.wait_for_function("window.__pushes.at(-1).app && window.__pushes.at(-1).app.status === 'done'")
    push = p.evaluate("window.__pushes.at(-1)")
    assert push["tabId"] == 7 and push["app"]["job"]["title"] == "Backend Developer" and push["app"]["counts"]["filled"] == 2
    # field fix through the helper with the tab's job; the reply goes back to the frame
    req = {"kind": "field_fix", "field": fld("3:0"), "html": "<input>", "target": "v", "attempts": []}
    assert p.evaluate(SAY, [req, 3]) == [{"do": "click", "selector": "#x"}]
    assert p.evaluate("window.__posted.at(-1)")["job_id"] == 42
    # an Apply click on the same posting: already started, no second request
    p.evaluate(SAY, [{"kind": "apply_clicked", "url": url}, 0])
    assert [m["type"] for m in p.evaluate("window.__posted")].count("start_application") == 1
    # the panel's scroll link goes to the field's frame
    p.evaluate("() => window.__panelSays({kind: 'scroll_to', tabId: 7, frame: 3, id: '3:1'})")
    assert p.evaluate("window.__toFrames.at(-1)") == [7, 3, {"kind": "scroll_to", "id": "3:1"}]
    # a new document in the tab: its fields are gone, the job stays, and so does its view (the header and Mark applied)
    p.evaluate("() => window.__on.committed[0]({tabId: 7, frameId: 0})")
    p.wait_for_function("window.__pushes.at(-1).app && window.__pushes.at(-1).app.formless")
    app = p.evaluate("window.__pushes.at(-1).app")
    assert app["job"]["job_id"] == 42 and app["status"] == "idle" and not app.get("counts") and app["questions"] == []
    p.evaluate(SAY, [form(0, [fld("0:0", "Phone")]) | {"url": url}, 0])
    p.wait_for_function("window.__toFrames.at(-1)[1] === 0")
    assert [m["type"] for m in p.evaluate("window.__posted")].count("start_application") == 1
    assert p.evaluate("window.__posted.at(-1)")["job_id"] == 42


def test_the_panels_answer_is_saved_and_filled_through_the_real_background(page_for, dom_bundle):
    url = "https://jobs.lever.co/acme/1234/apply"
    items = [{"id": "3:0", "action": "fill", "value": "Sam", "source": "profile"},
             {"id": "3:1", "action": "ask_user", "question": "Authorized to work?"}]
    replies = {"ping": {}, "start_application": STARTED, "answer": {"ok": True}, "fill_plan": {"items": items, "counts": {}},
               "digest": {"key": "url:jobs.lever.co/acme/1234", "cached": False, "found": True,
                          "digest": {"title": "Backend Developer", "company": "Acme"}}}
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, replies)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(PANEL)
    p.evaluate(SAY, [{"kind": "page", "url": url, "text": "Backend Developer at Acme", "jsonld": [], "hint": None}, 0])
    p.evaluate(SAY, [{"kind": "frame"}, 3])
    p.evaluate(SAY, [form(3, [fld("3:0", "Full name"), fld("3:1", "Authorized to work?", "radio", ["Yes", "No"])], doc="dX")
                     | {"url": url}, 3])
    p.wait_for_function("window.__pushes.at(-1).app && window.__pushes.at(-1).app.status === 'done'")
    assert p.evaluate("window.__pushes.at(-1).app.questions") == [
        {"id": "3:1", "frame": 3, "kind": "radio", "question": "Authorized to work?", "options": ["Yes", "No"]}]
    ans = {"kind": "answer", "tabId": 7, "field_id": "3:1", "field_kind": "radio", "question": "Authorized to work?",
           "answer": "Yes", "options": ["Yes", "No"]}
    p.evaluate("(m) => window.__panelSays(m)", ans)
    p.wait_for_function("window.__toFrames.some(([, , c]) => c.items && c.items[0].id === '3:1')")
    saved = p.evaluate("window.__posted.filter((m) => m.type === 'answer')")
    assert [{k: v for k, v in m.items() if k != "id"} for m in saved] == [
        {"type": "answer", "job_id": 42, "field_id": "3:1", "field_kind": "radio", "question": "Authorized to work?",
         "answer": "Yes", "options": ["Yes", "No"]}]
    tab, frame, cmd = p.evaluate("window.__toFrames.at(-1)")
    assert (tab, frame, cmd) == (7, 3, {"kind": "fill", "doc": "dX", "items": [
        {"id": "3:1", "action": "fill", "value": "Yes", "source": "answers"}]})
    p.wait_for_function("window.__pushes.at(-1).app.questions.length === 0")
    assert p.evaluate("window.__pushes.at(-1).app.counts") == {"filled": 2, "amber": 0, "red": 0}
    # a panel that names no tab answers for the active tab of its window (tab 7)
    p.evaluate("(m) => window.__panelSays(m)", {k: v for k, v in ans.items() if k != "tabId"} | {"answer": "No"})
    p.wait_for_function("window.__posted.filter((m) => m.type === 'answer').length === 2")
    assert p.evaluate("window.__posted.filter((m) => m.type === 'answer')[1].answer") == "No"
    # a document change before the save returns: saved, not filled (the frame shows another document)
    n = p.evaluate("window.__toFrames.length")
    p.evaluate("() => window.__on.committed[0]({tabId: 7, frameId: 3})")
    p.evaluate("(m) => window.__panelSays(m)", ans)
    p.wait_for_function("window.__posted.filter((m) => m.type === 'answer').length === 3")
    p.wait_for_timeout(100)
    assert p.evaluate("window.__toFrames.length") == n


def digest_of(key, delay=0):
    return {"key": key, "cached": False, "found": True, "digest": {"title": key, "company": "Acme"}, "delay": delay}


def test_a_new_tab_links_to_the_posting_its_opener_showed_when_it_opened(page_for, dom_bundle):
    a, b, form_url = "https://acme.test/jobs/a", "https://acme.test/jobs/b", "https://acme.test/apply/x"
    replies = {"ping": {}, "start_application": STARTED, "fill_plan": "computed", "link": {"found": False},
               "digest": {"byUrl": {a: digest_of("url:a", delay=300), b: digest_of("url:b"),
                                    form_url: {"key": "url:x", "cached": False, "found": False, "digest": {}}}}}
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, replies)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    page = {"kind": "page", "text": "Backend Developer at Acme", "jsonld": [], "hint": None}
    p.evaluate(SAY, [page | {"url": a}, 0, 7])                             # posting A, digest still in flight
    p.evaluate("() => { window.__openerOf = {8: 7}; window.__on.created[0]({id: 8, openerTabId: 7}); }")   # Apply opened tab 8
    p.wait_for_function("window.__posted.filter((m) => m.type === 'digest').length === 1")
    p.wait_for_timeout(400)                                                # A's digest is done
    p.evaluate(SAY, [page | {"url": b}, 0, 7])                             # then tab 7 moved on to posting B
    p.wait_for_timeout(100)
    p.evaluate(SAY, [form(0, [fld("0:0")]) | {"url": form_url}, 0, 8])
    p.wait_for_function("window.__posted.some((m) => m.type === 'start_application' || m.type === 'link')")
    p.wait_for_timeout(100)
    assert [m["key"] for m in p.evaluate("window.__posted") if m["type"] == "start_application"] == ["url:a"]


def test_a_tabs_own_posting_wins_over_its_openers(page_for, dom_bundle):
    # a LinkedIn search page with job X selected; the user ctrl-clicks job Y: the new tab reads Y itself
    x, y = "https://www.linkedin.com/jobs/search/?currentJobId=1", "https://www.linkedin.com/jobs/view/2/"
    replies = {"ping": {}, "start_application": STARTED, "fill_plan": "computed",
               "digest": {"byUrl": {x: digest_of("linkedin:1"), y: digest_of("linkedin:2")}}}
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, replies)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    page = {"kind": "page", "text": "Software Engineer at Stripe", "jsonld": [], "hint": None}
    p.evaluate(SAY, [page | {"url": x}, 0, 7])
    p.wait_for_timeout(100)
    p.evaluate("() => { window.__openerOf = {8: 7}; window.__on.created[0]({id: 8, openerTabId: 7}); }")
    p.evaluate(SAY, [page | {"url": y}, 0, 8])                             # tab 8 shows and digests Y
    p.wait_for_timeout(100)
    p.evaluate(SAY, [form(0, [fld("0:0")]) | {"url": y}, 0, 8])            # Easy Apply on Y
    p.wait_for_function("window.__posted.some((m) => m.type === 'start_application')")
    assert [m["key"] for m in p.evaluate("window.__posted") if m["type"] == "start_application"] == ["linkedin:2"]


def test_a_failed_digest_of_another_posting_forgets_the_tabs_old_one(page_for, dom_bundle):
    a, b, form_url = "https://acme.test/jobs/a", "https://acme.test/jobs/b", "https://acme.test/apply/x"
    replies = {"ping": {}, "start_application": STARTED, "fill_plan": "computed", "link": {"found": False},
               "digest": {"byUrl": {a: digest_of("url:a"), b: {"error": "limit", "code": "usage_limit"},
                                    form_url: {"key": "url:x", "cached": False, "found": False, "digest": {}}}}}
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, replies)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    page = {"kind": "page", "text": "Backend Developer at Acme", "jsonld": [], "hint": None}
    p.evaluate(SAY, [page | {"url": a}, 0])
    p.wait_for_timeout(100)
    p.evaluate(SAY, [page | {"url": b}, 0])                                # B's digest fails
    p.wait_for_timeout(100)
    p.evaluate(SAY, [form(0, [fld("0:0")]) | {"url": form_url}, 0])
    p.wait_for_function("window.__posted.filter((m) => m.type === 'digest').length === 3")
    types = [m["type"] for m in p.evaluate("window.__posted")]
    assert "start_application" not in types and "link" in types           # never linked to A


# ---- the background: linking, one plan for every frame, routing, the panel's view (fake helper and frames)

HARNESS = """(cfg) => {
  // cfg (window.__cfg, read live): opener / own postings, helper replies by type (a list: one per call), gates
  // (a promise per request type to wait for), the ids each frame fails to fill, autoFill
  const log = {asks: [], fills: [], sent: [], changed: 0};
  window.__cfg = cfg;
  window.__until = async (cond) => {   // waits for cond(), at most 2 s
    for (let i = 0; !cond(); i++) {
      if (i > 400) throw new Error('timed out');
      await new Promise((r) => setTimeout(r, 5));
    }
  };
  const deps = {
    ask: async (type, payload) => {
      log.asks.push([type, payload]);
      await (window.__cfg.gates || {})[type];
      let r = (window.__cfg.replies || {})[type];
      if (Array.isArray(r)) r = r.shift();
      if (r === undefined) throw Object.assign(new Error('no reply for ' + type), {code: 'internal'});
      if (r.error) throw Object.assign(new Error(r.error), {code: r.code});
      return r;
    },
    fill: async (tab, frame, doc, items) => {
      log.fills.push([tab, frame, items.map((i) => i.id)]);
      log.sent.push({frame, doc, values: items.map((i) => i.value)});
      (log.items = log.items || []).push(items);
      const fail = window.__cfg.fail || [];
      return items.map((i) => i.action !== 'fill' ? {id: i.id, state: i.action === 'ask_user' ? 'ask' : 'left'}
        : fail.includes(i.id) ? {id: i.id, state: 'failed', error: 'value did not stick'} : {id: i.id, state: 'filled'});
    },
    openerPosting: async () => window.__cfg.opener || null,
    ownPosting: async () => {
      const own = window.__cfg.own || null;
      window.__cfg.asked = true;
      await window.__cfg.gate;
      return own;
    },
    changed: () => { log.changed++; },
    autoFill: () => window.__cfg.autoFill !== false,
  };
  window.__log = log;
  window.__apps = new __jc.bg.AppSessions(deps);
}"""
STARTED = {"job_id": 42, "title": "Backend Developer", "company": "Acme"}


def fld(fid, label=None, kind="text", options=None):
    f = {"id": fid, "frame": int(fid.split(":")[0]), "kind": kind, "label": label or f"Question {fid}",
         "required": False, "value": ""}
    if options is not None:
        f["options"] = options
    return f


def form(frame, flds, pw=False, doc="d0"):
    return {"kind": "form", "doc": doc, "frame": frame, "url": "https://acme.example.test/apply", "fields": flds,
            "has_password": pw, "title": "Backend Developer - Acme", "headings": ["Backend Developer"],
            "text": "Backend Developer at Acme", "jsonld": []}


def plan(*items):
    return {"items": list(items), "counts": {}}


def fill_item(fid, source="profile", **extra):
    return {"id": fid, "action": "fill", "value": "v", "source": source, **extra}


def bg(page_for, cfg):
    p = page_for("plain_article.html")
    p.evaluate(HARNESS, cfg)
    return p


def on_form(p, tab, frame, msg):
    p.evaluate("([t, f, m]) => window.__apps.onForm(t, f, m)", [tab, frame, msg])


def asks(p):
    return p.evaluate("window.__log.asks")


@pytest.mark.parametrize("cfg, steps, key", [
    ({"opener": {"key": "linkedin:1"}, "own": {"key": "url:own"}}, [], "url:own"),
    ({"opener": {"key": "linkedin:1"}}, [], "linkedin:1"),
    ({"replies": {"link": {"found": True, "key": "k1", "job_id": 42}}}, ["link"], "k1"),
    ({"replies": {"link": {"found": False}, "digest": {"found": True, "key": "url:page", "digest": {}}}},
     ["link", "digest"], "url:page"),
], ids=["own-digest-wins-over-opener", "opener", "saved-job", "digest-the-page"])
def test_linking_order(page_for, cfg, steps, key):
    cfg.setdefault("replies", {}).update(start_application=STARTED, fill_plan=plan(fill_item("0:0")))
    p = bg(page_for, cfg)
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    got = asks(p)
    assert [a[0] for a in got] == [*steps, "start_application", "fill_plan"]
    assert got[len(steps)][1] == {"key": key}
    if "link" in steps:
        assert got[0][1] == {"url": "https://acme.example.test/apply", "title": "Backend Developer - Acme",
                             "headings": ["Backend Developer"], "text": "Backend Developer at Acme"}
    if "digest" in steps:
        assert got[1][1] == {"url": "https://acme.example.test/apply", "text": "Backend Developer at Acme",
                             "jsonld": [], "selected_hint": None}
    view = p.evaluate("window.__apps.view(7)")
    assert view["job"] == {"job_id": 42, "key": key, "title": "Backend Developer", "company": "Acme"}
    assert view["status"] == "done"


def test_a_form_page_with_no_text_of_its_own_is_not_sent_for_a_digest(page_for):
    # the helper refuses a digest of empty text: the link ends at the helper's link, unlinked
    p = bg(page_for, {"replies": {"link": {"found": False}, "digest": {"found": True, "key": "url:p", "digest": {}}}})
    on_form(p, 7, 0, form(0, [fld("0:0")]) | {"text": "  \n "})
    assert [a[0] for a in asks(p)] == ["link"]
    assert p.evaluate("window.__apps.view(7).status") == "unlinked"


def test_unlinked_form_is_not_filled_and_not_relinked_until_the_page_changes(page_for):
    p = bg(page_for, {"replies": {"link": {"found": False}, "digest": {"found": False, "key": "url:p", "digest": {}}}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    assert [a[0] for a in asks(p)] == ["link", "digest"]
    assert p.evaluate("window.__apps.view(7).status") == "unlinked"
    on_form(p, 7, 0, form(0, [fld("0:1")]))                                # the next step of the same page
    assert len(asks(p)) == 2
    p.evaluate("window.__apps.dropFrames(7)")                              # a new page loaded in the tab
    on_form(p, 7, 0, form(0, [fld("0:2")]))
    assert [a[0] for a in asks(p)] == ["link", "digest", "link", "digest"]


def test_one_plan_for_all_frames_routed_back_per_frame(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {
        "start_application": STARTED,
        "fill_plan": plan(fill_item("0:0"), fill_item("3:0"), {"id": "0:1", "action": "ask_user", "question": "Q?"})}})
    # three frames report at once: one plan with the union of their fields
    p.evaluate("""([a, b, c]) => Promise.all([window.__apps.onForm(7, 0, a), window.__apps.onForm(7, 3, b),
      window.__apps.onForm(7, 5, c)])""", [form(0, [fld("0:0"), fld("0:1")]), form(3, [fld("3:0")]), form(5, [])])
    plans = [a[1] for a in asks(p) if a[0] == "fill_plan"]
    assert len(plans) == 1
    assert plans[0]["job_id"] == 42 and plans[0]["has_password"] is False
    assert [f["id"] for f in plans[0]["fields"]] == ["0:0", "0:1", "3:0"]
    assert sorted(p.evaluate("window.__log.fills")) == [[7, 0, ["0:0", "0:1"]], [7, 3, ["3:0"]]]
    # the next form from one frame plans again with every frame's current fields
    on_form(p, 7, 3, form(3, [fld("3:1")]))
    plans = [a[1] for a in asks(p) if a[0] == "fill_plan"]
    assert [f["id"] for f in plans[-1]["fields"]] == ["0:0", "0:1", "3:1"]
    # a frame that navigated away no longer counts
    p.evaluate("window.__apps.dropFrames(7, 3)")
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    assert [f["id"] for f in [a[1] for a in asks(p) if a[0] == "fill_plan"][-1]["fields"]] == ["0:0"]


def test_a_form_that_went_away_hides_the_view_and_links_nothing(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": plan()}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    assert p.evaluate("window.__apps.view(7).status") == "done"
    on_form(p, 7, 0, form(0, []))                                          # the Easy Apply dialog closed
    p.evaluate("window.__apps.relink(7)")                                  # and the user moved on to another posting
    assert p.evaluate("window.__apps.view(7)") is None
    assert [a[0] for a in asks(p)] == ["start_application", "fill_plan"]  # no link or plan for no form


def test_the_same_questions_rendered_again_are_not_planned_again(page_for):
    # a page that re-renders its fields after a fill (new IDs, same questions) can't loop through Claude
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": plan()}})
    on_form(p, 7, 0, form(0, [fld("0:0", "Name"), fld("0:1", "Email")]))
    on_form(p, 7, 0, form(0, [fld("0:2", "Name"), fld("0:3", "Email")]))
    assert [a[0] for a in asks(p)].count("fill_plan") == 1
    on_form(p, 7, 0, form(0, [fld("0:2", "Name"), fld("0:3", "Email"), fld("0:4", "Phone")]))   # a new question
    assert [a[0] for a in asks(p)].count("fill_plan") == 2
    p.evaluate("window.__apps.dropFrames(7, 0)")                           # a new document starts empty
    on_form(p, 7, 0, form(0, [fld("0:0", "Name"), fld("0:1", "Email"), fld("0:2", "Phone")]))
    assert [a[0] for a in asks(p)].count("fill_plan") == 3
    # the same questions for another posting (Easy Apply on the next job of a search page)
    p.evaluate("window.__cfg.own = {key: 'url:other'}; window.__apps.relink(7)")
    on_form(p, 7, 0, form(0, [fld("0:5", "Name"), fld("0:6", "Email"), fld("0:7", "Phone")]))
    assert [a[0] for a in asks(p)].count("fill_plan") == 4


def test_password_in_any_frame_stops_auto_fill_silently(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {
        "start_application": STARTED,
        "fill_plan": [plan(fill_item("0:0")), {"error": "this page has a password field", "code": "not_application_form"},
                      plan()]}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    on_form(p, 7, 4, form(4, [fld("4:0")], pw=True))
    plans = [a[1] for a in asks(p) if a[0] == "fill_plan"]
    assert [pl["has_password"] for pl in plans] == [False, True]
    view = p.evaluate("window.__apps.view(7)")
    assert view["status"] == "idle" and not view.get("error") and not view.get("counts")   # silent: status cleared
    assert view["job"]["job_id"] == 42
    assert p.evaluate("window.__log.fills") == [[7, 0, ["0:0"]]]
    on_form(p, 7, 0, form(0, [fld("0:1")]))                                # the sign-in frame still shows its password
    assert len([a for a in asks(p) if a[0] == "fill_plan"]) == 2
    on_form(p, 7, 4, form(4, [fld("4:1")]))                                # signed in: the frame shows a form now
    plans = [a[1] for a in asks(p) if a[0] == "fill_plan"]
    assert len(plans) == 3 and plans[-1]["has_password"] is False


def test_view_counts_lists_and_questions(page_for):
    flds = [fld("0:0", "Name"), fld("0:1", "Years of Python"), fld("0:2", "Why us?", "textarea"),
            fld("0:3", "Authorized to work?", "radio", ["Yes", "No"]), fld("0:4", "Country", "combobox"),
            fld("0:5", "Middle name")]
    p = bg(page_for, {"own": {"key": "url:own"}, "fail": ["0:4"], "replies": {
        "start_application": STARTED,
        "fill_plan": plan(fill_item("0:0"), fill_item("0:1", "inferred", reason="from job dates"),
                          fill_item("0:2", "drafted"), {"id": "0:3", "action": "ask_user", "question": "Authorized?"},
                          fill_item("0:4"), {"id": "0:5", "action": "leave", "reason": "optional"})}})
    on_form(p, 7, 0, form(0, flds))
    view = p.evaluate("window.__apps.view(7)")
    assert view["status"] == "done" and view["total"] == 4
    assert view["counts"] == {"filled": 1, "amber": 2, "red": 2}
    assert view["amber"] == [{"id": "0:1", "frame": 0, "label": "Years of Python", "reason": "from job dates"},
                             {"id": "0:2", "frame": 0, "label": "Why us?", "reason": "drafted for this job"}]
    assert view["red"] == [{"id": "0:4", "frame": 0, "label": "Country", "why": "value did not stick"}]
    assert view["questions"] == [{"id": "0:3", "frame": 0, "kind": "radio", "question": "Authorized?",
                                  "options": ["Yes", "No"]}]


def test_field_fix_goes_to_the_helper_with_the_sessions_job(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {
        "start_application": STARTED, "fill_plan": plan(), "field_fix": {"actions": [{"do": "click", "selector": "#x"}]}}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    req = {"field": fld("0:0"), "html": "<input>", "target": "v", "attempts": ["fill: no matching option"]}
    assert p.evaluate("(r) => window.__apps.fieldFix(7, r)", req) == [{"do": "click", "selector": "#x"}]
    assert asks(p)[-1] == ["field_fix", {"job_id": 42, **req}]
    assert p.evaluate("(r) => window.__apps.fieldFix(9, r)", req) == []      # a tab with no application
    assert asks(p)[-1][0] == "field_fix" and len(asks(p)) == 3


def test_auto_fill_off_waits_for_the_fill_button(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "autoFill": False, "replies": {
        "start_application": STARTED, "fill_plan": plan(fill_item("0:0"))}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    assert [a[0] for a in asks(p)] == ["start_application"]
    assert p.evaluate("window.__apps.view(7)")["status"] == "ready"
    p.evaluate("window.__apps.fillNow(7)")
    assert [a[0] for a in asks(p)] == ["start_application", "fill_plan"]
    assert p.evaluate("window.__apps.view(7).status") == "done"


def test_a_new_posting_in_the_tab_relinks_and_starts_are_shared(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": plan()}})
    p.evaluate("window.__apps.start('url:own')")                           # the Apply click on the posting
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    assert [a[0] for a in asks(p)] == ["start_application", "fill_plan"]  # one start for the click and the link
    p.evaluate("window.__apps.relink(7)")                                  # the tab read the same posting again
    on_form(p, 7, 0, form(0, [fld("0:1")]))
    assert [a[1] for a in asks(p) if a[0] == "start_application"] == [{"key": "url:own"}]   # linked again, cached
    p.evaluate("window.__cfg.own = {key: 'url:other'}; window.__apps.relink(7)")
    on_form(p, 7, 0, form(0, [fld("0:2")]))                                # another posting in the tab
    assert [a[1] for a in asks(p) if a[0] == "start_application"] == [{"key": "url:own"}, {"key": "url:other"}]
    assert p.evaluate("window.__apps.view(7).job.key") == "url:other"


def test_a_posting_read_while_linking_replaces_that_link(page_for):
    p = bg(page_for, {"own": {"key": "url:old"}, "replies": {"start_application": STARTED, "fill_plan": plan()}})
    p.evaluate("""async (m) => { let open; window.__cfg.gate = new Promise((r) => { open = r; });
      const done = window.__apps.onForm(7, 0, m);             // links to url:old, held at the gate
      await window.__until(() => window.__cfg.asked);
      window.__cfg.own = {key: 'url:new'}; window.__cfg.gate = null;
      window.__apps.relink(7);                                // the tab started digesting another posting
      open(); return done; }""", form(0, [fld("0:0")]))
    assert sorted(a[1]["key"] for a in asks(p) if a[0] == "start_application") == ["url:new", "url:old"]
    assert [a[0] for a in asks(p)].count("fill_plan") == 1
    assert p.evaluate("window.__apps.view(7).job.key") == "url:new"


def test_a_tabs_posting_memory(page_for):
    p = page_for("plain_article.html")
    r = p.evaluate("""async () => { const t = __jc.tabs, now = Date.now;
      t.rememberPosting(1, 'https://a', {key: 'k:a'});
      t.postingStarted(1, 'https://a');                           // the same page read again: kept
      const same = t.postingOf(1).key;
      t.postingStarted(1, 'https://b');                           // another page: forgotten until its digest succeeds
      const other = t.postingOf(1);
      t.rememberPosting(1, 'https://b', {key: 'k:b'});
      let digested; t.noteOpener(2, new Promise((r) => { digested = r; }));   // tab 2 opened from tab 1 mid-digest
      t.rememberPosting(1, 'https://c', {key: 'k:c'});             // tab 1 moved on before that digest ended
      digested({key: 'k:b2'});
      const opener = (await t.openerPostingOf(2)).key, none = await t.openerPostingOf(3);
      Date.now = () => now() + 61 * 60 * 1000;                    // an hour later nothing links
      const later = [t.postingOf(1), await t.openerPostingOf(2)];
      Date.now = now; t.forgetTab(1); t.forgetTab(2);
      return [same, other, opener, none, later, t.postingOf(1)]; }""")
    assert r == ["k:a", None, "k:b2", None, [None, None], None]


def test_a_plan_in_flight_never_reaches_the_next_document(page_for):
    # the user clicks Next while page 1's plan is still with Claude; page 2's new document reuses the ID 0:0
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": [
        plan(fill_item("0:0") | {"value": "Sam Rivera"}), plan(fill_item("0:0") | {"value": "90000"})]}})
    p.evaluate("""async ([a, b]) => { let open; window.__cfg.gates = {fill_plan: new Promise((r) => { open = r; })};
      const done = window.__apps.onForm(7, 0, a);
      await window.__until(() => window.__log.asks.some(([t]) => t === 'fill_plan'));
      window.__apps.dropFrames(7, 0);
      window.__apps.onForm(7, 0, b);
      window.__cfg.gates = {}; open(); await done; }""",
               [form(0, [fld("0:0", "Full name")], doc="page1"), form(0, [fld("0:0", "Desired salary")], doc="page2")])
    assert p.evaluate("window.__log.sent") == [{"frame": 0, "doc": "page2", "values": ["90000"]}]
    # a frame's new document (same frame ID, new doc) also never gets the old one's plan
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": [
        plan(fill_item("3:0") | {"value": "Sam Rivera"}), plan(fill_item("3:0") | {"value": "90000"})]}})
    p.evaluate("""async ([a, b]) => { let open; window.__cfg.gates = {fill_plan: new Promise((r) => { open = r; })};
      const done = window.__apps.onForm(7, 3, a);
      await window.__until(() => window.__log.asks.some(([t]) => t === 'fill_plan'));
      window.__apps.onForm(7, 3, b);                          // no onCommitted seen: only the doc tells them apart
      window.__cfg.gates = {}; open(); await done; }""",
               [form(3, [fld("3:0", "Full name")], doc="iframe1"), form(3, [fld("3:0", "Desired salary")], doc="iframe2")])
    assert p.evaluate("window.__log.sent") == [{"frame": 3, "doc": "iframe2", "values": ["90000"]}]


def test_a_plan_for_the_job_the_tab_had_before_change_is_never_filled(page_for):
    # the user presses Change while "Reading form…": job A's drafted text must not go into the form
    other = {"job_id": 77, "title": "Platform Engineer", "company": "Beta", "status": "applying"}
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": [STARTED, other], "fill_plan": [
        plan(fill_item("0:0", "drafted") | {"value": "A's draft"}), plan(fill_item("0:0") | {"value": "B"})]}})
    sent = p.evaluate("""async (m) => { let open; window.__cfg.gates = {fill_plan: new Promise((r) => { open = r; })};
      const done = window.__apps.onForm(7, 0, m);
      await window.__until(() => window.__log.asks.some(([t]) => t === 'fill_plan'));
      const changed = window.__apps.change(7, 'url:other');
      await window.__until(() => window.__log.asks.filter(([t]) => t === 'start_application').length === 2);
      window.__cfg.gates = {}; open(); await changed; await done;
      await window.__until(() => window.__apps.view(7).status === 'done');
      return window.__log.sent; }""", form(0, [fld("0:0")]))
    assert sent == [{"frame": 0, "doc": "d0", "values": ["B"]}]
    assert [a[1]["job_id"] for a in asks(p) if a[0] == "fill_plan"] == [42, 77]


def test_a_plan_that_comes_back_after_the_top_frame_navigated_sets_nothing(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": [
        plan({"id": "0:0", "action": "ask_user", "question": "Old question?"}), plan()]}})
    r = p.evaluate("""async ([a, b]) => { let open1, open2;
      window.__cfg.gates = {fill_plan: new Promise((r) => { open1 = r; })};
      const done = window.__apps.onForm(7, 0, a);
      await window.__until(() => window.__log.asks.some(([t]) => t === 'fill_plan'));
      window.__apps.dropFrames(7, 0);                         // the top frame navigated ...
      window.__apps.onForm(7, 0, b);                          // ... to the next page's form
      window.__cfg.gates = {fill_plan: new Promise((r) => { open2 = r; })};
      open1();
      await window.__until(() => window.__log.asks.filter(([t]) => t === 'fill_plan').length === 2);
      const during = window.__apps.view(7);                   // the next page's plan is in flight
      open2(); await done;
      return {during, fills: window.__log.fills}; }""", [form(0, [fld("0:0", "Old")], doc="p1"), form(0, [fld("0:0", "New")], doc="p2")])
    assert r["during"]["status"] == "reading" and r["during"]["questions"] == [] and not r["during"].get("counts")


def test_a_job_already_applied_is_not_planned(page_for):
    # Workday's Candidate Home after the submit shows a search box: nothing to plan for an applied job
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED | {"status": "applied"},
                                                              "fill_plan": plan(fill_item("0:0"))}})
    on_form(p, 7, 0, form(0, [fld("0:0", "Search jobs")]))
    assert [a[0] for a in asks(p)] == ["start_application"]
    view = p.evaluate("window.__apps.view(7)")
    assert view["status"] == "idle" and view["job"]["status"] == "applied"
    # a job that becomes applied while the tab shows it (a confirmation): its next form is not planned either
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": plan(fill_item("0:0"))}})
    on_form(p, 7, 0, form(0, [fld("0:0", "Name")]))
    p.evaluate("window.__apps.jobStatus(42, 'applied')")
    on_form(p, 7, 0, form(0, [fld("0:1", "Search jobs")]))
    assert [a[0] for a in asks(p)].count("fill_plan") == 1


@pytest.mark.parametrize("navigated", [True, False], ids=["with-onCommitted", "doc-only"])
def test_a_form_reloaded_while_its_plan_is_in_flight_is_still_filled(page_for, navigated):
    # the same questions in a new document (a reload, a full-load Back): its plan is not the old one's
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": [
        plan(fill_item("0:0") | {"value": "Sam Rivera"}), plan(fill_item("0:0") | {"value": "Sam Rivera"})]}})
    r = p.evaluate("""async ([a, b, navigated]) => { let open; window.__cfg.gates = {fill_plan: new Promise((r) => { open = r; })};
      const done = window.__apps.onForm(7, 0, a);
      await window.__until(() => window.__log.asks.some(([t]) => t === 'fill_plan'));
      if (navigated) window.__apps.dropFrames(7, 0);
      window.__apps.onForm(7, 0, b);
      window.__cfg.gates = {}; open(); await done;
      return {sent: window.__log.sent, plans: window.__log.asks.filter(([t]) => t === 'fill_plan').length,
              view: window.__apps.view(7)}; }""",
                   [form(0, [fld("0:0", "Full name")], doc="d1"), form(0, [fld("0:0", "Full name")], doc="d2"), navigated])
    assert r["sent"] == [{"frame": 0, "doc": "d2", "values": ["Sam Rivera"]}] and r["plans"] == 2
    assert r["view"]["status"] == "done" and r["view"]["counts"]["filled"] == 1
    # the same document re-rendering the same questions (new IDs) is still not planned again
    on_form(p, 7, 0, form(0, [fld("0:1", "Full name")], doc="d2"))
    assert len([a for a in asks(p) if a[0] == "fill_plan"]) == 2


def test_relink_links_again_at_once_and_field_fix_waits_for_the_job(page_for):
    p = bg(page_for, {"own": {"key": "url:old"}, "replies": {
        "start_application": [STARTED, {"job_id": 43, "title": "Platform Engineer", "company": "Globex"}],
        "fill_plan": plan(), "field_fix": {"actions": [{"do": "click", "selector": "#x"}]}}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    req = {"field": fld("0:0"), "html": "<input>", "target": "v", "attempts": []}
    got = p.evaluate("""async (req) => { let open; window.__cfg.gate = new Promise((r) => { open = r; });
      window.__cfg.own = {key: 'url:new'}; window.__cfg.asked = false;
      const relinked = window.__apps.relink(7);               // links at once (held at the gate)
      await window.__until(() => window.__cfg.asked);
      const fix = window.__apps.fieldFix(7, req);             // a frame asks meanwhile: it waits for the job
      window.__cfg.gate = null; open(); await relinked; return fix; }""", req)
    assert got == [{"do": "click", "selector": "#x"}]
    assert [a[1]["job_id"] for a in asks(p) if a[0] == "field_fix"] == [43]
    assert [a[1] for a in asks(p) if a[0] == "start_application"] == [{"key": "url:old"}, {"key": "url:new"}]
    assert p.evaluate("window.__apps.view(7).job.job_id") == 43


def test_helper_error_while_linking_shows_and_retries(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": {"error": "limit", "code": "usage_limit"}}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    view = p.evaluate("window.__apps.view(7)")
    assert view["status"] == "error" and view["error"]["code"] == "usage_limit"
    on_form(p, 7, 0, form(0, [fld("0:1")]))
    assert [a[0] for a in asks(p)] == ["start_application", "start_application"]


# ---- answering a question

ANSWER = {"field_id": "0:1", "field_kind": "radio", "question": "Authorized?", "answer": "Yes", "options": ["Yes", "No"]}
SAVED_NOT_FILLED = "Saved — the form changed, so it wasn't filled"


def answering(page_for, **cfg):
    replies = {"start_application": STARTED, "answer": {"ok": True},
               "fill_plan": plan(fill_item("0:0"), {"id": "0:1", "action": "ask_user", "question": "Authorized?"},
                                 {"id": "3:0", "action": "ask_user", "question": "Notice period?"})}
    p = bg(page_for, {"own": {"key": "url:own"}, **cfg, "replies": replies | cfg.get("replies", {})})
    p.evaluate("([a, b]) => Promise.all([window.__apps.onForm(7, 0, a), window.__apps.onForm(7, 3, b)])",
               [form(0, [fld("0:0", "Name"), fld("0:1", "Authorized?", "radio", ["Yes", "No"])], doc="d0"),
                form(3, [fld("3:0", "Notice period?")], doc="f3")])
    return p


def answer(p, a=ANSWER):
    return p.evaluate("(a) => window.__apps.answer(7, a)", a)


def test_answer_saves_then_fills_the_field_in_its_frame_with_its_current_doc(page_for):
    p = answering(page_for)
    before = p.evaluate("window.__apps.view(7)")
    assert [q["id"] for q in before["questions"]] == ["0:1", "3:0"] and before["counts"] == {"filled": 1, "amber": 0, "red": 2}
    sent = len(p.evaluate("window.__log.sent"))
    assert answer(p) == {"saved": True, "filled": True}
    assert asks(p)[-1] == ["answer", {"job_id": 42, **ANSWER}]
    assert p.evaluate("window.__log.sent")[sent:] == [{"frame": 0, "doc": "d0", "values": ["Yes"]}]   # that frame only
    assert p.evaluate("window.__log.items")[-1] == [{"id": "0:1", "action": "fill", "value": "Yes", "source": "answers"}]
    view = p.evaluate("window.__apps.view(7)")
    assert [q["id"] for q in view["questions"]] == ["3:0"]                   # answered: gone from the list
    assert view["counts"] == {"filled": 2, "amber": 0, "red": 1} and not view.get("notice")


def test_answer_for_a_frame_that_changed_is_saved_but_not_filled(page_for):
    # the user navigated while the answer was being saved: the frame's IDs mean other fields now
    for change in ["window.__apps.dropFrames(7, 0)",                          # frame gone
                   "window.__apps.onForm(7, 0, f)"]:                          # same frame, new document
        p = answering(page_for)
        sent = len(p.evaluate("window.__log.sent"))
        got = p.evaluate(f"""async ([a, f]) => {{ let open; window.__cfg.gates = {{answer: new Promise((r) => {{ open = r; }})}};
          const done = window.__apps.answer(7, a);
          await window.__until(() => window.__log.asks.some(([t]) => t === 'answer'));
          {change};
          window.__cfg.gates = {{}}; open(); return done; }}""",
                         [ANSWER, form(0, [fld("0:1", "Authorized?", "radio", ["Yes", "No"])], doc="d9")])
        assert got == {"saved": True, "filled": False}
        assert [a[0] for a in asks(p)].count("answer") == 1                    # saved all the same
        # the answer went to no frame (the new document's own plan may fill it, but never with the old IDs' answer)
        assert not any("Yes" in s["values"] for s in p.evaluate("window.__log.sent")[sent:])
    assert p.evaluate("window.__apps.view(7).notice") == SAVED_NOT_FILLED


def test_answer_for_an_unknown_field_is_saved_but_not_filled(page_for):
    p = answering(page_for)
    sent = len(p.evaluate("window.__log.sent"))
    assert answer(p, ANSWER | {"field_id": "0:9"}) == {"saved": True, "filled": False}
    assert len(p.evaluate("window.__log.sent")) == sent
    assert p.evaluate("window.__apps.view(7).notice") == SAVED_NOT_FILLED


def test_answer_the_helper_refuses_stays_a_question(page_for):
    p = answering(page_for, replies={"answer": {"error": "answer is empty", "code": "bad_request"}})
    sent = len(p.evaluate("window.__log.sent"))
    assert answer(p) == {"saved": False, "filled": False, "error": "answer is empty"}
    view = p.evaluate("window.__apps.view(7)")
    assert [q["id"] for q in view["questions"]] == ["0:1", "3:0"] and view["notice"] == "Couldn't save: answer is empty"
    assert len(p.evaluate("window.__log.sent")) == sent


SECRET_REFUSAL = ("this question asks for a password, a government ID number, or bank or card details; "
                  "those are never saved")   # the helper's answer refusal (jobflow/helper/tasks/answers.py)


def test_a_secret_question_is_refused_plainly_and_left_for_the_user(page_for):
    # the real tracker's message carries the code: "bad_request: ..."; the panel says the helper's words, nothing else
    p = answering(page_for, replies={"answer": {"error": f"bad_request: {SECRET_REFUSAL}", "code": "bad_request"}})
    sent = len(p.evaluate("window.__log.sent"))
    assert answer(p) == {"saved": False, "filled": False, "error": SECRET_REFUSAL}
    view = p.evaluate("window.__apps.view(7)")
    assert view["notice"] == SECRET_REFUSAL[0].upper() + SECRET_REFUSAL[1:]
    assert [q["id"] for q in view["questions"]] == ["3:0"]                 # no longer asked in the panel ...
    assert view["red"] == [{"id": "0:1", "frame": 0, "label": "Authorized?", "why": "fill it in yourself; it is never saved"}]
    assert view["counts"] == {"filled": 1, "amber": 0, "red": 2}           # ... still the user's to fill
    assert len(p.evaluate("window.__log.sent")) == sent


def test_the_helpers_secret_refusal_is_the_one_the_panel_knows():
    from jobflow.helper.app import HelperError
    from jobflow.helper.tasks.answers import put_answer
    with pytest.raises(HelperError) as e:
        put_answer([], "Social insurance number (SIN)", "123 456 789", "factual", "user", None)
    assert (e.value.code, str(e.value)) == ("bad_request", SECRET_REFUSAL)


def test_another_refusal_is_shown_without_its_code(page_for):
    p = answering(page_for, replies={"answer": {"error": "bad_request: answer is empty", "code": "bad_request"}})
    answer(p)
    assert p.evaluate("window.__apps.view(7).notice") == "Couldn't save: answer is empty"


def test_answer_that_does_not_stick_moves_to_left_for_you(page_for):
    p = answering(page_for, fail=["0:1"])
    assert answer(p) == {"saved": True, "filled": False}
    view = p.evaluate("window.__apps.view(7)")
    assert [q["id"] for q in view["questions"]] == ["3:0"]
    assert view["red"] == [{"id": "0:1", "frame": 0, "label": "Authorized?", "why": "value did not stick"}]
    assert view["counts"] == {"filled": 1, "amber": 0, "red": 2}


def test_answering_twice_answers_once_and_counts_once(page_for):
    p = answering(page_for)
    got = p.evaluate("""async ([a]) => { let open; window.__cfg.gates = {answer: new Promise((r) => { open = r; })};
      const first = window.__apps.answer(7, a);
      await window.__until(() => window.__log.asks.some(([t]) => t === 'answer'));
      const during = window.__apps.view(7).answering;
      const second = await window.__apps.answer(7, a);                       // a double click while the first is saving
      window.__cfg.gates = {}; open(); const done = await first;
      const third = await window.__apps.answer(7, a);                       // and one more after it finished
      return {during, second, done, third, answering: window.__apps.view(7).answering}; }""", [ANSWER])
    assert got["during"] == ["0:1"] and got["answering"] == []
    assert got["second"]["saved"] is False and got["done"] == {"saved": True, "filled": True}
    assert got["third"] == {"saved": True, "filled": True}                   # a late repeat is saved again, never counted
    assert [a[0] for a in asks(p)].count("answer") == 2
    assert p.evaluate("window.__apps.view(7).counts") == {"filled": 2, "amber": 0, "red": 1}


def test_a_top_frame_navigation_to_another_site_relinks_the_tab(page_for):
    p = bg(page_for, {"replies": {"start_application": STARTED, "fill_plan": plan(fill_item("0:0")),
                                  "link": {"found": False}, "digest": {"found": False, "key": "url:p", "digest": {}}},
                      "own": {"key": "url:own"}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    assert p.evaluate("window.__apps.job(7).job_id") == 42
    p.evaluate("window.__apps.dropFrames(7, 0, 'https://boards.acme.example.test/step2')")      # the same site (a step)
    assert p.evaluate("window.__apps.job(7).job_id") == 42
    p.evaluate("window.__apps.dropFrames(7, 3, 'https://other.test/frame')")                    # a frame: no relink
    assert p.evaluate("window.__apps.job(7).job_id") == 42
    p.evaluate("window.__apps.dropFrames(7, 0, 'https://careers.other.test/apply')")            # another company's form
    assert p.evaluate("window.__apps.job(7)") is None


def test_a_linked_tab_keeps_its_jobs_view_while_its_page_has_no_form(page_for):
    # a review step, or the page after the form: the header and the record (Mark applied) stay; no stale lists
    other = {"job_id": 77, "title": "Platform Engineer", "company": "Beta", "status": "applying"}
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": [STARTED, other],
                                                              "fill_plan": plan(fill_item("0:0"), {"id": "0:1", "action": "ask_user", "question": "Q?"})}})
    on_form(p, 7, 0, form(0, [fld("0:0"), fld("0:1")]))
    on_form(p, 7, 0, form(0, []))                                          # the review step shows no fields
    job = {"job_id": 42, "key": "url:own", "title": "Backend Developer", "company": "Acme"}
    assert p.evaluate("window.__apps.view(7)") == {"status": "idle", "amber": [], "red": [], "questions": [],
                                                    "autoFill": True, "job": job, "formless": True}
    p.evaluate("window.__apps.dropFrames(7, 0, 'https://acme.example.test/thanks')")   # a page of the same site
    assert p.evaluate("window.__apps.view(7).job.job_id") == 42
    assert p.evaluate("window.__apps.change(7, 'url:other')") == "linked"   # Change: the view is the new job's
    assert p.evaluate("window.__apps.view(7)")["job"]["job_id"] == 77
    p.evaluate("window.__apps.relink(7)")                                  # the tab read another posting: it goes
    assert p.evaluate("window.__apps.view(7)") is None
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": plan()}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    p.evaluate("window.__apps.dropFrames(7, 0, 'https://careers.other.test/')")        # another site: it goes
    assert p.evaluate("window.__apps.view(7)") is None


def test_the_start_cache_forgets_a_key(page_for):
    p = bg(page_for, {"replies": {"start_application": [STARTED, STARTED]}})
    p.evaluate("async () => { await window.__apps.start('k'); await window.__apps.start('k'); }")
    assert [a[0] for a in asks(p)] == ["start_application"]
    p.evaluate("async () => { window.__apps.forgetStart('k'); await window.__apps.start('k'); }")
    assert [a[0] for a in asks(p)] == ["start_application", "start_application"]
