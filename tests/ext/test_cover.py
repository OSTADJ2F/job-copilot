"""Cover letters in the extension: which field is one, the frame's attach of the cover letter PDF, the background's
flow (asked for at plan time, text through the frame's fill, a PDF through the résumé's attach path, the plan's own
item for the field dropped), and the panel's section. Fake helper, frames and panel; no file dialog ever opens."""
import pytest

from tests.ext.test_upload import AMBER, FAKE_BACKGROUND_CHROME, PANEL, SAY, STARTED, fld, form, mark, no_file_dialog

LETTER = "Dear Hiring Team,\n\nAcme needs a Python developer.\n\nI would be glad to talk."


def fields(p):
    return {f["label"]: f for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0, {probe: true})")}


# ---- which field is the cover letter

@pytest.mark.parametrize("flds, want", [
    ([fld("0:0", "Cover Letter", "file")], "0:0"),
    ([fld("0:0", "Cover letter", "textarea")], "0:0"),
    ([fld("0:0", "Cover Letter (optional)", "contenteditable")], "0:0"),
    ([fld("0:0", "Coverletter", "textarea")], "0:0"),
    ([fld("0:0", "Resume", "file"), fld("0:1", "Upload cover letter", "file")], "0:1"),
    ([fld("0:0", "Cover letter", "file"), fld("0:1", "Cover letter", "textarea")], "0:1"),   # text wins over a file
    ([fld("0:0", "Cover letter", "text")], None),            # a one-line input is not a letter
    ([fld("0:0", "Cover letter", "select")], None),
    ([fld("0:0", "Resume", "file"), fld("0:1", "Why do you want this job?", "textarea")], None),
    ([fld("0:0", "Resume/CV or Cover Letter", "file")], None),               # one upload for both: the résumé's
])
def test_cover_field_detection(page_for, flds, want):
    p = page_for("plain_article.html")
    assert p.evaluate("(f) => __jc.bgCover.coverFieldOf(f)?.id ?? null", flds) == want


# ---- the frame's attach command with which: "cover"

ATTACH_CMD = """async ([cmd, accept]) => {
  if (accept !== undefined) document.getElementById('cover').setAttribute('accept', accept);
  window.__asked = [];
  const get = async (req) => { window.__asked.push(req);
    return { ok: true, name: 'Sam Rivera - Cover Letter.pdf', mime: 'application/pdf', part: req.part, parts: 1, b64: 'JVBERg==' }; };
  return __jc.upload.attachCommand(cmd, get, 0, {quietMs: 50});
}"""


def cmd(p, fid, **extra):
    return {"kind": "attach", "doc": p.evaluate("__jc.fill.DOC"), "id": fid, "job_id": 42, "original": False,
            "restore": False, "snapshot": False, "force": False, "which": "cover", **extra}


def test_attach_command_attaches_the_cover_letter_pdf(page_for):
    p = page_for("cover_file.html")
    opened = no_file_dialog(p)
    by = fields(p)
    out = p.evaluate(ATTACH_CMD, [cmd(p, by["Cover Letter"]["id"])])
    assert out == {"ok": True, "name": "Sam Rivera - Cover Letter.pdf", "restored": []}
    assert p.evaluate("__asked") == [{"kind": "file", "job_id": 42, "which": "cover", "part": 0, "format": "pdf",
                                      "original": False}]
    assert p.evaluate("document.getElementById('cover').files[0].name") == "Sam Rivera - Cover Letter.pdf"
    assert p.evaluate("document.getElementById('resume').files.length") == 0
    assert mark(p, by["Cover Letter"]["id"]) == AMBER                       # drafted: the user reads it first
    assert opened == []


def test_the_cover_attach_refusals(page_for):
    p = page_for("cover_file.html")
    by = fields(p)
    # only a cover letter field takes it, and the résumé's attach still never goes into one
    out = p.evaluate(ATTACH_CMD, [cmd(p, by["Resume/CV"]["id"])])
    assert out["ok"] is False and out["error"] == "not a cover letter field" and p.evaluate("__asked") == []
    out = p.evaluate(ATTACH_CMD, [cmd(p, by["Cover Letter"]["id"], which=None)])
    assert out["ok"] is False and out["error"] == "a cover letter field" and p.evaluate("__asked") == []
    out = p.evaluate(ATTACH_CMD, [cmd(p, by["Cover Letter"]["id"], doc="an earlier page")])
    assert out["error"] == "the page changed"
    # a field that takes only Word files cannot take the PDF
    out = p.evaluate(ATTACH_CMD, [cmd(p, by["Cover Letter"]["id"]), ".docx"])
    assert out["ok"] is False and "Word files only" in out["error"] and p.evaluate("__asked") == []
    # the user's own file stays
    p.evaluate("__jc.fill.trackUserEdits()")
    p.evaluate("__jc.upload.trackFilePicks()")
    with p.expect_file_chooser() as chooser:
        p.click("#cover")
    chooser.value.set_files(files=[{"name": "mine.pdf", "mimeType": "application/pdf", "buffer": b"%PDF mine"}])
    out = p.evaluate(ATTACH_CMD, [cmd(p, by["Cover Letter"]["id"]), ".pdf"])
    assert out["ok"] is False and "your own file" in out["error"] and p.evaluate("__asked") == []
    assert p.evaluate("document.getElementById('cover').files[0].name") == "mine.pdf"


def test_one_upload_for_both_takes_the_resume_and_never_the_cover_letter(page_for):
    p = page_for("cover_file.html")
    p.evaluate("""() => { document.getElementById('resume').closest('.field').remove();
      document.querySelector('label[for=cover]').textContent = 'Resume/CV or Cover Letter'; }""")
    fid = fields(p)["Resume/CV or Cover Letter"]["id"]
    out = p.evaluate(ATTACH_CMD, [cmd(p, fid)])                             # the cover letter: not into this one
    assert out["ok"] is False and out["error"] == "not a cover letter field" and p.evaluate("__asked") == []
    out = p.evaluate(ATTACH_CMD, [cmd(p, fid, which=None)])                 # the résumé goes in
    assert out["ok"] is True and p.evaluate("__asked")[0]["which"] == "resume"


# ---- the background (fake helper and frames)

HARNESS = """(cfg) => {
  const log = {asks: [], fills: [], attaches: [], order: []};
  window.__cfg = cfg; window.__log = log;
  const ask = async (type, payload) => {
    log.asks.push([type, payload]); log.order.push(type);
    let r = (window.__cfg.replies || {})[type];
    if (Array.isArray(r)) r = r.shift();
    if (r === undefined) throw Object.assign(new Error('internal: no reply for ' + type), {code: 'internal'});
    if (r.error) throw Object.assign(new Error(r.code + ': ' + r.error), {code: r.code});
    if (type === 'fill_plan') return {items: payload.fields.map((f) => f.kind === 'file'
      ? {id: f.id, action: 'leave'} : {id: f.id, action: 'fill', value: 'PLAN', source: 'profile'})};
    return r;
  };
  let apps, covers;
  const resumes = new __jc.bgResume.Resumes({
    ask,
    send: async (tab, frame, cmd) => { log.attaches.push([tab, frame, cmd]); log.order.push(cmd.kind);
      const r = window.__cfg.attach; return typeof r === 'function' ? r(cmd) : r === undefined ? true : r; },
    job: (tab) => apps.job(tab), frames: (tab) => apps.frames(tab), amend: (tab, fn) => apps.amend(tab, fn),
    changed: () => {},
  });
  const fill = async (tab, frame, doc, items) => { log.order.push('fill'); log.fills.push([frame, doc, items]);
    await window.__fillGate;
    return items.map((i) => ({id: i.id, state: (window.__cfg.states || {})[i.id] || 'filled', ...((window.__cfg.errors || {})[i.id] || {})})); };
  covers = new __jc.bgCover.Covers({
    ask, fill, attach: (tab, job, field, doc) => resumes.attachCover(tab, job, field, doc),
    job: (tab) => apps.job(tab), frames: (tab) => apps.frames(tab), changed: () => {},
  });
  apps = new __jc.bg.AppSessions({
    ask, fill, openerPosting: async () => null, ownPosting: async () => ({key: 'url:a'}), changed: () => {},
    autoFill: () => true,
    linked: (tab, job) => resumes.linked(tab, job),
    beforePlan: (tab, job, frames) => { covers.onPlan(tab, job, frames); return resumes.beforePlan(tab, job, frames); },
  });
  window.__apps = apps; window.__covers = covers;
  window.__view = (tab) => covers.decorate(tab, resumes.decorate(tab, apps.view(tab)));
  window.__until = async (cond) => { for (let i = 0; !cond(); i++) { if (i > 400) throw new Error('timed out');
    await new Promise((r) => setTimeout(r, 5)); } };
}"""
TEXT = {"text": LETTER, "words": 15}
RESUME = fld("0:0", "Resume/CV", "file", accept=".pdf,.doc,.docx")
NAME = fld("0:1", "First Name")
COVER_AREA = fld("0:2", "Cover Letter", "textarea")
COVER_FILE = fld("0:2", "Cover Letter", "file", accept=".pdf")
READY = {"state": "ready", "changes": 0, "edits": [], "reorders": []}


def harness(page_for, replies=None, **cfg):
    p = page_for("plain_article.html")
    p.evaluate(HARNESS, {"replies": {"start_application": STARTED, "fill_plan": "computed", "resume_diff": READY,
                                     "cover_letter": TEXT, **(replies or {})}, **cfg})
    return p


def on_form(p, msg, tab=7):
    p.evaluate("([t, m]) => window.__apps.onForm(t, m.frame, m)", [tab, msg])


def asks(p, kind):
    return [a for t, a in p.evaluate("window.__log.asks") if t == kind]


def cover_fills(p, fid="0:2"):
    return [i for _, _, items in p.evaluate("window.__log.fills") for i in items if i["id"] == fid]


def drafted(p):
    return [i for _, _, items in p.evaluate("window.__log.fills") for i in items if i.get("source") == "drafted"]


def settle(p, cond="window.__view(7)?.cover?.state === 'ready' && !window.__view(7).cover.deliverError && "
                    "(window.__view(7).cover.delivered || !window.__view(7).cover.field)"):
    p.evaluate("(c) => __until(() => eval(c))", cond)


def test_a_cover_textarea_is_filled_with_the_letter_and_the_plans_own_item_is_dropped(page_for):
    p = harness(page_for)
    on_form(p, form([NAME, COVER_AREA]))
    settle(p)
    assert asks(p, "cover_letter") == [{"job_id": 42, "mode": "text"}]
    assert cover_fills(p) == [{"id": "0:2", "action": "fill", "value": LETTER, "source": "drafted", "reason": "cover letter"}]
    plan_filled = [i["id"] for _, _, items in p.evaluate("window.__log.fills") for i in items if i["value"] == "PLAN"]
    assert plan_filled == ["0:1"]                                            # the plan's draft never reaches the cover field
    cover = p.evaluate("window.__view(7).cover")
    assert cover == {"state": "ready", "mode": "text", "field": True, "text": LETTER, "words": 15,
                     "delivered": "Filled into the form"}


def test_the_letter_is_asked_for_once_per_field_and_document(page_for):
    p = harness(page_for)
    on_form(p, form([NAME, COVER_AREA]))
    settle(p)
    on_form(p, form([NAME, COVER_AREA], doc="d0"))                           # the same document again
    on_form(p, form([NAME, fld("0:3", "Another")], doc="d0"))
    p.wait_for_timeout(100)
    assert len(asks(p, "cover_letter")) == 1
    on_form(p, form([NAME, COVER_AREA], doc="d1"))                           # a new document asks again (the helper reuses it)
    p.evaluate("(c) => __until(() => eval(c))", "window.__log.asks.filter(([t]) => t === 'cover_letter').length === 2")
    settle(p)
    assert len(cover_fills(p)) == 2


def test_a_cover_field_holding_something_is_not_asked_for(page_for):
    p = harness(page_for)
    on_form(p, form([NAME, fld("0:2", "Cover Letter", "textarea", "My own words")]))
    p.evaluate("(c) => __until(() => eval(c))", "window.__log.order.includes('fill')")
    p.wait_for_timeout(100)
    assert asks(p, "cover_letter") == [] and cover_fills(p) == []


def test_automatic_delivery_fills_only_the_cover_fields_that_were_empty(page_for):
    # saved progress restored a letter into the textarea; the empty file field starts the letter: only it gets one
    ok = {"ok": True, "name": "Sam Rivera - Cover Letter.pdf", "restored": []}
    mine = fld("0:2", "Cover Letter", "textarea", "My own words")
    p = harness(page_for, attach=ok)
    on_form(p, form([NAME, mine, fld("0:3", "Cover Letter", "file", accept=".pdf")]))
    settle(p)
    assert asks(p, "cover_letter") == [{"job_id": 42, "mode": "file"}]
    assert cover_fills(p) == []                                              # the filled textarea is never written
    assert [c["id"] for _, _, c in p.evaluate("window.__log.attaches") if c.get("which") == "cover"] == ["0:3"]
    assert p.evaluate("window.__view(7).cover.delivered") == "Attached Sam Rivera - Cover Letter.pdf"
    p.evaluate("window.__covers.write(7)")                                   # the panel's Write: every cover field
    p.evaluate("(c) => __until(() => eval(c))", "window.__log.fills.some(([, , items]) => items.some((i) => i.id === '0:2'))")
    assert cover_fills(p)[-1]["value"] == LETTER


def test_the_users_own_text_in_the_field_is_left_alone(page_for):
    p = harness(page_for, states={"0:2": "user"})
    on_form(p, form([NAME, COVER_AREA]))
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7).cover?.state === 'ready' && window.__view(7).cover.deliverError")
    cover = p.evaluate("window.__view(7).cover")
    assert cover["deliverError"] == "You've already changed that field, so it was left alone" and "delivered" not in cover
    assert cover["text"] == LETTER


def test_a_fill_that_does_not_stick_is_reported(page_for):
    p = harness(page_for, states={"0:2": "failed"}, errors={"0:2": {"error": "value did not stick"}})
    on_form(p, form([NAME, COVER_AREA]))
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7).cover?.deliverError")
    assert p.evaluate("window.__view(7).cover.deliverError") == "Couldn't fill it: value did not stick"


def test_a_cover_file_field_gets_the_pdf_through_the_attach_path(page_for):
    ok = {"ok": True, "name": "Sam Rivera - Cover Letter.pdf", "restored": []}
    p = harness(page_for, replies={"resume_diff": {"state": "running", "changes": 0}}, attach=ok)
    on_form(p, form([RESUME, NAME, COVER_FILE]))
    settle(p)
    assert asks(p, "cover_letter") == [{"job_id": 42, "mode": "file"}]
    attaches = [c for _, _, c in p.evaluate("window.__log.attaches") if c["kind"] == "attach"]
    assert attaches == [{"kind": "attach", "doc": "d0", "id": "0:2", "job_id": 42, "original": False, "restore": False,
                         "snapshot": False, "force": False, "which": "cover"}]
    assert cover_fills(p) == []                                              # no text goes into a file field
    view = p.evaluate("window.__view(7)")
    assert view["cover"] == {"state": "ready", "mode": "file", "field": True, "text": LETTER, "words": 15,
                             "delivered": "Attached Sam Rivera - Cover Letter.pdf"}
    assert "attached" not in view["resume"] and "attaching" not in view["resume"]   # the résumé's state is its own


@pytest.mark.parametrize("reply, shown", [
    ({"ok": False, "error": "you chose your own file", "restored": []}, "Couldn't attach it: you chose your own file"),
    ({"ok": False, "removed": True, "error": "the site removed the file", "restored": []},
     "This site removed the file; attach it yourself"),
])
def test_a_cover_file_that_does_not_go_in_is_reported(page_for, reply, shown):
    p = harness(page_for, attach=reply)
    on_form(p, form([NAME, COVER_FILE]))
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7).cover?.deliverError")
    assert p.evaluate("window.__view(7).cover.deliverError") == shown


def test_a_helper_failure_is_shown_and_not_retried_by_itself(page_for):
    err = {"error": "couldn't write a cover letter without unsupported claims", "code": "cover_unsupported"}
    p = harness(page_for, replies={"cover_letter": [err, TEXT]})
    on_form(p, form([NAME, COVER_AREA]))
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7).cover?.state === 'failed'")
    cover = p.evaluate("window.__view(7).cover")
    assert cover["error"] == "couldn't write a cover letter without unsupported claims" and cover["code"] == "cover_unsupported"
    on_form(p, form([NAME, COVER_AREA]))
    p.wait_for_timeout(100)
    assert len(asks(p, "cover_letter")) == 1 and cover_fills(p) == []
    p.evaluate("window.__covers.write(7)")                                   # the panel's Write cover letter tries again
    settle(p)
    assert len(asks(p, "cover_letter")) == 2 and len(cover_fills(p)) == 1


def test_the_panels_write_regenerate_and_save(page_for):
    new = {"text": "A second letter.", "words": 3}
    p = harness(page_for, replies={"cover_letter": [TEXT, TEXT, new, {"text": "Mine.", "words": 1}]})
    on_form(p, form([NAME]))                                                 # a form with no cover letter field
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7)?.job")
    assert p.evaluate("window.__view(7).cover") == {"state": "none", "mode": "text", "field": False}
    p.evaluate("window.__covers.write(7)")
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7).cover.state === 'ready'")
    assert p.evaluate("window.__view(7).cover.text") == LETTER and drafted(p) == []   # shown, not filled
    on_form(p, form([NAME, COVER_AREA]))                                     # now the form has one: a plan asks again
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7).cover.field && window.__view(7).cover.delivered")
    p.evaluate("window.__covers.regenerate(7)")
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7).cover.text === 'A second letter.' && window.__view(7).cover.delivered")
    assert asks(p, "cover_letter")[-1] == {"job_id": 42, "mode": "text", "regenerate": True}
    assert cover_fills(p)[-1]["value"] == "A second letter."
    p.evaluate("window.__covers.save(7, 'Mine.')")
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7).cover.text === 'Mine.' && window.__view(7).cover.delivered")
    assert asks(p, "cover_letter")[-1] == {"job_id": 42, "mode": "text", "text": "Mine."}
    assert cover_fills(p)[-1]["value"] == "Mine."


def test_a_request_is_not_started_twice_at_once(page_for):
    p = harness(page_for)
    on_form(p, form([NAME]))
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7)?.job")
    p.evaluate("Promise.all([window.__covers.write(7), window.__covers.write(7), window.__covers.regenerate(7)])")
    # a plain Write meanwhile is not needed; the Regenerate waits its turn rather than running at once
    assert asks(p, "cover_letter") == [{"job_id": 42, "mode": "text"}, {"job_id": 42, "mode": "text", "regenerate": True}]


# ---- the real background script and the panel's commands

def test_background_wiring_for_the_cover_letter(page_for, dom_bundle):
    url = "https://boards.greenhouse.io/acme/jobs/1"
    replies = {"ping": {}, "start_application": STARTED, "fill_plan": "computed",
               "resume_diff": {"state": "ready", "changes": 0, "edits": [], "reorders": []},
               "digest": {"key": "url:acme/1", "cached": False, "found": True, "digest": {"title": "Backend Developer"}},
               "cover_letter": TEXT}
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, replies)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(PANEL)
    p.evaluate(SAY, [{"kind": "page", "url": url, "text": "Backend Developer at Acme", "jsonld": [], "hint": None}, 0])
    p.evaluate(SAY, [form([fld("3:0", "First Name"), fld("3:1", "Cover Letter", "textarea")], doc="dX", frame=3) | {"url": url}, 3])
    p.wait_for_function("window.__pushes.at(-1).app?.cover?.delivered")
    fills = [c for _, _, c in p.evaluate("window.__toFrames") if c["kind"] == "fill"]
    mine = [i for c in fills for i in c["items"] if i["id"] == "3:1"]
    assert mine == [{"id": "3:1", "action": "fill", "value": LETTER, "source": "drafted", "reason": "cover letter"}]
    assert [m for m in p.evaluate("window.__posted") if m["type"] == "cover_letter"][0] | {"id": 0} == {
        "type": "cover_letter", "id": 0, "job_id": 42, "mode": "text"}
    for cmd_, want in [({"kind": "cover_regenerate", "tabId": 7}, {"regenerate": True}),
                       ({"kind": "cover_save", "tabId": 7, "text": "Mine."}, {"text": "Mine."}),
                       ({"kind": "cover_write", "tabId": 7}, {})]:
        n = len([m for m in p.evaluate("window.__posted") if m["type"] == "cover_letter"])
        p.evaluate("(m) => window.__panelSays(m)", cmd_)
        p.wait_for_function("(n) => window.__posted.filter((m) => m.type === 'cover_letter').length > n", arg=n)
        last = [m for m in p.evaluate("window.__posted") if m["type"] == "cover_letter"][-1]
        assert {k: v for k, v in last.items() if k not in ("id", "type", "job_id", "mode")} == want
        p.wait_for_function("window.__pushes.at(-1).app.cover.state === 'ready'")


# ---- the panel's section

SECTION = """([c, extra]) => { window.__said = [];
  const box = __jc.panelCover.coverSection(c, 7, 42, (m) => window.__said.push(m));
  document.body.replaceChildren(box);
  return document.body.innerText; }"""


def section(p, c):
    return p.evaluate(SECTION, [c, None])


def said(p):
    return p.evaluate("window.__said")


def view(**kw):
    return {"state": "none", "mode": "text", "field": False, **kw}


def test_panel_write_button_and_the_letter(page_for):
    p = page_for("plain_article.html")
    assert "Cover letter" in section(p, view())
    p.get_by_role("button", name="Write cover letter").click()
    assert said(p) == [{"kind": "cover_write", "tabId": 7}]
    assert p.get_by_role("button", name="Edit").count() == 0
    text = section(p, view(state="ready", text="Hi <b>there</b>,\n\nSecond paragraph.", words=4, delivered="Filled into the form",
                           field=True))
    assert "Hi <b>there</b>," in text and "4 words" in text and "Filled into the form" in text
    assert p.locator("b").count() == 0                                       # text only, never markup
    assert p.get_by_role("button", name="Write cover letter").count() == 0
    p.get_by_role("button", name="Regenerate").click()
    assert said(p) == [{"kind": "cover_regenerate", "tabId": 7}]


@pytest.mark.parametrize("c, shows", [
    (view(state="writing"), "Writing the cover letter…"),
    (view(state="failed", code="cover_unsupported", error="couldn't write a cover letter without unsupported claims"),
     "Cover letter: couldn't write a cover letter without unsupported claims"),
    (view(state="failed", code="usage_limit", error="Claude usage limit reached", reset_at="2026-12-02T15:00:00+00:00"),
     "resets 2026-12-02T15:00:00+00:00"),
    (view(state="ready", text="Letter.", words=1, deliverError="You've already changed that field, so it was left alone"),
     "You've already changed that field, so it was left alone"),
    (view(state="ready", text="Letter.", words=1, delivered="Attached Sam Rivera - Cover Letter.pdf", mode="file", field=True),
     "Attached Sam Rivera - Cover Letter.pdf"),
])
def test_panel_cover_states(page_for, c, shows):
    p = page_for("plain_article.html")
    assert shows in section(p, c)
    busy = c["state"] == "writing"
    for name in ("Write cover letter", "Edit", "Regenerate"):
        for b in p.get_by_role("button", name=name).all():
            assert b.is_disabled() == busy


def test_panel_failed_with_no_letter_offers_write_again(page_for):
    p = page_for("plain_article.html")
    section(p, view(state="failed", error="tailor: bad reply"))
    p.get_by_role("button", name="Write cover letter").click()
    assert said(p) == [{"kind": "cover_write", "tabId": 7}]


RENDER = """([c]) => { const box = __jc.panelCover.coverSection(c, 7, 42, (m) => window.__said.push(m));
  document.body.replaceChildren(box); return document.body.innerText; }"""          # a push rebuilds the panel


def test_panel_edit_and_save(page_for):
    p = page_for("plain_article.html")
    c = view(state="ready", text=LETTER, words=15)
    section(p, c)
    p.get_by_role("button", name="Edit").click()
    area = p.locator("textarea")
    assert area.input_value() == LETTER
    area.fill("My own letter.\n\nSecond.  ")
    p.evaluate(RENDER, [c])
    assert p.locator("textarea").input_value() == "My own letter.\n\nSecond.  "   # the draft survives a push
    p.get_by_role("button", name="Save").click()
    assert said(p) == [{"kind": "cover_save", "tabId": 7, "text": "My own letter.\n\nSecond.  "}]
    assert p.locator("textarea").count() == 0
    # the draft stays on screen until a push shows it as the letter, whatever pushes come first
    text = p.evaluate(RENDER, [c])
    assert "Saving your letter…" in text and "My own letter." in text and p.get_by_role("button", name="Edit").count() == 0
    text = p.evaluate(RENDER, [view(state="writing", busy=True, text=LETTER, words=15)])
    assert "Saving your letter…" in text and "Writing the cover letter…" not in text
    text = p.evaluate(RENDER, [view(state="ready", busy=True, text="My own letter.\n\nSecond.", words=4)])   # saved
    assert "Saving" not in text and "4 words" in text and p.get_by_role("button", name="Edit").count() == 1
    p.get_by_role("button", name="Edit").click()                              # the draft is gone: the saved letter
    assert p.locator("textarea").input_value() == "My own letter.\n\nSecond."
    p.locator("textarea").fill("   ")
    assert p.get_by_role("button", name="Save").is_disabled()
    p.get_by_role("button", name="Cancel").click()
    assert p.locator("textarea").count() == 0 and len(said(p)) == 1


def test_panel_a_save_that_fails_gives_the_draft_back(page_for):
    p = page_for("plain_article.html")
    c = view(state="ready", text=LETTER, words=15)
    section(p, c)
    p.get_by_role("button", name="Edit").click()
    p.locator("textarea").fill("Mine, unsaved.")
    p.get_by_role("button", name="Save").click()
    p.evaluate(RENDER, [view(state="failed", text=LETTER, words=15, error="the helper stopped", busy=False)])
    assert p.locator("textarea").count() == 0                                 # a push from before the request began
    p.evaluate(RENDER, [view(state="writing", busy=True, text=LETTER)])        # it began
    p.evaluate(RENDER, [view(state="failed", text=LETTER, words=15, error="the helper stopped")])
    assert p.locator("textarea").input_value() == "Mine, unsaved."           # it began and failed: the draft is back
    assert p.get_by_role("button", name="Save").is_enabled()


def test_panel_regenerate_waits_while_a_request_is_in_flight(page_for):
    p = page_for("plain_article.html")
    section(p, view(state="ready", text=LETTER, words=15, busy=True))
    assert p.get_by_role("button", name="Regenerate").is_disabled() and p.get_by_role("button", name="Edit").is_enabled()
    p.get_by_role("button", name="Edit").click()                              # a Save stays possible: it is queued
    assert p.get_by_role("button", name="Save").is_enabled()
    p.get_by_role("button", name="Cancel").click()
    section(p, view(state="none", busy=True))
    assert p.get_by_role("button", name="Write cover letter").is_disabled()


# ---- a Save or Regenerate during a request is queued, never dropped

def test_a_save_during_a_request_is_applied_afterwards(page_for):
    mine = {"text": "Mine.\n\nTwo.", "words": 2}
    p = harness(page_for, replies={"cover_letter": [TEXT, mine]})
    p.evaluate("() => { window.__fillGate = new Promise((r) => { window.__open = r; }); }")     # the first delivery hangs
    p.evaluate("([t, m]) => { window.__apps.onForm(t, m.frame, m); }", [7, form([NAME, COVER_AREA])])   # not awaited: the gate holds it
    try:
        p.evaluate("(c) => __until(() => eval(c))", "window.__log.fills.some(([, , items]) => items.some((i) => i.id === '0:2'))")
        cover = p.evaluate("window.__view(7).cover")
        assert cover["busy"] is True and cover["state"] == "ready"              # the letter is there; delivery is in flight
        p.evaluate("() => { window.__covers.regenerate(7); }")                  # superseded by the Save that follows
        p.evaluate("() => { window.__covers.save(7, 'Mine.\\n\\nTwo.'); }")
        assert len(asks(p, "cover_letter")) == 1
    finally:
        p.evaluate("window.__open()")                                           # never leave the delivery hanging
    p.evaluate("(c) => __until(() => eval(c))", "window.__view(7).cover.text === 'Mine.\\n\\nTwo.' && !window.__view(7).cover.busy")
    assert asks(p, "cover_letter") == [{"job_id": 42, "mode": "text"}, {"job_id": 42, "mode": "text", "text": "Mine.\n\nTwo."}]
    assert cover_fills(p)[-1]["value"] == "Mine.\n\nTwo."


def test_a_form_with_a_textarea_and_a_file_field_gets_both(page_for):
    ok = {"ok": True, "name": "Sam Rivera - Cover Letter.pdf", "restored": []}
    p = harness(page_for, attach=ok)
    on_form(p, form([NAME, COVER_AREA, fld("0:3", "Cover letter file", "file", accept=".pdf")]))
    settle(p)
    assert asks(p, "cover_letter") == [{"job_id": 42, "mode": "file"}]
    assert [i["value"] for i in cover_fills(p)] == [LETTER]
    attaches = [c for _, _, c in p.evaluate("window.__log.attaches") if c["kind"] == "attach"]
    assert [a["id"] for a in attaches] == ["0:3"]
    assert p.evaluate("window.__view(7).cover.delivered") == "Filled into the form; Attached Sam Rivera - Cover Letter.pdf"


# ---- the frame's own fill of a multi-paragraph letter

def put(p, fid, value):
    return p.evaluate("(items) => __jc.fill.applyItems(items)", [
        {"id": fid, "action": "fill", "value": value, "source": "drafted", "reason": "cover letter"}])


def test_a_multi_paragraph_letter_goes_through_the_frames_fill(page_for):
    p = page_for("cover_text.html")
    p.evaluate("__jc.fill.trackUserEdits()")
    fid = fields(p)["Cover Letter"]["id"]
    assert [o["state"] for o in put(p, fid, LETTER)] == ["filled"]
    assert p.evaluate("document.getElementById('cover').value") == LETTER
    assert mark(p, fid) == AMBER
    p.fill("#cover", "My own words")                                         # the user edits it: a later fill leaves it alone
    assert [o["state"] for o in put(p, fid, "Another")] == ["user"] and p.input_value("#cover") == "My own words"


def test_a_contenteditable_cover_letter_keeps_its_lines(page_for):
    p = page_for("cover_editable.html")
    fid = fields(p)["Cover Letter"]["id"]
    assert [o["state"] for o in put(p, fid, LETTER)] == ["filled"]
    assert p.evaluate("document.getElementById('cover').innerText") == LETTER
    assert p.evaluate("document.querySelectorAll('#cover br').length") == 4
    assert p.evaluate("document.getElementById('cover').children.length") == 4     # only <br>: no markup from the text
