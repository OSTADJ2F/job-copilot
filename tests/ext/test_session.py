"""Application session: form detection, refills that keep the user's edits, new pages of multi-step forms,
Apply clicks on postings, and the background's linking, planning and routing (with a fake helper and frames)."""
import pytest

from tests.ext.bg_harness import FAKE_BACKGROUND_CHROME, PANEL, SAY
from tests.ext.conftest import FIX
from tests.ext.orch_harness import HARNESS as ORCH, show

LINKEDIN ="https://www.linkedin.com/jobs/view/4012345678/"
LINKEDIN_SEARCH = "https://www.linkedin.com/jobs/search/?currentJobId=4012345678"
WORKDAY = "https://acme.wd3.myworkdayjobs.com/en-US/careers/job/apply"
GREEN, AMBER, RED = "rgb(22, 163, 74)", "rgb(245, 158, 11)", "rgb(220, 38, 38)"
FORM = "__jc.detect.isApplicationForm(document, location.href)"


def fields(p):
    return {f["label"]: f for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0, {probe: true})")}


def mark(p, fid):
    """The outline colour of the element marked for this field, or None."""
    return p.evaluate("""(id) => { const e = document.querySelector(`[data-jc-mark="${CSS.escape(id)}"]`);
      return e ? getComputedStyle(e).outlineColor : null; }""", fid)


# ---- the content session (one frame)

# ---- the real content script, with a fake `chrome`

FAKE_CHROME = """() => { window.__msgs = []; window.__listeners = [];
  window.chrome = { runtime: {
    sendMessage: (m) => { window.__msgs.push(m); return Promise.resolve(m.kind === 'frame' ? 3 : m.kind === 'field_fix' ? [] : undefined); },
    onMessage: { addListener: (f) => window.__listeners.push(f) } },
    storage: { local: { get: async () => ({}) }, onChanged: { addListener: () => {} } } }; }"""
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
        p.wait_for_function("window.__msgs.some((m) => m.kind === 'signal' && m.form)", timeout=6000)
        signal = next(m for m in p.evaluate("window.__msgs") if m["kind"] == "signal")
        # a signal says what the form looks like and reads nothing: no field is tagged yet
        assert signal["url"] == url and signal["fields"] > 0 and signal["fresh"] == signal["fields"] and signal["kept"] == 0
        assert p.evaluate("document.querySelectorAll('[data-jc-id]').length") == 0
        assert [m["kind"] for m in p.evaluate("window.__msgs")].count("frame") == 1   # asked once, at load
        # the background's scan: this frame's fields (the frame ID asked for now)
        sent = p.evaluate(COMMAND, [{"kind": "scan", "scope": "all", "probe": False}])
        assert sent["url"] == url and sent["frame"] == 3 and sent["doc"] == signal["doc"]
        assert sent["fields"] and all(f["id"].startswith("3:") for f in sent["fields"])
        # for linking: the page title, its headings, and its text without what form controls and labels say
        page = p.evaluate(COMMAND, [{"kind": "describe"}])
        assert page["title"] == "Lever apply" and page["headings"] == ["Software Engineer"]   # h1-h3 only
        assert "Submit your application" in page["text"] and "Full name" not in page["text"]
        assert "LinkedIn URL" not in page["text"] and "BuiltIn" not in page["text"]
        assert len(sent["doc"]) >= 8
        name = next(f for f in sent["fields"] if f["label"] == "Full name")
        # the background's fill command for this document: applied, results as the reply
        item = {"id": name["id"], "action": "fill", "value": "Sam Rivera", "source": "profile"}
        fill = {"kind": "fill", "doc": sent["doc"], "items": [item]}
        assert p.evaluate(COMMAND, [fill | {"doc": "an earlier page"}]) == []              # a plan for another document
        assert p.input_value("input[name=name]") == ""
        assert p.evaluate(COMMAND, [fill]) == [{"id": name["id"], "state": "filled", "before": ""}]
        assert p.input_value("input[name=name]") == "Sam Rivera"
        p.click("input[name=name]")                                         # the user's activity in the form is reported
        assert {"kind": "activity", "doc": sent["doc"], "id": name["id"], "focus": True} in p.evaluate("window.__msgs")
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
    # the worker restarted mid-call: the frame's scan asks for its ID again rather than keep the failure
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
            onMessage: { addListener: (f) => window.__listeners.push(f) } },
    storage: { local: { get: async () => ({}) }, onChanged: { addListener: () => {} } } }; }""")
        p.add_script_tag(path=str(dom_bundle.parent / "content.js"))
        p.wait_for_function("window.__msgs.some((m) => m.kind === 'signal')", timeout=6000)
        sent = p.evaluate(COMMAND, [{"kind": "scan", "scope": "all", "probe": False}])
        assert sent["frame"] == 3 and all(f["id"].startswith("3:") for f in sent["fields"])
        assert [m["kind"] for m in p.evaluate("window.__msgs")].count("frame") == 2
    finally:
        ctx.close()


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
    posted = p.evaluate("window.__posted")
    types = [m["type"] for m in posted if m["type"] != "documents"]
    # linked through the tab's own digest; the job's résumé state is asked for at once (no reply here: it waits)
    assert types == ["ping", "model", "digest", "start_application", "resume_diff", "quick_values", "fill_plan"]
    # the Documents dock asks for the base résumé, then for the linked job's documents
    assert [m.get("job_id") for m in posted if m["type"] == "documents"][-1] == 42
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
    assert (tab, frame, {k: v for k, v in cmd.items() if k != "run"}) == (7, 3, {"kind": "fill", "doc": "dX", "explicit": True,
                                                                               "items": [{"id": "3:1", "action": "fill", "value": "Yes", "source": "answers"}]})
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


# ---- helpers for the old session's callers (test_linking, test_jobs): the orchestrator in Auto mode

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
    """The orchestrator in Auto mode with `window.__apps` standing in for the old session (job, view, change, relink,
    dropFrames). cfg: own (the tab's posting), replies."""
    p = page_for("plain_article.html")
    p.evaluate(ORCH, {"preset": "auto", "own": cfg.get("own"), "replies": {"link": {"found": False}, **cfg.get("replies", {})}})
    p.evaluate("""() => { window.__apps = { job: (t) => __linking.job(t) ?? null, view: (t) => __orch.app(t),
      change: (t, k) => __orch.change(t, k), relink: (t) => __orch.relink(t),
      dropFrames: (t, f, u) => __orch.onNavigated(t, f, u) }; }""")
    return p


def on_form(p, tab, frame, msg):
    show(p, frame, msg, tab)
