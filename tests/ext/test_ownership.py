"""Whose a field's value is (spec §5.3, G3): the user's edits, the site's prefills, and the extension's own writes."""

WORKDAY = "https://acme.wd3.myworkdayjobs.com/en-US/careers/job/apply"
GREEN, AMBER, RED = "rgb(22, 163, 74)", "rgb(245, 158, 11)", "rgb(220, 38, 38)"


def fields(p):
    return {f["label"]: f for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0, {probe: true})")}


def mark(p, fid):
    return p.evaluate("""(id) => { const e = document.querySelector(`[data-jc-mark="${CSS.escape(id)}"]`);
      return e ? getComputedStyle(e).outlineColor : null; }""", fid)


def apply(p, items, **opts):
    return p.evaluate("([items, opts]) => __jc.fill.applyItems(items, opts)", [items, opts])


def item(fid, value, **kw):
    return {"id": fid, "action": "fill", "value": value, "source": "profile", **kw}


def test_cleared_field_is_the_users(page_for):
    p = page_for("lever_apply.html")
    p.evaluate("__jc.fill.trackUserEdits()")
    name = fields(p)["Full name"]
    assert apply(p, [item(name["id"], "A")])[0]["state"] == "filled"
    assert p.evaluate("(f) => __jc.ownership.ownerOf(f)", name) == "extension"
    p.click("input[name=name]")
    p.keyboard.press("Control+A")
    p.keyboard.press("Delete")
    assert p.evaluate("(f) => __jc.ownership.ownerOf(f)", name) == "user"
    assert apply(p, [item(name["id"], "A")], explicit=False) == [{"id": name["id"], "state": "user"}]
    assert p.input_value("input[name=name]") == ""


def test_site_prefill_is_kept(page_for):
    p = page_for("lever_apply.html")
    p.evaluate("__jc.fill.trackUserEdits()")
    email = fields(p)["Email"]
    p.evaluate("document.querySelector('input[name=email]').value = 'Prefilled'")   # no trusted event
    assert p.evaluate("(f) => __jc.ownership.ownerOf(f)", email) == "site"
    assert apply(p, [item(email["id"], "a@b.test")]) == [{"id": email["id"], "state": "site"}]
    assert p.input_value("input[name=email]") == "Prefilled"
    out = apply(p, [item(email["id"], "a@b.test", replaceSite=True)])
    assert out == [{"id": email["id"], "state": "filled", "before": "Prefilled"}]
    assert p.input_value("input[name=email]") == "a@b.test"


def test_explicit_fill_replaces_the_users_value(page_for):
    p = page_for("lever_apply.html")
    p.evaluate("__jc.fill.trackUserEdits()")
    name = fields(p)["Full name"]
    p.fill("input[name=name]", "Mine")
    assert apply(p, [item(name["id"], "Sam")]) == [{"id": name["id"], "state": "user"}]
    assert apply(p, [item(name["id"], "Sam")], explicit=True) == [{"id": name["id"], "state": "filled", "before": "Mine"}]
    assert p.input_value("input[name=name]") == "Sam"
    assert p.evaluate("(f) => __jc.ownership.ownerOf(f)", name) == "extension"


GROUP = """() => document.body.insertAdjacentHTML('beforeend', '<form><fieldset><legend>Languages</legend>'
  + '<label><input type=checkbox name=lang value=py> Python</label><label><input type=checkbox name=lang value=go> Go</label>'
  + '<label><input type=checkbox name=lang value=rs> Rust</label></fieldset></form>')"""


def test_group_untick_only_ours(page_for):
    p = page_for("plain_article.html")
    p.evaluate(GROUP)
    p.evaluate("__jc.fill.trackUserEdits()")
    g = fields(p)["Languages"]
    p.check("input[value=go]")                                              # the user's tick
    out = apply(p, [item(g["id"], ["Python"])], explicit=True)
    assert out[0]["state"] == "filled"
    assert [p.is_checked(f"input[value={v}]") for v in ("py", "go", "rs")] == [True, True, False]
    out = apply(p, [item(g["id"], ["Rust"])], explicit=True)                 # Python was ours: it goes; Go stays
    assert out[0]["state"] == "filled"
    assert [p.is_checked(f"input[value={v}]") for v in ("py", "go", "rs")] == [False, True, True]
    assert p.evaluate("(id) => [...__jc.ownership.tickedByUs(id)]", g["id"]) == ["Rust"]


def test_restore_skips_user_and_site_fields(page_for):
    p = page_for("resume_parser.html")
    p.evaluate("__jc.fill.trackUserEdits()")
    by = fields(p)
    p.evaluate("""() => document.getElementById('resume').addEventListener('change', () => {
      document.getElementById('last_name').value = 'PARSED2'; document.getElementById('email').value = 'PARSED3'; })""")
    out = apply(p, [item(by["First Name"]["id"], "Sam"), item(by["Last Name"]["id"], "Rivera"), item(by["Email"]["id"], "s@x.test")])
    assert [r["state"] for r in out] == ["filled"] * 3
    p.evaluate("document.getElementById('first_name').value = 'SiteValue'")   # the site changed it before the attach
    p.fill("#email", "mine@x.test")                                          # the user changed this one
    out = p.evaluate("(id) => __jc.upload.attachResumeAndRestore(id, 'R.pdf', 'application/pdf', btoa('%PDF'), {quietMs: 100})",
                     by["Resume/CV"]["id"])
    assert out["restored"] == [{"id": by["Last Name"]["id"], "ok": True}]
    assert p.input_value("#last_name") == "Rivera"
    assert p.input_value("#first_name") == "PARSED" and p.input_value("#email") == "PARSED3"


# ---- ported from test_session.py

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
    assert out == [{"id": email["id"], "state": "filled", "before": ""}]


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
    assert out == [{"id": name["id"], "state": "filled", "before": ""}] and p.input_value("input[name=name]") == "Sam Rivera"


def test_refill_leaves_a_field_already_holding_the_value(page_for):
    p = page_for("lever_apply.html")
    email = fields(p)["Email"]
    p.evaluate("window.__inputs = 0; document.querySelector('input[name=email]').addEventListener('input', () => window.__inputs++)")
    items = [{"id": email["id"], "action": "fill", "value": "sam@example.test", "source": "profile"}]
    assert p.evaluate("(items) => __jc.fill.applyItems(items)", items) == [{"id": email["id"], "state": "filled", "before": ""}]
    assert p.evaluate("(items) => __jc.fill.applyItems(items)", items) == [{"id": email["id"], "state": "same", "before": "sam@example.test"}]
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
    assert out["res"] == [{"id": name["id"], "state": "filled", "before": ""}, {"id": email["id"], "state": "filled", "before": ""},
                          {"id": phone["id"], "state": "ask"},
                          {"id": heard["id"], "state": "failed", "error": "value did not stick", "before": ""},
                          {"id": company["id"], "state": "left"}, {"id": "0:999", "state": "failed", "error": "not found"}]
    # the stubborn select went to field fix once, with what the fill saw
    assert len(out["asks"]) == 1 and out["asks"][0]["target"] == "Billboard"
    assert out["asks"][0]["attempts"][0].startswith("fill: no matching option")
    assert [mark(p, f["id"]) for f in (name, email, phone, heard, company)] == [GREEN, AMBER, RED, RED, None]
    # without an `ask` a failed fill is outlined red at once
    p = page_for("lever_apply.html")
    heard = fields(p)["Please tell us how you heard about this opportunity."]
    out = p.evaluate("(id) => __jc.fill.applyItems([{id, action: 'fill', value: 'Billboard', source: 'profile'}])", heard["id"])
    assert out == [{"id": heard["id"], "state": "failed", "error": "no matching option", "before": ""}] and mark(p, heard["id"]) == RED


