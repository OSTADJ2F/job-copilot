"""fixField: the driver around runActions: container choice, refusals, read-back parity with fillField, rounds."""

GREEN, AMBER, RED = "rgb(22, 163, 74)", "rgb(245, 158, 11)", "rgb(220, 38, 38)"
TRIGGER = "button[aria-haspopup=listbox]"
OPEN_AND_CHOOSE = [{"do": "click", "selector": TRIGGER},
                   {"do": "wait_for", "selector": "[role=option]", "timeout_ms": 1000},
                   {"do": "choose", "selector": "[role=listbox]", "text": "canada"}]


def field(fid, kind="text", label="x"):
    return {"id": fid, "frame": 0, "kind": kind, "label": label, "required": False, "value": ""}


def workday_country(page):
    return next(f for f in page.evaluate("__jc.snapshot.snapshotFields(document, 0, {probe: true})") if f["label"] == "Country")


class Asker:
    """A scripted `ask`: replies with the next list of actions and remembers every request."""

    def __init__(self, page, *replies):
        self.replies, self.requests = list(replies), []
        page.expose_function("ask", self)

    def __call__(self, req):
        self.requests.append(req)
        return self.replies.pop(0) if self.replies else []


def fix(page, f, target, options=None):
    return page.evaluate("([f, t, o]) => __jc.fill.fixField(f, t, (r) => window.ask(r), o ?? {})", [f, target, options])


def outline_of(page, selector):
    return page.evaluate("(s) => getComputedStyle(document.querySelector(s)).outlineColor", selector)


def test_fix_field_runs_actions_and_outlines(page_for):
    p = page_for("workday_step.html")
    f = workday_country(p)
    ask = Asker(p, OPEN_AND_CHOOSE)
    res = fix(p, f, "Canada", {"attempts": ["generic fill: nope"]})
    assert res == {"id": f["id"], "ok": True, "got": "Canada"}
    assert len(ask.requests) == 1 and ask.requests[0]["attempts"] == ["generic fill: nope"]
    assert ask.requests[0]["target"] == "Canada" and "aria-haspopup" in ask.requests[0]["html"]
    assert outline_of(p, "#input-4") == AMBER


def test_fix_field_uses_the_given_ok_colour(page_for):
    p = page_for("workday_step.html")
    Asker(p, OPEN_AND_CHOOSE)
    assert fix(p, workday_country(p), "Canada", {"onOk": "green"})["ok"] is True
    assert outline_of(p, "#input-4") == GREEN


def test_fix_field_gives_up_after_two_rounds_and_reports_skips(page_for):
    p = page_for("workday_step.html")
    f = workday_country(p)
    ask = Asker(p, [{"do": "click", "selector": "#input-5"}, {"do": "click", "selector": TRIGGER}],
                [{"do": "key", "selector": TRIGGER, "key": "Escape"}], [{"do": "click", "selector": TRIGGER}])
    res = fix(p, f, "Canada")
    assert res["ok"] is False and res["error"] == "value did not stick"
    assert len(ask.requests) == 2
    second = " ".join(ask.requests[1]["attempts"])
    assert "round 1" in second and "skipped" in second and "#input-5" in second
    assert outline_of(p, "#input-4") == RED


def test_fix_field_refuses_consent_without_asking(page_for):
    p = page_for("fix_widgets.html")
    ask = Asker(p, [{"do": "click", "selector": "#ag"}])
    res = fix(p, field("0:5", "checkbox", "I agree to the terms"), True)
    assert res == {"id": "0:5", "ok": False, "error": "refused"} and ask.requests == []
    p2 = page_for("workday_step.html")
    ask2 = Asker(p2)
    assert fix(p2, workday_country(p2), "I agree")["error"] == "refused" and ask2.requests == []
    p3 = page_for("fix_widgets.html")
    ask3 = Asker(p3)
    assert fix(p3, field("0:3", "checkbox_group", "Languages"), ["Python", "I agree to the terms"])["error"] == "refused"
    assert fix(p3, field("0:1"), "  ")["error"] == "no value" and ask3.requests == []


def test_text_readback_is_exact_like_fill_field(page_for):
    p = page_for("fix_widgets.html")
    Asker(p, [{"do": "type", "selector": "#txt", "text": "Ada"}], [{"do": "type", "selector": "#txt", "text": "Ada"}])
    assert fix(p, field("0:1"), "ada")["ok"] is False          # fillField needs the exact text, case included
    p2 = page_for("fix_widgets.html")
    Asker(p2, [{"do": "type", "selector": "#txt", "text": "Ada"}])
    assert fix(p2, field("0:1"), "Ada")["ok"] is True


def test_contenteditable_readback_is_exact_like_fill_field(page_for):
    p = page_for("fix_widgets.html")
    Asker(p, [{"do": "type", "selector": "#ce", "text": "Hello"}], [])
    assert fix(p, field("0:2", "contenteditable"), "hello")["ok"] is False
    p2 = page_for("fix_widgets.html")
    Asker(p2, [{"do": "type", "selector": "#ce", "text": "Hello"}])
    assert fix(p2, field("0:2", "contenteditable"), "Hello")["ok"] is True


def test_checkbox_group_readback_ignores_consent_options_like_fill_field(page_for):
    p = page_for("fix_widgets.html")          # the consent box starts ticked; it is the user's, so it doesn't count
    Asker(p, [{"do": "click", "selector": "#g1"}])
    res = fix(p, field("0:3", "checkbox_group", "Languages"), ["Python"])
    assert res["ok"] is True
    assert p.evaluate("document.getElementById('g2').checked") is True      # never unticked either


def test_custom_checkbox_is_read_from_aria_checked(page_for):
    p = page_for("fix_widgets.html")
    Asker(p, [{"do": "click", "selector": "#cc"}])
    assert fix(p, field("0:4", "checkbox", "Open to remote work"), True) == {"id": "0:4", "ok": True, "got": True}
    p2 = page_for("fix_widgets.html")
    Asker(p2, [{"do": "click", "selector": "#cc"}])
    assert fix(p2, field("0:4", "checkbox", "Open to remote work"), False)["ok"] is False   # the click turned it on


def test_container_in_a_plain_form_excludes_the_rest_of_the_form(page_for):
    p = page_for("fix_widgets.html")
    ask = Asker(p, [])
    fix(p, field("0:6"), "Ada")
    html = ask.requests[0]["html"]
    assert 'data-jc-id="0:6"' in html and "OTHER" not in html and "Send" not in html and "<form" not in html


def test_oversize_container_still_contains_the_field(page_for):
    p = page_for("fix_widgets.html")
    ask = Asker(p, [])
    fix(p, field("0:7", "contenteditable", "Story"), "x")
    html = ask.requests[0]["html"]
    assert len(html) == 8000 and 'data-jc-id="0:7"' in html


def test_group_directly_in_a_form_shows_only_its_own_fragments(page_for):
    p = page_for("fix_widgets.html")
    ask = Asker(p, [{"do": "click", "selector": "#gemail"}, {"do": "type", "selector": "#gemail", "text": "x"},
                    {"do": "click", "selector": "button"}], [{"do": "click", "selector": "#r2"}])
    res = fix(p, field("0:8", "radio", "Pronouns"), "She")
    html = ask.requests[0]["html"]
    assert "He" in html and "She" in html and 'id="r2"' in html
    assert "me@x.test" not in html and "Send" not in html and "<form" not in html
    assert p.input_value("#gemail") == "me@x.test"          # round 1 could not reach the other field or the button
    assert res["ok"] is True and p.evaluate("document.getElementById('r2').checked") is True


def test_group_target_with_a_missing_option_is_not_ok(page_for):
    p = page_for("fix_widgets.html")
    Asker(p, [{"do": "click", "selector": "#g1"}])
    res = fix(p, field("0:3", "checkbox_group", "Languages"), ["Python", "Haskell"])
    assert res["ok"] is False


def test_yes_no_toggle_pair_clicks_the_button_carrying_the_answer(page_for):
    p = page_for("fix_widgets.html")
    ask = Asker(p, [{"do": "click", "selector": "#later"}, {"do": "click", "selector": "#no"}, {"do": "click", "selector": "#yes"}])
    res = fix(p, field("0:9", "text", "Authorized to work here?"), "Yes")
    assert res["ok"] is True
    assert p.evaluate("[document.getElementById('no'), document.getElementById('yes')].map(b => b.getAttribute('aria-pressed'))") == ["false", "true"]
    assert ask.requests[0]["target"] == "Yes"
    assert p.evaluate("window.__laterClicks || 0") == 0


def test_a_toggle_pair_sharing_its_box_with_another_control_is_out_of_reach(page_for):
    p = page_for("fix_widgets.html")      # Save for later in the pair's own box: that box is no widget root
    p.evaluate("document.getElementById('ynq').append(document.getElementById('later'))")
    Asker(p, [{"do": "click", "selector": "#yes"}, {"do": "choose", "selector": "#ynin", "text": "Yes"}])
    res = fix(p, field("0:9", "text", "Authorized to work here?"), "Yes")
    assert res["ok"] is False
    assert p.evaluate("document.getElementById('yes').getAttribute('aria-pressed')") == "false"


def test_typeahead_into_a_combobox_input_and_picking_from_its_own_list(page_for):
    p = page_for("fix_widgets.html")
    Asker(p, [{"do": "type", "selector": "#cbi", "text": "Tor"}, {"do": "wait_for", "selector": "[role=option]", "timeout_ms": 1000},
              {"do": "choose", "selector": "[role=listbox]", "text": "Toronto"}])
    res = fix(p, field("0:10", "combobox", "City"), "Toronto")
    assert res == {"id": "0:10", "ok": True, "got": "Toronto"}


def test_consent_question_is_refused_for_every_kind_without_asking(page_for):
    p = page_for("fix_widgets.html")
    ask = Asker(p, [{"do": "choose", "selector": "#cq", "text": "Yes"}])
    f = field("0:11", "select", "Do you agree to the privacy policy?")
    assert fix(p, f, "Yes") == {"id": "0:11", "ok": False, "error": "refused"} and ask.requests == []
    assert p.evaluate("([f]) => __jc.fill.fillField(f, 'Yes')", [f])["error"] == "refused"
    assert p.evaluate("document.getElementById('cq').value") == "Pick"


def test_oversize_wrapper_falls_back_to_the_widget(page_for):
    p = page_for("fix_widgets.html")
    p.evaluate("document.getElementById('ta').insertAdjacentHTML('beforeend', '<p>' + 'filler '.repeat(3000) + '</p>')")
    ask = Asker(p, [])
    fix(p, field("0:1"), "Ada")
    html = ask.requests[0]["html"]
    assert 'data-jc-id="0:1"' in html and len(html) <= 8000 and "filler" not in html
