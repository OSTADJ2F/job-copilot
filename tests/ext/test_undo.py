"""Undo (content/undo.ts and the orchestrator's undo / undo_last): a field the extension filled gets back what it held
before, for every kind of field, unless the user changed it since."""
import pytest

from tests.ext.orch_harness import cmd, entries, fld, form, harness, sent, show

FORM = """<form id=f>
  <label for=t>Name</label><input id=t name=t value="Before">
  <label for=ta>Why</label><textarea id=ta name=ta></textarea>
  <label for=s>Country</label><select id=s name=s><option value="">Choose</option><option>Canada</option><option>Mexico</option></select>
  <fieldset><legend>Remote?</legend><label><input type=radio name=r value=y> Yes</label><label><input type=radio name=r value=n> No</label></fieldset>
  <label><input type=checkbox id=cb name=cb> Subscribe to job alerts</label>
  <fieldset><legend>Languages</legend><label><input type=checkbox name=g value=py checked> Python</label>
    <label><input type=checkbox name=g value=go> Go</label><label><input type=checkbox name=g value=sql> SQL</label></fieldset>
  <label for=c>City</label><input id=c name=c role=combobox aria-autocomplete=list aria-expanded=false>
  <label id=bl>Bio</label><div id=ce contenteditable=true aria-labelledby=bl role=textbox></div>
  <label for=fi>Resume</label><input type=file id=fi name=fi>
</form>"""

# kind -> (label, the value to fill)
CASES = {
    "text": ("Name", "Sam Rivera"),
    "textarea": ("Why", "Because Acme builds payments."),
    "select": ("Country", "Mexico"),
    "radio": ("Remote?", "No"),
    "checkbox": ("Subscribe to job alerts", True),
    "checkbox_group": ("Languages", ["Python", "Go"]),
    "combobox": ("City", "Toronto"),
    "contenteditable": ("Bio", "I build payment systems."),
}


def page(page_for):
    p = page_for("plain_article.html")
    p.evaluate("(html) => { document.body.innerHTML = html; __jc.fill.trackUserEdits(); }", FORM)
    return p


def fields(p):
    return {f["label"]: f for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0)")}


def now(p, f):
    return p.evaluate("(f) => __jc.ownership.currentValue(f)", f)


@pytest.mark.parametrize("kind", list(CASES))
def test_undo_restores_kind(page_for, kind):
    p = page(page_for)
    label, value = CASES[kind]
    f = fields(p)[label]
    assert f["kind"] == kind
    before = now(p, f)
    r = p.evaluate("""async ([f, v]) => __jc.fill.applyItems([{id: f.id, action: 'fill', value: v, source: 'profile'}],
        {doc: __jc.fill.DOC, explicit: true})""", [f, value])
    assert r[0]["state"] == "filled" and r[0]["before"] == before
    assert now(p, f) != before
    out = p.evaluate("([id, b]) => __jc.undo.undoItems([{id, before: b}])", [f["id"], r[0]["before"]])
    assert out == [{"id": f["id"], "ok": True}]
    assert now(p, f) == before                                            # G7: what it held before
    assert p.evaluate("(f) => __jc.fill.ownerOf(f)", f) in ("none", "site")   # nobody's write now


def test_undo_restores_file(page_for):
    p = page(page_for)
    f = fields(p)["Resume"]
    # what an attach does: a file set by script, remembered as the extension's
    p.evaluate("""(id) => { const dt = new DataTransfer(); dt.items.add(new File(['x'], 'Sam Rivera - Resume.pdf'));
      const el = document.getElementById('fi'); el.files = dt.files; el.dispatchEvent(new Event('change', {bubbles: true}));
      __jc.ownership.recordSet(id, 'Sam Rivera - Resume.pdf', __jc.fill.DOC); }""", f["id"])
    p.evaluate("""() => { window.__events = [];
      for (const t of ['input', 'change']) document.getElementById('fi').addEventListener(t, () => window.__events.push(t)); }""")
    assert p.evaluate("document.getElementById('fi').files.length") == 1
    assert p.evaluate("(id) => __jc.undo.undoItems([{id, before: null}])", f["id"]) == [{"id": f["id"], "ok": True}]
    assert p.evaluate("document.getElementById('fi').files.length") == 0
    assert p.evaluate("window.__events") == ["input", "change"]


def test_undo_refuses_a_field_the_user_changed(page_for):
    p = page(page_for)
    f = fields(p)["Name"]
    r = p.evaluate("""async (f) => __jc.fill.applyItems([{id: f.id, action: 'fill', value: 'Sam', source: 'profile'}],
        {doc: __jc.fill.DOC, explicit: true})""", f)
    p.fill("#t", "My own")                                                # the user's edit after the fill
    out = p.evaluate("([id, b]) => __jc.undo.undoItems([{id, before: b}])", [f["id"], r[0]["before"]])
    assert out == [{"id": f["id"], "ok": False, "error": "you changed it since"}]
    assert p.input_value("#t") == "My own"


def test_undo_command_for_another_document_does_nothing(page_for):
    p = page(page_for)
    f = fields(p)["Name"]
    p.evaluate("""async (f) => __jc.fill.applyItems([{id: f.id, action: 'fill', value: 'Sam', source: 'profile'}],
        {doc: __jc.fill.DOC, explicit: true})""", f)
    assert p.evaluate("(id) => __jc.undo.undoCommand({kind: 'undo', doc: 'another page', items: [{id, before: 'Before'}]})",
                      f["id"]) == []
    assert p.input_value("#t") == "Sam"


# ---- the orchestrator

THREE = [fld("0:1", "First Name"), fld("0:2", "Last Name"), fld("0:3", "Email")]
UNDO_OK = "() => { __cfg.frames = {undo: (c) => c.items.map((i) => ({id: i.id, ok: true}))}; }"


def test_undo_last_covers_the_whole_run(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "fill", "ids": ["0:1"]})
    cmd(p, {"action": "fill", "ids": ["0:2", "0:3"]})                  # the last run
    p.evaluate(UNDO_OK)
    cmd(p, {"action": "undo_last"})
    (frame, undo), = sent(p, "undo")
    assert frame == 0 and undo["doc"] == "d0" and [i["id"] for i in undo["items"]] == ["0:2", "0:3"]
    assert all(i["before"] == "" for i in undo["items"])
    e = entries(p)
    assert [(e[i]["status"], e[i]["owner"]) for i in ("0:2", "0:3")] == [("suggested", "none"), ("suggested", "none")]
    assert e["0:1"]["status"] == "filled"
    assert "written" not in e["0:2"]
    cmd(p, {"action": "undo_last"})                                    # then the run before it
    assert [i["id"] for i in sent(p, "undo")[1][1]["items"]] == ["0:1"]
    assert entries(p)["0:1"]["status"] == "suggested"
    assert any(text.startswith("Undid") for text, _ in p.evaluate("__log.logs"))


def test_undo_one(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "fill_all"})
    p.evaluate(UNDO_OK)
    cmd(p, {"action": "undo", "ids": ["0:2"]})
    assert [i["id"] for i in sent(p, "undo")[0][1]["items"]] == ["0:2"]
    assert [entries(p)[i]["status"] for i in ("0:1", "0:2", "0:3")] == ["filled", "suggested", "filled"]
    cmd(p, {"action": "undo", "ids": ["0:2"]})                         # nothing filled there now: nothing sent
    assert len(sent(p, "undo")) == 1


def test_undo_the_user_changed_is_theirs(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "fill_all"})
    p.evaluate("() => { __cfg.frames = {undo: (c) => c.items.map((i) => i.id === '0:1' ? {id: i.id, ok: false, "
               "error: 'you changed it since'} : {id: i.id, ok: true})}; }")
    cmd(p, {"action": "undo_last"})
    e = entries(p)
    assert (e["0:1"]["status"], e["0:1"]["owner"], e["0:1"]["error"]) == ("filled", "user", "you changed it since")
    assert e["0:2"]["status"] == "suggested"
