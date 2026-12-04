"""The résumé upload: attaching a file to a form's file field, putting back what a site's résumé parser overwrote,
the background's ordering (attach first when the tailored résumé is ready, else fill now and attach when it is),
the file transfer through the background, and the panel's résumé line with its compare view."""
import base64

import pytest

from tests.ext.conftest import FIX

GREEN, AMBER, RED = "rgb(22, 163, 74)", "rgb(245, 158, 11)", "rgb(220, 38, 38)"
WORKDAY = "https://acme.wd3.myworkdayjobs.com/en-US/careers/job/apply/autofillWithResume"
RESTORED = "restored after the site read your résumé"


def fields(p):
    return {f["label"]: f for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0, {probe: true})")}


def mark(p, fid):
    return p.evaluate("""(id) => { const e = document.querySelector(`[data-jc-mark="${CSS.escape(id)}"]`);
      return e ? getComputedStyle(e).outlineColor : null; }""", fid)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def no_file_dialog(p):
    """Records any file chooser the page opens (none may)."""
    opened = []
    p.on("filechooser", lambda fc: opened.append(fc))
    return opened


# ---- attaching a file (content)

def test_attach_file_sets_name(page_for):
    p = page_for("resume_parser.html")
    opened = no_file_dialog(p)
    rid = fields(p)["Resume/CV"]["id"]
    p.evaluate("""() => { const i = document.getElementById('resume'); window.__ev = [];
      for (const t of ['input', 'change', 'click']) i.addEventListener(t, (e) => window.__ev.push([t, e.bubbles]));
      document.addEventListener('change', (e) => window.__ev.push(['bubbled', e.target.id])); }""")
    data = bytes(range(256)) * 3
    r = p.evaluate("([id, b]) => __jc.upload.attachFile(id, 'Sam Rivera - Resume.pdf', 'application/pdf', b)", [rid, b64(data)])
    assert r == {"id": rid, "ok": True, "got": "Sam Rivera - Resume.pdf"}
    got = p.evaluate("""async () => { const f = document.getElementById('resume').files[0];
      return [f.name, f.type, [...new Uint8Array(await f.arrayBuffer())]]; }""")
    assert got[:2] == ["Sam Rivera - Resume.pdf", "application/pdf"] and bytes(got[2]) == data
    assert p.evaluate("window.__ev") == [["input", True], ["change", True], ["bubbled", "resume"]]   # never a click
    assert opened == []
    # only a file input of this document takes a file
    name = fields(p)["First Name"]["id"]
    r = p.evaluate("(id) => __jc.upload.attachFile(id, 'R.pdf', 'application/pdf', btoa('%PDF'))", name)
    assert r["ok"] is False and r["error"] == "not a file field"
    assert p.evaluate("document.getElementById('first_name').type") == "text"
    assert p.evaluate("__jc.upload.attachFile('0:99', 'R.pdf', 'application/pdf', btoa('%PDF'))")["error"] == "not found"


@pytest.mark.parametrize("accept, fmt", [
    (".pdf,.doc,.docx", "pdf"), (".doc,.docx", "docx"), (".docx", "docx"), ("application/msword", "docx"),
    (".DOCX, .DOC", "docx"), (".pdf", "pdf"), ("application/pdf,.docx", "pdf"), ("", "pdf"), (None, "pdf"),
    ("image/*", "pdf"), ("*/*", "pdf"),
    ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
])
def test_format_follows_the_fields_accept(page_for, accept, fmt):
    p = page_for("plain_article.html")
    assert p.evaluate("(a) => __jc.upload.formatFor(a)", accept) == fmt


def test_fetch_file_assembles_its_parts_in_order(page_for):
    p = page_for("plain_article.html")
    p.evaluate("""() => { window.__asked = [];
      window.__get = (chunks, extra = {}) => async (part) => { window.__asked.push(part);
        return { ok: true, name: 'R.pdf', mime: 'application/pdf', part, parts: chunks.length, b64: chunks[part], ...(extra[part] || {}) }; }; }""")
    got = p.evaluate("__jc.upload.fetchFile(__get(['JVBE', 'Ri0x', 'LjQ=']))")
    assert got == {"name": "R.pdf", "mime": "application/pdf", "b64": "JVBERi0xLjQ="} and p.evaluate("__asked") == [0, 1, 2]
    for bad in ["__get(['a', 'b'], {1: {name: 'Other.pdf'}})", "__get(['a', 'b'], {1: {parts: 3}})",
                "async () => ({ok: false, error: 'the tailored résumé isn\\'t ready'})", "__get(new Array(60).fill('QQ=='))"]:
        assert p.evaluate(f"__jc.upload.fetchFile({bad}).then(() => 'ok', (e) => 'threw: ' + e.message)").startswith("threw")


def test_fetch_file_starts_again_once_when_the_file_changes_between_parts(page_for):
    p = page_for("plain_article.html")
    # versions handed out per request: a revert swapped the file after part 0, then it stays
    p.evaluate("""() => { window.__asked = [];
      window.__versioned = (versions) => async (part) => { window.__asked.push(part);
        const v = versions.shift() ?? 'v2';
        return { ok: true, name: 'R.pdf', mime: 'application/pdf', part, parts: 2, version: v, b64: v === 'v1' ? ['JVBE', 'Rg=='][part] : ['JVBE', 'Ri0y'][part] }; }; }""")
    got = p.evaluate("__jc.upload.fetchFile(__versioned(['v1', 'v2', 'v2', 'v2']))")
    assert got["b64"] == "JVBERi0y" and p.evaluate("__asked") == [0, 1, 0, 1]
    p.evaluate("window.__asked = []")
    out = p.evaluate("__jc.upload.fetchFile(__versioned(['v1', 'v2', 'v2', 'v3'])).then(() => 'ok', (e) => e.message)")
    assert out == "the file changed while it was sent; try again" and p.evaluate("__asked") == [0, 1, 0, 1]


# ---- putting back what the parser overwrote (content)

def fill(p, *pairs):
    by = fields(p)
    items = [{"id": by[label]["id"], "action": "fill", "value": value, "source": "profile"} for label, value in pairs]
    return p.evaluate("(items) => __jc.fill.applyItems(items)", items)


ATTACH = "([id, q]) => __jc.upload.attachResumeAndRestore(id, 'R.pdf', 'application/pdf', btoa('%PDF'), {quietMs: q})"


def test_restore_after_parser_overwrite(page_for):
    p = page_for("resume_parser.html")
    by = fields(p)
    p.evaluate("""() => document.getElementById('resume').addEventListener('change', () => {
      document.getElementById('email').value = 'parsed@example.test'; })""")      # a field the extension never set
    fill(p, ("First Name", "Sam"), ("Last Name", "Rivera"))
    out = p.evaluate(ATTACH, [by["Resume/CV"]["id"], 100])
    assert out == {"ok": True, "name": "R.pdf", "restored": [{"id": by["First Name"]["id"], "ok": True}]}
    assert p.input_value("#first_name") == "Sam" and p.input_value("#last_name") == "Rivera"
    assert p.input_value("#email") == "parsed@example.test"                   # left alone
    assert mark(p, by["First Name"]["id"]) == AMBER and mark(p, by["Last Name"]["id"]) == GREEN
    assert mark(p, by["Resume/CV"]["id"]) == GREEN


def test_restore_waits_for_a_slow_parser_to_settle(page_for):
    p = page_for("resume_parser.html")
    by = fields(p)
    p.evaluate("""() => { const i = document.getElementById('resume');
      i.replaceWith(i.cloneNode(true)); const again = document.getElementById('resume');
      again.addEventListener('change', () => { const s = document.createElement('p'); s.textContent = 'Parsing…';
        document.body.append(s);
        setTimeout(() => { document.getElementById('first_name').value = 'LATE'; s.remove(); }, 300); }); }""")
    by = fields(p)
    fill(p, ("First Name", "Sam"))
    out = p.evaluate(ATTACH, [by["Resume/CV"]["id"], 500])
    assert out["restored"] == [{"id": by["First Name"]["id"], "ok": True}] and p.input_value("#first_name") == "Sam"


SLOW_PARSER = """(mutates) => { const i = document.getElementById('resume'); i.replaceWith(i.cloneNode(true));
  document.getElementById('resume').addEventListener('change', () => {
    document.getElementById('first_name').value = 'PARSED';                  // at once, as the fixture's parser does
    const s = document.createElement('p'); s.textContent = 'Uploading…'; document.body.append(s);
    setTimeout(() => { document.getElementById('first_name').value = 'LATE';  // after a slow round trip
      if (mutates) s.remove(); }, 2000); }); }"""
WATCH = """([id, cap]) => { window.__later = [];
  return __jc.upload.attachResumeAndRestore(id, 'R.pdf', 'application/pdf', btoa('%PDF'),
    {quietMs: 200, capMs: cap, later: {run: (work) => work(), report: (r) => window.__later.push(r)}}); }"""


def test_restore_watches_a_parser_that_writes_after_two_seconds(page_for):
    p = page_for("resume_parser.html")
    p.evaluate(SLOW_PARSER, True)
    by = fields(p)
    fill(p, ("First Name", "Sam"))
    out = p.evaluate(WATCH, [by["Resume/CV"]["id"], 4000])
    assert out["restored"] == [{"id": by["First Name"]["id"], "ok": True}] and p.input_value("#first_name") == "Sam"
    p.wait_for_timeout(2600)                                                 # the late write, then its burst settles
    assert p.input_value("#first_name") == "Sam"
    assert p.evaluate("window.__later") == []                                # set back again, not reported twice
    assert mark(p, by["First Name"]["id"]) == AMBER


def test_restore_runs_once_more_at_the_cap(page_for):
    p = page_for("resume_parser.html")
    p.evaluate(SLOW_PARSER, False)                                           # the late write changes nothing in the tree
    p.evaluate("""() => { const l = document.getElementById('last_name');
      setTimeout(() => { l.value = 'LATE'; }, 2100); }""")
    by = fields(p)
    fill(p, ("First Name", "Sam"), ("Last Name", "Rivera"))
    p.evaluate(WATCH, [by["Resume/CV"]["id"], 3000])
    p.wait_for_timeout(2400)
    assert p.input_value("#last_name") == "LATE"                             # no change in the tree: not seen yet
    p.wait_for_function("window.__later.length > 0", timeout=2000)        # reported once its read-back is done
    assert p.evaluate("window.__later") == [[{"id": by["Last Name"]["id"], "ok": True}]]
    assert p.input_value("#last_name") == "Rivera"
    assert p.input_value("#first_name") == "Sam"


def test_a_site_that_clears_the_input_still_gets_its_fields_restored(page_for):
    p = page_for("resume_parser.html")
    by = fields(p)
    p.evaluate("() => document.getElementById('resume').addEventListener('change', (e) => { e.target.value = ''; })")
    fill(p, ("First Name", "Sam"))
    out = p.evaluate(ATTACH, [by["Resume/CV"]["id"], 100])
    assert out == {"ok": False, "removed": True, "error": "the site removed the file",
                   "restored": [{"id": by["First Name"]["id"], "ok": True}]}
    assert p.input_value("#first_name") == "Sam" and mark(p, by["Resume/CV"]["id"]) == RED


def test_restore_skips_user_edited(page_for):
    p = page_for("resume_parser.html")
    by = fields(p)
    p.evaluate("__jc.fill.trackUserEdits()")
    fill(p, ("First Name", "Sam"))
    p.fill("#first_name", "Samuel")                                          # the user's own edit
    out = p.evaluate(ATTACH, [by["Resume/CV"]["id"], 100])
    assert out == {"ok": True, "name": "R.pdf", "restored": []} and p.input_value("#first_name") == "PARSED"


# ---- the frame's attach command (content)

ATTACH_CMD = """async ([cmd, chunks, accept]) => {
  if (accept !== undefined) document.getElementById('resume').setAttribute('accept', accept);
  window.__asked = [];
  const get = async (req) => { window.__asked.push(req);
    return { ok: true, name: 'Sam Rivera - Resume.pdf', mime: 'application/pdf', part: req.part, parts: chunks.length, b64: chunks[req.part] }; };
  return __jc.upload.attachCommand(cmd, get, 0, {quietMs: 50});
}"""


def cmd(fid, **extra):
    return {"kind": "attach", "doc": "?", "id": fid, "job_id": 42, "original": False, "restore": True, "snapshot": False,
            "force": False, **extra}


def run_cmd(p, c, chunks=("JVBE", "Rg=="), accept=None):
    c = dict(c)
    if c["doc"] == "?":
        c["doc"] = p.evaluate("__jc.fill.DOC")
    return p.evaluate(ATTACH_CMD, [c, list(chunks)] + ([accept] if accept is not None else []))


def test_attach_command_fetches_attaches_and_restores(page_for):
    p = page_for("resume_parser.html")
    by = fields(p)
    rid = by["Resume/CV"]["id"]
    fill(p, ("First Name", "Sam"))
    out = run_cmd(p, cmd(rid))
    assert out == {"ok": True, "name": "Sam Rivera - Resume.pdf", "restored": [{"id": by["First Name"]["id"], "ok": True}]}
    assert p.evaluate("__asked") == [{"kind": "file", "job_id": 42, "which": "resume", "part": i, "format": "pdf",
                                      "original": False} for i in (0, 1)]
    assert p.evaluate("document.getElementById('resume').files[0].name") == "Sam Rivera - Resume.pdf"
    assert p.input_value("#first_name") == "Sam"
    # docx when the field takes only Word files; the original résumé when asked; a fresh snapshot when asked
    out = run_cmd(p, cmd(rid, original=True, restore=False, snapshot=True), accept=".doc,.docx")
    assert {(a["format"], a["original"]) for a in p.evaluate("__asked")} == {("docx", True)}
    assert out["restored"] == [] and {f["label"]: f["value"] for f in out["fields"]}["First Name"] == "PARSED"
    assert {f["label"]: f["value"] for f in out["fields"]}["Resume/CV"] == "Sam Rivera - Resume.pdf"


def test_attach_command_refusals(page_for):
    p = page_for("resume_parser.html")
    by = fields(p)
    rid = by["Resume/CV"]["id"]
    out = run_cmd(p, cmd(rid, doc="an earlier page"))
    assert out == {"ok": False, "error": "the page changed", "restored": []} and p.evaluate("__asked") == []
    assert run_cmd(p, cmd("0:99"))["error"] == "not found"
    # the user picked a file themselves (a click opens their file dialog): kept, unless they asked in the panel
    p.evaluate("__jc.fill.trackUserEdits()")
    with p.expect_file_chooser() as chooser:
        p.click("#resume")
    chooser.value.set_files(files=[{"name": "mine.pdf", "mimeType": "application/pdf", "buffer": b"%PDF mine"}])
    out = run_cmd(p, cmd(rid))
    assert out["ok"] is False and "your own file" in out["error"] and p.evaluate("__asked") == []
    assert p.evaluate("document.getElementById('resume').files[0].name") == "mine.pdf"
    assert run_cmd(p, cmd(rid, force=True))["ok"] is True
    # never into a cover letter field
    p.evaluate("""() => document.querySelector('label[for=resume]').textContent = 'Cover Letter'""")
    cover = fields(p)["Cover Letter"]["id"]
    out = run_cmd(p, cmd(cover, force=True))
    assert out["ok"] is False and out["error"] == "a cover letter field" and p.evaluate("__asked") == []


@pytest.mark.parametrize("target", ["#resume", "label[for=resume]"])
def test_a_click_without_a_pick_does_not_block_the_attach(page_for, target):
    p = page_for("resume_parser.html")
    rid = fields(p)["Resume/CV"]["id"]
    p.evaluate("__jc.fill.trackUserEdits(); __jc.upload.trackFilePicks()")
    with p.expect_file_chooser():
        p.click(target)                                                      # the dialog opens and is cancelled
    assert p.evaluate("document.getElementById('resume').files.length") == 0
    assert run_cmd(p, cmd(rid))["ok"] is True
    assert run_cmd(p, cmd(rid))["ok"] is True                                # our own file is no reason to stop


def test_a_file_the_user_picks_during_the_fetch_is_never_overwritten(page_for):
    p = page_for("resume_parser.html")
    rid = fields(p)["Resume/CV"]["id"]
    p.evaluate("__jc.fill.trackUserEdits(); __jc.upload.trackFilePicks()")
    c = cmd(rid) | {"doc": p.evaluate("__jc.fill.DOC")}
    p.evaluate("""(c) => { let open; window.__gate = new Promise((r) => { open = r; }); window.__open = open;
      const get = async (req) => { await window.__gate;
        return { ok: true, name: 'Sam Rivera - Resume.pdf', mime: 'application/pdf', part: req.part, parts: 1, version: 'v', b64: 'JVBERg==' }; };
      window.__run = __jc.upload.attachCommand(c, get, 0, {quietMs: 50}); }""", c)
    with p.expect_file_chooser() as chooser:                                 # meanwhile the user picks their own
        p.click("#resume")
    chooser.value.set_files(files=[{"name": "mine.pdf", "mimeType": "application/pdf", "buffer": b"%PDF mine"}])
    p.evaluate("window.__open()")
    out = p.evaluate("window.__run")
    assert out["ok"] is False and "your own file" in out["error"]
    assert p.evaluate("document.getElementById('resume').files[0].name") == "mine.pdf"


def test_outline_command_marks_the_resume_field_red(page_for):
    p = page_for("resume_parser.html")
    rid = fields(p)["Resume/CV"]["id"]
    doc = p.evaluate("__jc.fill.DOC")
    assert p.evaluate("(c) => __jc.upload.outlineCommand(c)", {"kind": "outline", "doc": "other", "id": rid, "color": "red"}) is False
    assert mark(p, rid) is None
    assert p.evaluate("(c) => __jc.upload.outlineCommand(c)", {"kind": "outline", "doc": doc, "id": rid, "color": "red"}) is True
    assert mark(p, rid) == RED


def test_workday_autofill_step_is_detected(page_for):
    p = page_for("workday_autofill.html", WORKDAY)
    assert p.evaluate("__jc.detect.autofillStep(document)") is True
    assert page_for("resume_parser.html").evaluate("__jc.detect.autofillStep(document)") is False
    files = [f for f in fields(p).values() if f["kind"] == "file"]
    assert len(files) == 1                                                   # the hidden input behind "Select files"


# ---- the content script's wiring (the real content.js, a fake `chrome`)

FAKE_CHROME = """(chunks) => { window.__msgs = []; window.__listeners = [];
  window.chrome = { runtime: {
    sendMessage: (m) => { window.__msgs.push(m);
      if (m.kind === 'frame') return Promise.resolve(0);
      if (m.kind === 'file') return Promise.resolve({ ok: true, name: 'Sam Rivera - Resume.pdf', mime: 'application/pdf',
        part: m.part, parts: chunks.length, b64: chunks[m.part] });
      return Promise.resolve(undefined); },
    onMessage: { addListener: (f) => window.__listeners.push(f) } } }; }"""
COMMAND = "([cmd]) => new Promise((reply) => window.__listeners[0](cmd, {}, reply))"


def test_content_script_attaches_through_the_background(browser, dom_bundle):
    url = "https://boards.greenhouse.io/acme/jobs/1/apply"
    ctx = browser.new_context()
    try:
        body = (FIX / "ext" / "resume_parser.html").read_text(encoding="utf-8")
        ctx.route(url, lambda r: r.fulfill(status=200, content_type="text/html", body=body))
        p = ctx.new_page()
        p.goto(url)
        p.evaluate(FAKE_CHROME, ["JVBE", "Rg=="])
        p.add_script_tag(path=str(dom_bundle.parent / "content.js"))
        p.wait_for_function("window.__msgs.some((m) => m.kind === 'form')", timeout=6000)
        sent = next(m for m in p.evaluate("window.__msgs") if m["kind"] == "form")
        assert sent["autofill"] is False
        by = {f["label"]: f for f in sent["fields"]}
        out = p.evaluate(COMMAND, [{"kind": "outline", "doc": sent["doc"], "id": by["Resume/CV"]["id"], "color": "red"}])
        assert out is True and mark(p, by["Resume/CV"]["id"]) == RED
        items = [{"id": by["First Name"]["id"], "action": "fill", "value": "Sam", "source": "profile"},
                 {"id": by["Last Name"]["id"], "action": "fill", "value": "Rivera", "source": "profile"}]
        p.evaluate(COMMAND, [{"kind": "fill", "doc": sent["doc"], "items": items}])
        p.evaluate("""() => document.getElementById('resume').addEventListener('change', () => {   // a late second write
          const s = document.createElement('p'); s.textContent = 'Uploading…'; document.body.append(s);
          setTimeout(() => { document.getElementById('last_name').value = 'LATE'; s.remove(); }, 1800); })""")
        out = p.evaluate(COMMAND, [{"kind": "attach", "doc": sent["doc"], "id": by["Resume/CV"]["id"], "job_id": 42,
                                    "original": False, "restore": True, "snapshot": False, "force": False}])
        assert out == {"ok": True, "name": "Sam Rivera - Resume.pdf",
                       "restored": [{"id": by["First Name"]["id"], "ok": True}]}
        p.wait_for_function("window.__msgs.some((m) => m.kind === 'restored')", timeout=4000)
        later = next(m for m in p.evaluate("window.__msgs") if m["kind"] == "restored")
        assert later == {"kind": "restored", "doc": sent["doc"], "restored": [{"id": by["Last Name"]["id"], "ok": True}]}
        assert p.input_value("#last_name") == "Rivera"
        files = [m for m in p.evaluate("window.__msgs") if m["kind"] == "file"]
        assert [(m["part"], m["job_id"], m["format"]) for m in files] == [(0, 42, "pdf"), (1, 42, "pdf")]
        assert p.evaluate("document.getElementById('resume').files[0].name") == "Sam Rivera - Resume.pdf"
        assert mark(p, by["Resume/CV"]["id"]) == GREEN
    finally:
        ctx.close()


# ---- the background: ordering, restoring, failures, the panel's actions (fake helper and frames)

HARNESS = """(cfg) => {
  const log = {asks: [], sent: [], order: [], fills: []};
  window.__cfg = cfg; window.__log = log;
  const ask = async (type, payload) => {
    log.asks.push([type, payload]); log.order.push(type);
    await (window.__cfg.gates || {})[type];
    let r = (window.__cfg.replies || {})[type];
    if (Array.isArray(r)) r = r.shift();
    if (r === undefined) throw Object.assign(new Error('internal: no reply for ' + type), {code: 'internal'});
    if (r.error) throw Object.assign(new Error(r.code + ': ' + r.error), {code: r.code});
    if (type === 'fill_plan' && r === 'computed') return {items: payload.fields.map((f) => f.kind === 'file'
      ? {id: f.id, action: 'leave'} : {id: f.id, action: 'fill', value: 'v', source: 'profile'})};
    return r;
  };
  let apps;
  const resumes = new __jc.bgResume.Resumes({
    ask,
    send: async (tab, frame, cmd) => { log.sent.push([tab, frame, cmd]); log.order.push(cmd.kind);
      const r = (window.__cfg.frames || {})[cmd.kind]; return typeof r === 'function' ? r(cmd) : r === undefined ? true : r; },
    job: (tab) => apps.job(tab), frames: (tab) => apps.frames(tab), amend: (tab, fn) => apps.amend(tab, fn),
    changed: () => {},
  });
  apps = new __jc.bg.AppSessions({
    ask,
    fill: async (tab, frame, doc, items) => { log.order.push('fill'); log.fills.push([frame, doc, items.map((i) => i.id)]);
      return items.map((i) => i.action === 'fill' ? {id: i.id, state: (window.__cfg.states || {})[i.id] || 'filled'}
        : {id: i.id, state: 'left'}); },
    openerPosting: async () => null, ownPosting: async () => window.__cfg.own || {key: 'url:a'}, changed: () => {},
    autoFill: () => true,
    linked: (tab, job) => resumes.linked(tab, job),
    beforePlan: (tab, job, frames) => resumes.beforePlan(tab, job, frames),
  });
  window.__apps = apps; window.__resumes = resumes;
  window.__view = (tab) => resumes.decorate(tab, apps.view(tab));
  window.__until = async (cond) => { for (let i = 0; !cond(); i++) { if (i > 400) throw new Error('timed out');
    await new Promise((r) => setTimeout(r, 5)); } };
}"""
STARTED = {"job_id": 42, "title": "Backend Developer", "company": "Acme"}
EDITS = [{"block_id": "p2.r0-0", "old": "Backend developer.", "new": "Backend developer, Python.", "reason": "posting",
          "reverted": False},
         {"block_id": "p6.r0-0", "old": "Led the migration.", "new": "Led the data migration.", "reason": "posting",
          "reverted": False}]


def fld(fid, label, kind="text", value="", accept=None):
    f = {"id": fid, "frame": int(fid.split(":")[0]), "kind": kind, "label": label, "required": False, "value": value}
    if accept is not None:
        f["accept"] = accept
    return f


RESUME = fld("0:0", "Resume/CV", "file", accept=".pdf,.doc,.docx")
NAME = fld("0:1", "First Name")


def form(flds, doc="d0", frame=0, **extra):
    return {"kind": "form", "doc": doc, "frame": frame, "url": "https://acme.example.test/apply", "fields": flds,
            "has_password": False, "title": "Backend Developer - Acme", "headings": [], "text": "", "jsonld": [], **extra}


def harness(page_for, replies, frames=None):
    p = page_for("plain_article.html")
    p.evaluate(HARNESS, {"replies": {"start_application": STARTED, "fill_plan": "computed", **replies},
                         "frames": frames or {}})
    return p


def on_form(p, msg, tab=7):
    p.evaluate("([t, m]) => window.__apps.onForm(t, m.frame, m)", [tab, msg])


def status(p, **ev):
    p.evaluate("(ev) => window.__resumes.onStatus(ev)", {"event": "resume_status", "job_id": 42, "changes": 0, **ev})


def sent(p, kind):
    return [c for _, _, c in p.evaluate("window.__log.sent") if c["kind"] == kind]


@pytest.mark.parametrize("flds, want", [
    ([fld("0:0", "Resume/CV", "file"), fld("0:1", "Cover Letter", "file")], "0:0"),
    ([fld("0:0", "Cover letter", "file"), fld("0:1", "Upload your résumé", "file")], "0:1"),
    ([fld("0:0", "Attach", "file", accept=".pdf"), fld("0:1", "CV", "file")], "0:1"),
    ([fld("0:0", "Attach", "file", accept="resume/*"), fld("0:1", "Other", "file")], "0:0"),
    ([fld("0:0", "Curriculum vitae", "file")], "0:0"),
    ([fld("0:0", "Attach", "file"), fld("0:1", "Name")], "0:0"),            # the only file field
    ([fld("0:0", "Cover Letter", "file")], None),                           # never the cover letter field
    ([fld("0:0", "Attach", "file"), fld("0:1", "Portfolio", "file")], None),
    ([fld("0:0", "Resume/CV")], None),                                      # not a file field
    ([fld("0:0", "Your CVs and résumés are safe", "text"), fld("0:1", "Upload", "file")], "0:1"),
    ([fld("0:0", "Resume/CV or Cover Letter", "file")], "0:0"),            # one upload for both: the résumé
    ([fld("0:0", "Resume/CV", "file"), fld("0:1", "Resume or cover letter", "file")], "0:0"),
])
def test_resume_field_detection(page_for, flds, want):
    p = page_for("plain_article.html")
    got = p.evaluate("(f) => __jc.bgResume.resumeFieldOf(f)?.id ?? null", flds)
    assert got == want


def test_a_ready_resume_is_attached_before_the_plan(page_for):
    parsed = [fld("0:0", "Resume/CV", "file", "Sam Rivera - Resume.pdf", ".pdf,.doc,.docx"), fld("0:1", "First Name", value="PARSED")]
    p = harness(page_for, {"resume_diff": {"state": "ready", "changes": 2, "edits": EDITS, "reorders": []}},
                {"attach": {"ok": True, "name": "Sam Rivera - Resume.pdf", "restored": [], "fields": parsed}})
    on_form(p, form([RESUME, NAME]))
    assert p.evaluate("window.__log.order") == ["start_application", "resume_diff", "attach", "fill_plan", "fill"]
    assert sent(p, "attach") == [{"kind": "attach", "doc": "d0", "id": "0:0", "job_id": 42, "original": False,
                                  "restore": False, "snapshot": True, "force": False}]
    plan = next(a for t, a in p.evaluate("window.__log.asks") if t == "fill_plan")
    assert plan["fields"] == parsed                                         # Claude sees what the parser filled
    view = p.evaluate("window.__view(7)")
    assert view["resume"] == {"state": "ready", "changes": 2, "attached": "Sam Rivera - Resume.pdf"}
    # the form changes in the same document (new questions): planned again, never attached again
    on_form(p, form([*parsed, fld("0:2", "Phone")]))
    assert len(sent(p, "attach")) == 1 and p.evaluate("window.__log.order").count("fill_plan") == 2


def test_a_resume_field_already_holding_a_file_is_left_alone(page_for):
    p = harness(page_for, {"resume_diff": {"state": "ready", "changes": 2, "edits": EDITS, "reorders": []}})
    on_form(p, form([fld("0:0", "Resume/CV", "file", "mine.pdf"), NAME]))
    assert p.evaluate("window.__log.order") == ["start_application", "resume_diff", "fill_plan", "fill"]


def test_not_ready_fills_now_then_attaches_and_restores(page_for):
    p = harness(page_for, {"resume_diff": {"state": "running", "changes": 0, "edits": [], "reorders": []}},
                {"attach": {"ok": True, "name": "Sam Rivera - Resume.pdf", "restored": [{"id": "0:1", "ok": True}]}})
    on_form(p, form([RESUME, NAME]))
    assert p.evaluate("window.__log.order") == ["start_application", "resume_diff", "outline", "fill_plan", "fill"]
    assert sent(p, "outline") == [{"kind": "outline", "doc": "d0", "id": "0:0", "color": "red"}]
    view = p.evaluate("window.__view(7)")
    assert view["resume"] == {"state": "running", "changes": 0} and view["counts"] == {"filled": 1, "amber": 0, "red": 0}
    status(p, job_id=99, state="ready", changes=1)                         # another job's résumé
    assert sent(p, "attach") == []
    status(p, state="ready", changes=1)
    p.evaluate("window.__until(() => window.__view(7).resume.attached)")
    assert sent(p, "attach") == [{"kind": "attach", "doc": "d0", "id": "0:0", "job_id": 42, "original": False,
                                  "restore": True, "snapshot": False, "force": False}]
    view = p.evaluate("window.__view(7)")
    assert view["amber"] == [{"id": "0:1", "frame": 0, "label": "First Name", "reason": RESTORED}]
    assert view["counts"] == {"filled": 0, "amber": 1, "red": 0}
    assert view["resume"] == {"state": "ready", "changes": 1, "attached": "Sam Rivera - Resume.pdf"}


def test_ready_attaches_to_the_resume_field_of_the_current_document(page_for):
    p = harness(page_for, {"resume_diff": {"state": "running", "changes": 0, "edits": [], "reorders": []}},
                {"attach": {"ok": True, "name": "R.pdf", "restored": []}})
    on_form(p, form([RESUME, NAME]))
    p.evaluate("window.__apps.dropFrames(7)")                              # the next page of the form
    on_form(p, form([fld("0:0", "Phone"), fld("0:1", "Resume", "file")], doc="d1"))
    status(p, state="ready", changes=1)
    p.evaluate("window.__until(() => window.__view(7).resume.attached)")
    assert [(c["doc"], c["id"]) for c in sent(p, "attach")] == [("d1", "0:1")]
    # a failed attach is shown
    p.evaluate("window.__cfg.frames.attach = {ok: false, error: 'not found', restored: []}")
    status(p, state="ready", changes=1)
    p.evaluate("window.__until(() => window.__view(7).resume.attachError)")
    assert p.evaluate("window.__view(7).resume.attachError") == "not found"


def test_a_failure_is_shown_with_retry_and_the_original(page_for):
    p = harness(page_for, {"resume_diff": {"state": "running", "changes": 0, "edits": [], "reorders": []},
                           "prepare": {"state": "running"}},
                {"attach": {"ok": True, "name": "Sam Rivera - Resume.pdf", "restored": []}})
    on_form(p, form([RESUME, NAME]))
    status(p, state="failed", error="couldn't keep the page count; using your original résumé is safest", code="page_count")
    assert p.evaluate("window.__view(7).resume") == {
        "state": "failed", "changes": 0, "code": "page_count",
        "error": "couldn't keep the page count; using your original résumé is safest"}
    p.evaluate("window.__resumes.retry(7)")
    assert p.evaluate("window.__log.asks.at(-1)") == ["prepare", {"job_id": 42}]
    assert p.evaluate("window.__view(7).resume.state") == "running"
    p.evaluate("window.__resumes.useOriginal(7)")
    assert sent(p, "attach") == [{"kind": "attach", "doc": "d0", "id": "0:0", "job_id": 42, "original": True,
                                  "restore": True, "snapshot": False, "force": True}]
    assert p.evaluate("window.__view(7).resume.attached") == "Sam Rivera - Resume.pdf"
    assert p.evaluate("window.__view(7).resume.original") is True
    status(p, state="failed", error="Claude usage limit reached", code="usage_limit", reset_at="2026-12-02T15:00:00+00:00")
    assert p.evaluate("window.__view(7).resume.reset_at") == "2026-12-02T15:00:00+00:00"


def test_compare_and_revert(page_for):
    reverted = [EDITS[0], {**EDITS[1], "reverted": True}]
    p = harness(page_for, {"resume_diff": [{"state": "ready", "changes": 2, "edits": EDITS, "reorders": []},
                                           {"state": "ready", "changes": 2, "edits": EDITS, "reorders": []}],
                           "resume_revert": [{"error": "Undoing this change would change the page count; undo a longer change first",
                                              "code": "bad_request"},
                                             {"state": "ready", "changes": 1, "edits": reverted, "pages": 1}]},
                {"attach": {"ok": True, "name": "R.pdf", "restored": [], "fields": [RESUME, NAME]}})
    on_form(p, form([RESUME, NAME]))
    assert "edits" not in p.evaluate("window.__view(7).resume")             # only once the panel asks
    p.evaluate("window.__resumes.compare(7)")
    assert p.evaluate("window.__view(7).resume.edits") == EDITS
    p.evaluate("window.__resumes.revert(7, 'p6.r0-0')")
    assert p.evaluate("window.__log.asks.at(-1)") == ["resume_revert", {"job_id": 42, "block_id": "p6.r0-0"}]
    assert p.evaluate("window.__view(7).resume.revertError") == {
        "block_id": "p6.r0-0", "message": "Undoing this change would change the page count; undo a longer change first"}
    p.evaluate("window.__resumes.revert(7, 'p6.r0-0')")
    r = p.evaluate("window.__view(7).resume")
    assert r["edits"] == reverted and r["changes"] == 1 and "revertError" not in r and "reverting" not in r
    # the helper's ready event for the revert re-attaches the new PDF
    status(p, state="ready", changes=1)
    p.evaluate("window.__until(() => window.__log.sent.filter(([, , c]) => c.kind === 'attach').length === 2)")
    assert sent(p, "attach")[-1]["restore"] is True


def test_file_parts_go_to_the_helper_for_the_tabs_job(page_for):
    part = {"name": "Sam Rivera - Resume.pdf", "mime": "application/pdf", "part": 0, "parts": 1, "b64": "JVBERg=="}
    p = harness(page_for, {"resume_diff": {"state": "running", "changes": 0, "edits": [], "reorders": []},
                           "file": [part, {"error": "the tailored résumé isn't ready", "code": "bad_request"}]})
    on_form(p, form([RESUME, NAME]))
    req = {"kind": "file", "job_id": 42, "which": "resume", "part": 0, "format": "pdf", "original": False}
    assert p.evaluate("(m) => window.__resumes.file(7, m)", req) == {"ok": True, **part}
    assert p.evaluate("window.__log.asks.at(-1)") == ["file", {k: v for k, v in req.items() if k != "kind"}]
    assert p.evaluate("(m) => window.__resumes.file(7, m)", req) == {"ok": False, "error": "the tailored résumé isn't ready"}
    n = len(p.evaluate("window.__log.asks"))
    assert p.evaluate("(m) => window.__resumes.file(7, m)", req | {"job_id": 5})["ok"] is False   # not this tab's job
    assert p.evaluate("(m) => window.__resumes.file(8, m)", req)["ok"] is False                 # a tab with no job
    assert len(p.evaluate("window.__log.asks")) == n


def test_a_relinked_tab_gets_the_new_jobs_file_in_the_same_document(page_for):
    with_file = [fld("0:0", "Resume/CV", "file", "Sam Rivera - Resume.pdf", ".pdf,.doc,.docx"), NAME]
    ready = {"state": "ready", "changes": 1, "edits": [], "reorders": []}
    p = harness(page_for, {"resume_diff": [ready, ready]}, {"attach": {"ok": True, "name": "Sam Rivera - Resume.pdf",
                                                                     "restored": [], "fields": with_file}})
    on_form(p, form([RESUME, NAME]))
    assert [c["job_id"] for c in sent(p, "attach")] == [42]
    p.evaluate("""() => { window.__cfg.own = {key: 'url:b'};
      window.__cfg.replies.start_application = {job_id: 43, title: 'Platform Engineer', company: 'Acme'}; }""")
    p.evaluate("window.__apps.relink(7)")                                   # another posting in the tab, same form
    p.evaluate("window.__until(() => window.__log.order.filter((t) => t === 'fill').length === 2)")
    assert [c["job_id"] for c in sent(p, "attach")] == [42, 43]             # its file replaces the last job's
    on_form(p, form([*with_file, fld("0:2", "Phone")]))                     # and only once
    assert len(sent(p, "attach")) == 2


def test_after_a_relink_the_last_jobs_resume_in_the_field_is_told_and_never_recorded_as_this_jobs(page_for):
    with_file = [fld("0:0", "Resume/CV", "file", "Sam Rivera - Resume.pdf", ".pdf,.doc,.docx"), NAME]
    ready, running = {"state": "ready", "changes": 1, "edits": [], "reorders": []}, {"state": "running", "changes": 0}
    p = harness(page_for, {"resume_diff": [ready, running]}, {"attach": {"ok": True, "name": "Sam Rivera - Resume.pdf",
                                                                       "restored": [], "fields": with_file}})
    on_form(p, form([RESUME, NAME]))
    assert p.evaluate("window.__view(7).resume.attached") == "Sam Rivera - Resume.pdf"
    assert p.evaluate("window.__resumes.used(7, 42)") == "tailored"
    p.evaluate("""() => { window.__cfg.own = {key: 'url:b'};
      window.__cfg.replies.start_application = {job_id: 43, title: 'Platform Engineer', company: 'Acme'}; }""")
    p.evaluate("window.__apps.relink(7)")                                   # another posting; its résumé is not ready
    p.evaluate("window.__until(() => window.__log.order.filter((t) => t === 'fill').length === 2)")
    assert p.evaluate("window.__view(7).resume") == {"state": "running", "changes": 0, "otherJob": True}
    assert p.evaluate("window.__resumes.used(7, 43)") is None                # what went out is not job 43's résumé
    assert sent(p, "outline")[-1] == {"kind": "outline", "doc": "d0", "id": "0:0", "color": "red"}
    status(p, job_id=43, state="ready", changes=2)                          # its own is ready: it replaces the last one
    p.evaluate("window.__until(() => window.__view(7).resume.attached)")
    assert p.evaluate("window.__view(7).resume") == {"state": "ready", "changes": 2, "attached": "Sam Rivera - Resume.pdf"}
    assert p.evaluate("window.__resumes.used(7, 43)") == "tailored"


def test_without_a_resume_field_the_resume_line_still_shows(page_for):
    p = harness(page_for, {"resume_diff": {"state": "ready", "changes": 2, "edits": EDITS, "reorders": []}})
    on_form(p, form([NAME]))
    assert p.evaluate("window.__log.order") == ["start_application", "resume_diff", "fill_plan", "fill"]
    assert p.evaluate("window.__view(7).resume") == {"state": "ready", "changes": 2}
    p.evaluate("window.__resumes.useOriginal(7)")
    assert sent(p, "attach") == []
    assert p.evaluate("window.__view(7).resume.attachError") == "no résumé field found on this page"


def test_a_field_holding_a_file_is_not_outlined_while_waiting(page_for):
    p = harness(page_for, {"resume_diff": {"state": "running", "changes": 0, "edits": [], "reorders": []}})
    on_form(p, form([fld("0:0", "Resume/CV", "file", "mine.pdf"), NAME]))
    assert p.evaluate("window.__log.order") == ["start_application", "resume_diff", "fill_plan", "fill"]


def test_later_restores_turn_amber_and_keep_the_reason(page_for):
    p = harness(page_for, {"resume_diff": {"state": "running", "changes": 0, "edits": [], "reorders": []},
                           "fill_plan": {"items": [{"id": "0:1", "action": "fill", "value": "Sam", "source": "inferred",
                                                    "reason": "from your email"},
                                                   {"id": "0:2", "action": "fill", "value": "Rivera", "source": "profile"}]}})
    on_form(p, form([RESUME, NAME, fld("0:2", "Last Name")]))
    later = {"kind": "restored", "doc": "d0", "restored": [{"id": "0:1", "ok": True}, {"id": "0:2", "ok": True}]}
    p.evaluate("(m) => window.__resumes.restored(7, 0, m)", later | {"doc": "an earlier page"})   # another document
    assert p.evaluate("window.__view(7).amber") == [{"id": "0:1", "frame": 0, "label": "First Name", "reason": "from your email"}]
    p.evaluate("(m) => window.__resumes.restored(7, 0, m)", later)
    view = p.evaluate("window.__view(7)")
    assert view["amber"] == [{"id": "0:1", "frame": 0, "label": "First Name", "reason": f"from your email; {RESTORED}"},
                             {"id": "0:2", "frame": 0, "label": "Last Name", "reason": RESTORED}]
    assert view["counts"] == {"filled": 0, "amber": 2, "red": 0}
    p.evaluate("(m) => window.__resumes.restored(7, 0, m)", later)                               # the same again
    assert p.evaluate("window.__view(7).amber") == view["amber"]


def test_a_site_that_removed_the_file_is_not_attached_again(page_for):
    p = harness(page_for, {"resume_diff": {"state": "ready", "changes": 1, "edits": [], "reorders": []}},
                {"attach": {"ok": False, "removed": True, "error": "the site removed the file", "restored": [],
                            "fields": [RESUME, NAME]}})
    on_form(p, form([RESUME, NAME]))
    assert len(sent(p, "attach")) == 1
    assert p.evaluate("window.__view(7).resume") == {"state": "ready", "changes": 1, "removed": True}
    on_form(p, form([RESUME, NAME, fld("0:2", "Phone")]))                  # the next plan in this document
    assert len(sent(p, "attach")) == 1
    p.evaluate("window.__cfg.frames.attach = {ok: true, name: 'Sam Rivera - Resume.pdf', restored: []}")
    p.evaluate("window.__resumes.useOriginal(7)")                           # the user can still ask for one
    assert "removed" not in p.evaluate("window.__view(7).resume")


def test_workday_autofill_step_says_to_wait(page_for):
    p = harness(page_for, {"resume_diff": {"state": "running", "changes": 0, "edits": [], "reorders": []}})
    on_form(p, form([fld("0:0", "Select files", "file")], autofill=True))
    assert p.evaluate("window.__view(7).resume") == {"state": "running", "changes": 0, "autofillStep": True}


# ---- the real background script (fake helper, frames and panel)

FAKE_BACKGROUND_CHROME = """(replies) => {
  const on = (name) => ({ addListener: (f) => { (window.__on[name] ||= []).push(f); } });
  const helper = [];
  window.__on = {}; window.__posted = []; window.__toFrames = []; window.__pushes = [];
  window.__helperSays = (m) => helper.forEach((f) => f(m));
  const answer = (m) => { const r = replies[m.type] ?? (m.type === 'site_settings' ? {settings: {}} : undefined); if (r === undefined) return;
    const result = m.type === 'fill_plan' ? {items: m.fields.map((f) => ({id: f.id, action: f.kind === 'file' ? 'leave' : 'fill', value: 'v', source: 'profile'}))} : r;
    setTimeout(() => helper.forEach((f) => f({id: m.id, ok: true, result})), 0); };
  window.chrome = {
    runtime: { onMessage: on('message'), onConnect: on('connect'), lastError: undefined, id: 'jcext',
      getURL: (path) => 'chrome-extension://jcext/' + path,
      connectNative: () => ({ postMessage: (m) => { window.__posted.push(m); answer(m); },
        onMessage: { addListener: (f) => helper.push(f) }, onDisconnect: on('nativeDisconnect') }) },
    sidePanel: { setPanelBehavior: () => Promise.resolve() },
    action: { setBadgeText: () => Promise.resolve() },
    windows: { onFocusChanged: on('focus') },
    webNavigation: { onCommitted: on('committed') },
    tabs: { onActivated: on('activated'), onCreated: on('created'), onRemoved: on('removed'), onUpdated: on('updated'),
      query: async () => [{ id: 7, windowId: 1, active: true }],
      sendMessage: async (tabId, cmd, opts) => { window.__toFrames.push([tabId, opts.frameId, cmd]);
        if (cmd.kind === 'fill') return cmd.items.map((i) => ({id: i.id, state: 'filled'}));
        if (cmd.kind === 'attach') return {ok: true, name: 'Sam Rivera - Resume.pdf', restored: []};
        return true; } },
  };
}"""
PANEL = """() => { const port = { name: 'panel', sender: { id: 'jcext', url: 'chrome-extension://jcext/panel.html' },
    postMessage: (m) => window.__pushes.push(m),
    onMessage: { addListener: (f) => { window.__panelSays = f; } }, onDisconnect: { addListener: () => {} } };
  window.__on.connect.forEach((f) => f(port)); window.__panelSays({kind: 'hello', windowId: 1}); }"""
SAY = "([m, frameId]) => new Promise((reply) => { const r = window.__on.message[0](m, {tab: {id: 7, url: m.url}, frameId}, reply); if (r !== true) setTimeout(() => reply(null), 50); })"


def test_background_wiring_for_the_resume(page_for, dom_bundle):
    url = "https://boards.greenhouse.io/acme/jobs/1"
    replies = {"ping": {}, "start_application": STARTED, "fill_plan": "computed", "prepare": {"state": "running"},
               "resume_diff": {"state": "running", "changes": 0, "edits": EDITS, "reorders": []},
               "resume_revert": {"state": "ready", "changes": 1, "edits": EDITS, "pages": 1},
               "digest": {"key": "url:acme/1", "cached": False, "found": True, "digest": {"title": "Backend Developer"}},
               "file": {"name": "Sam Rivera - Resume.pdf", "mime": "application/pdf", "part": 0, "parts": 1, "b64": "JVBERg=="}}
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, replies)
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(PANEL)
    p.evaluate(SAY, [{"kind": "page", "url": url, "text": "Backend Developer at Acme", "jsonld": [], "hint": None}, 0])
    p.evaluate(SAY, [form([fld("3:0", "Resume/CV", "file"), fld("3:1", "First Name")], doc="dX", frame=3) | {"url": url}, 3])
    p.wait_for_function("window.__toFrames.some(([, , c]) => c.kind === 'fill')")
    assert [c["kind"] for _, _, c in p.evaluate("window.__toFrames")] == ["outline", "fill"]
    assert [m["type"] for m in p.evaluate("window.__posted")][-2:] == ["resume_diff", "fill_plan"]
    p.wait_for_function("window.__pushes.at(-1).app && window.__pushes.at(-1).app.resume")
    assert p.evaluate("window.__pushes.at(-1).app.resume.state") == "running"
    # the helper says the tailored résumé is ready: it goes to the frame holding the field, in its document
    p.evaluate("""() => window.__helperSays({event: 'resume_status', job_id: 42, state: 'ready', changes: 2})""")
    p.wait_for_function("window.__toFrames.some(([, , c]) => c.kind === 'attach')")
    tab, frame, c = next(x for x in p.evaluate("window.__toFrames") if x[2]["kind"] == "attach")
    assert (tab, frame, c["doc"], c["id"], c["job_id"], c["restore"]) == (7, 3, "dX", "3:0", 42, True)
    assert any(m.get("event") == "resume_status" for m in p.evaluate("window.__pushes"))   # the panel hears it too
    p.wait_for_function("window.__pushes.at(-1).app.resume.attached === 'Sam Rivera - Resume.pdf'")
    # a field put back later, after a slow parser, turns amber in the panel
    p.evaluate(SAY, [{"kind": "restored", "doc": "dX", "restored": [{"id": "3:1", "ok": True}]}, 3])
    p.wait_for_function("window.__pushes.at(-1).app.amber.length === 1")
    assert p.evaluate("window.__pushes.at(-1).app.amber[0]") == {"id": "3:1", "frame": 3, "label": "First Name",
                                                                  "reason": RESTORED}
    # the frame fetches the file's parts through the background
    req = {"kind": "file", "job_id": 42, "which": "resume", "part": 0, "format": "pdf", "original": False}
    assert p.evaluate(SAY, [req, 3]) == {"ok": True, **replies["file"]}
    assert p.evaluate("window.__posted.at(-1)") | {"id": 0} == {**{k: v for k, v in req.items() if k != "kind"},
                                                                 "type": "file", "id": 0}
    # the panel's résumé actions
    for cmd_, typ in [({"kind": "resume_compare", "tabId": 7}, "resume_diff"),
                      ({"kind": "resume_revert", "tabId": 7, "block_id": "p6.r0-0"}, "resume_revert"),
                      ({"kind": "resume_retry", "tabId": 7}, "prepare")]:
        p.evaluate("(m) => window.__panelSays(m)", cmd_)
        p.wait_for_function("(t) => window.__posted.at(-1).type === t", arg=typ)
        assert p.evaluate("window.__posted.at(-1).job_id") == 42
    n = len([x for x in p.evaluate("window.__toFrames") if x[2]["kind"] == "attach"])
    p.evaluate("(m) => window.__panelSays(m)", {"kind": "resume_original", "tabId": 7})
    p.wait_for_function("(n) => window.__toFrames.filter(([, , c]) => c.kind === 'attach').length > n", arg=n)
    assert p.evaluate("window.__toFrames.at(-1)[2].original") is True


# ---- the panel's résumé line and compare view

SECTION = """([r, open]) => { window.__said = [];
  if (open) __jc.panelResume.setOpen(42, true);
  const box = __jc.panelResume.resumeSection(r, 7, 42, (m) => window.__said.push(m));
  document.body.replaceChildren(box || document.createTextNode('none'));
  return document.body.innerText; }"""


def section(p, r, open=False):
    return p.evaluate(SECTION, [r, open])


def said(p):
    return p.evaluate("window.__said")


def test_panel_resume_line_and_compare(page_for):
    p = page_for("plain_article.html")
    text = section(p, {"state": "ready", "changes": 2, "attached": "Sam Rivera - Resume.pdf"})
    assert "Résumé: 2 changes" in text and "Attached Sam Rivera - Resume.pdf" in text
    p.get_by_role("button", name="compare").click()
    assert said(p) == [{"kind": "resume_compare", "tabId": 7}]
    edits = [EDITS[0] | {"new": "<b>Backend</b> developer, Python."}, EDITS[1] | {"reverted": True}]
    text = section(p, {"state": "ready", "changes": 1, "edits": edits,
                       "revertError": {"block_id": "p2.r0-0", "message": "Undoing this change would change the page count"}},
                   open=True)
    assert "Backend developer." in text and "<b>Backend</b> developer, Python." in text and p.locator("b").count() == 0
    assert "posting" in text and "Undoing this change would change the page count" in text
    assert p.locator("li.reverted").count() == 1 and "(reverted)" in p.locator("li.reverted").inner_text()
    reverts = p.get_by_role("button", name="Revert")
    assert reverts.count() == 1                                             # none for a reverted edit
    reverts.click()
    assert said(p) == [{"kind": "resume_revert", "tabId": 7, "block_id": "p2.r0-0"}]
    p.get_by_role("button", name="hide").click()
    assert p.locator("li").count() == 0
    # a revert in flight disables the buttons
    section(p, {"state": "ready", "changes": 2, "edits": EDITS, "reverting": "p2.r0-0"}, open=True)
    assert all(b.is_disabled() for b in p.get_by_role("button", name="Revert").all())


@pytest.mark.parametrize("r, shows, buttons", [
    ({"state": "running", "changes": 0}, "Tailored résumé in progress…", []),
    ({"state": "running", "changes": 0, "autofillStep": True}, "Wait for the tailored résumé before continuing", []),
    ({"state": "failed", "changes": 0, "code": "page_count", "error": "couldn't keep the page count"},
     "couldn't keep the page count", ["Retry", "Use original résumé"]),
    ({"state": "failed", "changes": 0, "code": "claude_error", "error": "tailor: bad reply"}, "tailor: bad reply",
     ["Retry", "Use original résumé"]),
    ({"state": "failed", "changes": 0, "code": "usage_limit", "error": "Claude usage limit reached",
      "reset_at": "2026-12-02T15:00:00+00:00"}, "resets 2026-12-02T15:00:00+00:00", ["Retry", "Use original résumé"]),
    ({"state": "failed", "changes": 0, "code": "stale_map", "error": "run `jf resume-map` to confirm"},
     "run jf resume-map", ["Retry", "Use original résumé"]),
    ({"state": "interrupted", "changes": 0}, "Tailoring stopped before it finished", ["Retry", "Use original résumé"]),
    ({"state": "ready", "changes": 0, "attachError": "not found"}, "Couldn't attach it: not found", ["Use original résumé"]),
    ({"state": "ready", "changes": 1, "attached": "Sam Rivera - Resume.pdf", "original": True},
     "Attached your original résumé", []),
    ({"state": "ready", "changes": 1, "removed": True}, "This site removed the file; attach it yourself",
     ["Use original résumé"]),
    ({"state": "running", "changes": 0}, "Tailored résumé in progress…", ["Use original résumé"]),
    ({"state": "running", "changes": 0, "otherJob": True}, "The résumé field holds the résumé tailored for another job",
     ["Use original résumé"]),
])
def test_panel_resume_states(page_for, r, shows, buttons):
    p = page_for("plain_article.html")
    assert shows in section(p, r)
    failed = r["state"] in ("failed", "interrupted")
    assert p.get_by_role("button", name="Retry").count() == (1 if failed else 0)   # Retry only after a failure
    assert p.get_by_role("button", name="Use original résumé").count() == 1        # always there to choose
    for name in buttons:
        p.get_by_role("button", name=name).click()
    kinds = {"Retry": "resume_retry", "Use original résumé": "resume_original"}
    assert said(p) == [{"kind": kinds[b], "tabId": 7} for b in buttons]


def test_panel_shows_nothing_before_tailoring(page_for):
    p = page_for("plain_article.html")
    assert section(p, {"state": "none", "changes": 0}) == "none"
