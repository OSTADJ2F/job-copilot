import pytest


def f(n, kind="text", label="Q", **kw):
    return {"id": f"0:{n}", "frame": 0, "kind": kind, "label": label, "required": False, "value": None, **kw}


def test_sig_ordinal_and_combobox_options(page_for):
    p = page_for("plain_article.html")
    sigs = p.evaluate("(fs) => __jc.sig.withSigs(fs).map((x) => x.sig)",
                      [f(1, label="Job title", section="Work"), f(2, label="Job  Title", section="work"),
                       f(3, "combobox", "Country"), f(4, "combobox", "Country", options=["Canada"]),
                       f(5, "select", "Level", options=["A"]), f(6, "select", "Level", options=["B"])])
    assert sigs[0] != sigs[1]                     # same question twice: ordinal 0 and 1
    one = p.evaluate("(fs) => __jc.sig.withSigs(fs).map((x) => x.sig)", [f(3, "combobox", "Country")])
    two = p.evaluate("(fs) => __jc.sig.withSigs(fs).map((x) => x.sig)", [f(9, "combobox", "Country", options=["Canada"])])
    assert one == two                              # a combobox's options never change its sig
    assert sigs[4] != sigs[5]                      # a select's options do


@pytest.mark.parametrize("field, cat", [
    (f(1, label="I agree to the privacy policy", kind="checkbox"), "consent"), (f(1, "file", "Resume"), "document"),
    (f(1, "select", "Gender"), "eeo"), (f(1, label="Salary expectations"), "salary"),
    (f(1, "radio", "Do you require sponsorship?"), "work_auth"), (f(1, "email", "Email"), "contact"),
    (f(1, label="Degree"), "education"), (f(1, label="Employer"), "experience"),
    (f(1, "textarea", "Why us"), "question"), (f(1, label="Favourite colour"), "other")])
def test_category(page_for, field, cat):
    assert page_for("plain_article.html").evaluate("(f) => __jc.sig.categoryOf(f)", field) == cat


# ---- Task 4: the ledger

def form(fields, frame=0, doc="d0"):
    return {"doc": doc, "frame": frame, "url": "https://site.test/", "fields": fields, "has_password": False,
            "title": "", "headings": [], "text": "", "jsonld": []}


def lp(page_for):
    p = page_for("plain_article.html")
    p.evaluate("""() => { window.FS = { m: new Map(), load: async (t) => structuredClone(FS.m.get(t)),
        save: (t, f) => { FS.m.set(t, structuredClone(f)); } };
      window.L = new __jc.ledger.Ledger(FS); }""")
    return p


def upsert(p, fields, scope="all", frame=0):
    return p.evaluate("([f, s]) => L.upsert(1, f, s)", [form(fields, frame), scope])


def entry(p, id):
    return p.evaluate("(id) => L.get(1, id) ?? null", id)


def test_upsert_all_then_fresh(page_for):
    p = lp(page_for)
    assert upsert(p, [f(1, label="A"), f(2, label="B"), f(3, label="C")]) == ["0:1", "0:2", "0:3"]
    e = entry(p, "0:1")
    assert (e["status"], e["selected"], e["skipped"], e["owner"], e["autoFilled"]) == ("scanned", True, False, "none", False)
    assert upsert(p, [f(4, label="D"), f(5, label="E")], "fresh") == ["0:4", "0:5"]
    assert len(p.evaluate("L.all(1)")) == 5
    assert [x["id"] for x in p.evaluate("L.all(1)")] == ["0:1", "0:2", "0:3", "0:4", "0:5"]


def test_rerender_carries_by_sig(page_for):
    p = lp(page_for)
    upsert(p, [f(1, label="Phone"), f(2, label="Email")])
    p.evaluate("""() => { L.setSuggestions(1, [{id: '0:1', action: 'fill', value: '416', source: 'profile'}]);
        L.patch(1, '0:1', {skipped: true}); }""")
    assert upsert(p, [f(7, label="Phone"), f(2, label="Email")]) == []      # a re-render is not new
    e = entry(p, "0:7")
    assert e["skipped"] is True and e["suggestion"]["value"] == "416" and e["status"] == "suggested"
    assert entry(p, "0:1") is None


def test_repeated_block_fields_are_separate(page_for):
    p = lp(page_for)
    upsert(p, [f(1, label="Job title", section="Work"), f(2, label="Job title", section="Work")])
    p.evaluate("() => L.patch(1, '0:1', {skipped: true})")
    upsert(p, [f(3, label="Job title", section="Work"), f(4, label="Job title", section="Work")])
    assert entry(p, "0:3")["skipped"] is True
    assert entry(p, "0:4")["skipped"] is False


def test_set_suggestions_maps_actions(page_for):
    p = lp(page_for)
    upsert(p, [f(1, label="A"), f(2, label="B"), f(3, label="C")])
    p.evaluate("""() => L.setSuggestions(1, [
        {id: '0:1', action: 'fill', value: 'x', source: 'answers', reason: 'saved'},
        {id: '0:2', action: 'ask_user', question: 'Notice period?'},
        {id: '0:3', action: 'leave', reason: 'consent'}])""")
    a, b, c = entry(p, "0:1"), entry(p, "0:2"), entry(p, "0:3")
    assert a["status"] == "suggested" and a["suggestion"] == {"value": "x", "source": "answers", "reason": "saved"}
    assert b["status"] == "question" and b["suggestion"]["question"] == "Notice period?"
    assert c["status"] == "left" and c["leftWhy"] == "consent"


def test_apply_results(page_for):
    p = lp(page_for)
    upsert(p, [f(1, label="A"), f(2, label="B"), f(3, label="C"), f(4, label="D")])
    p.evaluate("""() => { L.setSuggestions(1, ['0:1', '0:2', '0:3', '0:4'].map((id) => ({id, action: 'fill', value: 'v' + id})));
        L.applyResults(1, 7, [{id: '0:1', state: 'filled', before: ''}, {id: '0:2', state: 'user'},
                              {id: '0:3', state: 'site'}, {id: '0:4', state: 'stopped'}], true); }""")
    a, b, c, d = (entry(p, f"0:{i}") for i in range(1, 5))
    assert a["status"] == "filled" and a["owner"] == "extension" and a["autoFilled"] is True
    assert a["written"]["value"] == "v0:1" and a["written"]["before"] == "" and a["written"]["run"] == 7
    assert b["owner"] == "user" and b["status"] == "suggested"
    assert c["owner"] == "site"
    assert d["status"] == "suggested" and d["owner"] == "none"
    assert p.evaluate("L.lastRun(1)") == 7 and p.evaluate("L.idsOfRun(1, 7)") == ["0:1"]
    p.evaluate("() => L.applyResults(1, 8, [{id: '0:2', state: 'filled', before: 'mine'}], false)")
    assert entry(p, "0:2")["autoFilled"] is False


def test_undone_resets(page_for):
    p = lp(page_for)
    upsert(p, [f(1, label="A")])
    p.evaluate("""() => { L.setSuggestions(1, [{id: '0:1', action: 'fill', value: 'x'}]);
        L.applyResults(1, 1, [{id: '0:1', state: 'filled', before: ''}], false); L.undone(1, ['0:1']); }""")
    e = entry(p, "0:1")
    assert e["status"] == "suggested" and e["owner"] == "none" and "written" not in e


def test_flags_survive_a_new_ledger(page_for):
    p = lp(page_for)
    fields = [f(1, label="Phone"), f(2, label="Email")]
    upsert(p, fields)
    p.evaluate("""() => { L.setSuggestions(1, [{id: '0:1', action: 'fill', value: '416'}]);
        L.patch(1, '0:1', {skipped: true}); L.patch(1, '0:2', {owner: 'user'}); }""")
    p.evaluate("async () => { window.L = new __jc.ledger.Ledger(FS); await L.restore(1); }")
    upsert(p, fields)
    a, b = entry(p, "0:1"), entry(p, "0:2")
    assert a["skipped"] is True and b["owner"] == "user"
    assert "suggestion" not in a and a["status"] == "scanned"


def test_summary_flags_resume_and_cover_fields(page_for):
    p = lp(page_for)
    upsert(p, [f(1, label="Name", value="Amir"), f(2, "file", "Resume/CV"), f(3, "textarea", "Cover letter")])
    s = p.evaluate("L.summary(1)")
    assert s["scanned"] is True and s["resumeField"] is True and s["coverField"] is True
    e1, e2 = s["entries"][0], s["entries"][1]
    assert e1["empty"] is False and e2["empty"] is True and e1["hasValue"] is False and e1["category"] == "contact"
    assert p.evaluate("new __jc.ledger.Ledger().summary(9)") == {"scanned": False, "entries": [], "resumeField": False, "coverField": False}
