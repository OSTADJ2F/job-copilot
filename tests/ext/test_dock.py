"""The Documents dock (Task 20): the three files in every view and state, to drag, download, find on disk or attach;
and background/documents.ts, which picks the job whose documents it shows."""
import pytest

DROP = """() => { const t = document.createElement('div'); t.id = 'drop'; t.style.cssText = 'height:80px';
  t.addEventListener('dragover', (e) => e.preventDefault());
  t.addEventListener('drop', (e) => { e.preventDefault(); const f = e.dataTransfer.files[0];
    window.__dropped = f && {name: f.name, type: f.type, size: f.size}; });
  document.body.prepend(t); }"""


# Playwright's drag (Chromium's intercepted drag data) keeps strings and files from disk, not a File made by script,
# so a drag is played here with one DataTransfer: what the tile's dragstart puts in is what the drop gets. Dropping
# on a real page is the spike's and the hand check's.
DRAG = """(name) => { const dt = new DataTransfer();
  const src = document.querySelector(`[role=group][aria-label='${name}']`), t = document.getElementById('drop');
  src.dispatchEvent(new DragEvent('dragstart', {bubbles: true, cancelable: true, dataTransfer: dt}));
  for (const type of ['dragenter', 'dragover', 'drop']) t.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: dt}));
  return {types: [...dt.types], effect: dt.effectAllowed, url: dt.getData('DownloadURL')}; }"""


def sent(p, kind=None):
    return [m for m in p.evaluate("window.__sent") if kind is None or m["kind"] == kind]


def tile(p, name):
    return p.get_by_role("group", name=name, exact=True)


def warm(p, name):
    p.wait_for_function("(n) => document.querySelector(`[role=group][aria-label='${n}']`)?.draggable === true", arg=name)


def test_dock_is_in_every_view_and_state(panel_page):                        # G10
    for state in ["empty", "linked_manual", "paused", "site_off", "disconnected", "docs_all_ready"]:
        p = panel_page(state)
        for tab in ["Page", "Jobs", "Answers", "Settings"]:
            p.get_by_role("tab", name=tab).click()
            assert p.get_by_role("region", name="Documents").is_visible(), (state, tab)


def test_drag_carries_a_pdf_file(panel_page):                                # G10
    p = panel_page("docs_all_ready")
    p.evaluate(DROP)
    warm(p, "Tailored résumé")
    assert p.locator("[role=group][aria-label='Tailored résumé']").get_attribute("draggable") == "true"
    dt = p.evaluate(DRAG, "Tailored résumé")
    assert p.evaluate("window.__dropped") == {"name": "Sam Rivera - Resume.pdf", "type": "application/pdf", "size": 1234}
    assert "Files" in dt["types"] and "text/plain" in dt["types"]   # (effectAllowed holds only in a real drag)
    assert dt["url"].startswith("application/pdf:Sam Rivera - Resume.pdf:blob:")       # for a drop on the desktop


def test_copy_path_and_reveal(panel_page):
    p = panel_page("docs_all_ready")
    p.evaluate("() => { window.__copied = []; navigator.clipboard.writeText = async (t) => { window.__copied.push(t); }; }")
    tile(p, "Résumé").get_by_role("button", name="Copy the path of résumé").click()
    assert p.evaluate("window.__copied") == ["C:/Users/sam/JOB/data/upload/Base/Sam Rivera - Resume.pdf"]
    p.wait_for_selector("text=Path copied")
    tile(p, "Résumé").get_by_role("button", name="Show résumé in its folder").click()
    tile(p, "Cover letter").get_by_role("button", name="Show cover letter in its folder").click()
    assert sent(p, "doc_reveal") == [{"kind": "doc_reveal", "which": "base"},
                                     {"kind": "doc_reveal", "which": "cover", "job_id": 3}]


def test_download_uses_upload_name(panel_page):
    p = panel_page("docs_all_ready")
    warm(p, "Cover letter")
    with p.expect_download() as d:
        tile(p, "Cover letter").get_by_role("button", name="Download cover letter").click()
    assert d.value.suggested_filename == "Sam Rivera - Cover Letter.pdf"
    with p.expect_download() as d:                                       # the .docx of a résumé, from its menu
        tile(p, "Tailored résumé").get_by_role("button", name="More for tailored résumé").click()
        p.get_by_role("menuitem", name="Get .docx instead").click()
    assert d.value.suggested_filename == "Sam Rivera - Resume.docx"
    assert any(m["kind"] == "doc_file" and m["format"] == "docx" and m["which"] == "tailored" for m in sent(p))


def test_attach_only_with_a_file_field(panel_page):
    p = panel_page("docs_all_ready")
    assert p.get_by_role("button", name="Attach").count() == 0
    p.evaluate("""() => { const s = structuredClone(window.__states.docs_all_ready);
      s.docs.tailored.attach = true; s.docs.base.attach = true; window.__push(s); }""")
    tile(p, "Tailored résumé").get_by_role("button", name="Attach").click()
    assert sent(p, "doc_attach") == [{"kind": "doc_attach", "tabId": 7, "which": "tailored"}]
    assert tile(p, "Cover letter").get_by_role("button", name="Attach").count() == 0
    p.evaluate("""() => { const s = structuredClone(window.__states.docs_all_ready);
      s.docs.tailored.inForm = true; window.__push(s); }""")
    p.wait_for_selector("text=In the form ✓")


def test_empty_tiles_offer_the_next_step(panel_page):
    p = panel_page("docs_base_only")
    tile(p, "Tailored résumé").get_by_role("button", name="Tailor now").click()
    tile(p, "Cover letter").get_by_role("button", name="Write one").click()
    assert [m["kind"] for m in sent(p) if m["kind"] in ("resume_retry", "cover_write")] == ["resume_retry", "cover_write"]
    assert sent(p, "resume_retry")[0]["tabId"] == 7
    q = panel_page("docs_tailoring")
    assert "Tailoring…" in tile(q, "Tailored résumé").inner_text()
    f = panel_page("docs_failed")
    assert "usage limit" in tile(f, "Tailored résumé").inner_text()
    tile(f, "Tailored résumé").get_by_role("button", name="Retry").click()
    assert sent(f, "resume_retry") == [{"kind": "resume_retry", "tabId": 7}]


def test_no_job_keeps_base_usable(panel_page):
    p = panel_page("docs_no_job")
    warm(p, "Résumé")
    for name in ("Tailored résumé", "Cover letter"):
        assert tile(p, name).get_by_role("button", name="Pick a job").count() == 1
    tile(p, "Cover letter").get_by_role("button", name="Pick a job").click()
    p.wait_for_function("window.__sent.some((m) => m.kind === 'jobs_load')")
    rid = sent(p, "jobs_load")[0]["rid"]
    p.evaluate("""(rid) => window.__push({kind: 'reply', rid, ok: true, result: {jobs: [
      {id: 4, key: 'k4', company: 'Globex', title: 'Platform Engineer', status: 'saved', applied_at: null, url: null}]}})""", rid)
    p.get_by_role("button", name="Globex — Platform Engineer").click()
    assert sent(p, "docs_load")[-1] == {"kind": "docs_load", "pin": 4}


def test_warm_files_survive_disconnect(panel_page):                          # Review Focus 4
    p = panel_page("docs_all_ready")
    warm(p, "Tailored résumé")
    p.evaluate("window.__push({state: null, connected: false})")
    p.wait_for_selector("text=Helper not connected")
    p.evaluate(DROP)
    p.evaluate(DRAG, "Tailored résumé")
    assert p.evaluate("window.__dropped")["name"] == "Sam Rivera - Resume.pdf"


def test_new_version_reloads_the_file(panel_page):
    p = panel_page("docs_all_ready")
    warm(p, "Tailored résumé")
    before = len([m for m in sent(p, "doc_file") if m["which"] == "tailored"])
    p.evaluate("""() => { const s = structuredClone(window.__states.docs_all_ready);
      s.docs.tailored.version = '201-1234'; window.__push(s); }""")
    p.wait_for_function("(n) => window.__sent.filter((m) => m.kind === 'doc_file' && m.which === 'tailored').length > n",
                        arg=before)
    p.evaluate("window.__push(structuredClone(window.__states.docs_all_ready))")       # back: cached? no, replaced
    assert all(m.get("job_id") == 3 for m in sent(p, "doc_file") if m["which"] != "base")


# ---- background/documents.ts

DOCS = """(() => {
  window.__asked = [];
  window.__jobs = {};
  window.__kept = undefined;
  window.__d = new __jc.bgDocs.Documents({
    ask: async (type, payload) => { __asked.push([type, payload]);
      if (type !== 'documents') return {};
      const j = payload.job_id;
      return {folder: 'C:/up', base: {state: 'ready', name: 'B.pdf', path: 'C:/up/Base/B.pdf', version: '1-1', bytes: 1},
        tailored: j === undefined ? {state: 'none'} : {state: 'ready', name: 'T.pdf', path: 'C:/up/J/T.pdf', version: `${j}-1`, bytes: 2},
        cover: {state: 'none'}}; },
    job: (tabId) => __jobs[tabId],
    changed: () => {},
    lastJob: {get: async () => window.__kept, set: async (id) => { window.__kept = id; }},
  });
})()"""


def test_documents_view_picks_tab_job_then_pinned_then_last(page_for):
    p = page_for("plain_article.html")
    p.evaluate(DOCS)
    view = lambda tab: p.evaluate("(t) => __d.view(t === null ? undefined : t)", tab)   # noqa: E731
    v = view(None)
    assert v["base"]["state"] == "unknown" and "jobId" not in v                       # asked for meanwhile
    p.wait_for_function("__asked.length >= 1")
    v = view(None)
    assert v["base"]["state"] == "ready" and v["tailored"] == {"state": "none"}
    p.evaluate("__jobs[1] = {job_id: 5, key: 'k5', title: 'Dev', company: 'Acme'}")
    v = view(1)
    assert (v["jobId"], v["own"], v["title"], v["tailored"]["state"]) == (5, True, "Dev", "unknown")
    p.wait_for_function("__asked.some(([t, a]) => a.job_id === 5)")
    p.wait_for_function("__d.view(1).tailored.state === 'ready'")
    assert p.evaluate("window.__kept") == 5                                              # the last job, kept
    p.evaluate("__d.pin(9)")
    p.wait_for_function("__d.view(2).tailored.state === 'ready'")
    v = view(2)                                                                          # a tab without a job: the pinned one
    assert (v["jobId"], v["own"], v["pinned"]) == (9, False, True)
    assert view(1)["jobId"] == 5                                                         # the tab's own job wins
    p.evaluate("__d.pin(null)")
    assert view(2)["jobId"] == 9                                                         # then the last one shown
    assert p.evaluate("window.__kept") == 9


def test_documents_file_and_reveal_asks(page_for):
    p = page_for("plain_article.html")
    p.evaluate(DOCS)
    p.evaluate("__d.filePart('base', undefined, 'pdf', 0)")
    p.evaluate("__d.filePart('tailored', 5, 'docx', 1)")
    p.evaluate("__d.reveal('base', 5)")
    p.evaluate("__d.reveal('cover', 5)")
    asked = [a for a in p.evaluate("__asked") if a[0] != "documents"]
    assert asked == [["file", {"which": "base", "part": 0, "format": "pdf", "original": False}],
                     ["file", {"which": "resume", "part": 1, "format": "docx", "original": False, "job_id": 5}],
                     ["reveal", {"which": "base"}], ["reveal", {"which": "cover", "job_id": 5}]]
    with pytest.raises(Exception, match="no job"):
        p.evaluate("__d.filePart('cover', undefined, 'pdf', 0)")


def test_dock_attach_replaces_only_the_extensions_own_file(page_for):
    from tests.ext.orch_harness import cmd, fld, form, harness, sent, show
    p = harness(page_for, "manual", docs=True, replies={"resume_diff": {"state": "ready", "changes": 1}})
    show(p, 0, form([fld("0:1", "First Name"), fld("0:2", "Resume/CV", kind="file")]))
    cmd(p, {"action": "scan"})
    p.evaluate("__until(() => __linking.job(7))")
    p.evaluate("() => { __cfg.frames = {attach: () => ({ok: true, name: 'Sam Rivera - Resume.pdf', restored: []})}; }")
    p.evaluate("__resumes.attachDoc(7, false)")               # the field holds nothing of the extension's yet
    p.evaluate("__resumes.attachDoc(7, true)")                # now it holds the one attached here: replaced
    attaches = [c for _, c in sent(p, "attach")]
    assert [(a["original"], a["force"], a["id"]) for a in attaches[-2:]] == [(False, False, "0:2"), (True, True, "0:2")]
