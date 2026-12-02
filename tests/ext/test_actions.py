"""runActions: Claude-planned actions run inside one field's container (and its own listbox), with refusals."""
import pytest

COUNTRY = "[data-automation-id=formField-countryDropdown]"
TRIGGER = "button[aria-haspopup=listbox]"
OPEN_AND_CHOOSE = [{"do": "click", "selector": TRIGGER},
                   {"do": "wait_for", "selector": "[role=option]", "timeout_ms": 1000},
                   {"do": "choose", "selector": "[role=listbox]", "text": "canada"}]


def run(page, container, actions, field=None, budget=None):
    return page.evaluate(
        """([c, acts, f, b]) => __jc.actions.runActions(document.querySelector(c), acts,
             f ? document.querySelector(f) : undefined, b ?? undefined)""", [container, actions, field, budget])


def test_actions_operate_custom_dropdown(page_for):
    p = page_for("workday_step.html")
    out = run(p, COUNTRY, OPEN_AND_CHOOSE, TRIGGER)
    assert out["skipped"] == [] and len(out["ran"]) == 3
    assert p.evaluate("document.getElementById('input-4').textContent") == "Canada"
    assert p.evaluate("document.getElementById('input-4').value") == "Canada"


def test_popup_option_is_reached_through_the_fields_own_listbox(page_for):
    p = page_for("workday_step.html")
    run(p, COUNTRY, [{"do": "click", "selector": TRIGGER}], TRIGGER)
    out = run(p, COUNTRY, [{"do": "click", "selector": "[role=option]:nth-child(2)"}], TRIGGER)   # in the popup, not the container
    assert out["skipped"] == []
    assert p.evaluate("document.getElementById('input-4').textContent") == "Mexico"


def test_another_widgets_listbox_is_out_of_reach(page_for):
    p = page_for("fix_probe.html")
    out = run(p, "#box", [{"do": "click", "selector": "#fo"}, {"do": "click", "selector": "[role=option]"},
                          {"do": "choose", "selector": "#foreign", "text": "Foreign"}], "#inside")
    assert p.evaluate("window.__clicks.fo || 0") == 0
    assert out["ran"] == []
    p2 = page_for("workday_step.html")
    p2.evaluate("document.body.insertAdjacentHTML('beforeend', '<ul role=listbox id=foreign><li role=option id=fo>Foreign only</li></ul>')")
    p2.evaluate("window.__fo = 0; document.getElementById('fo').addEventListener('click', () => window.__fo++)")
    run(p2, COUNTRY, [{"do": "click", "selector": TRIGGER}], TRIGGER)
    out2 = run(p2, COUNTRY, [{"do": "click", "selector": "#fo"}, {"do": "choose", "selector": "#foreign", "text": "Foreign only"}], TRIGGER)
    assert p2.evaluate("window.__fo") == 0 and out2["ran"] == []      # only its own list is open to it


def test_actions_never_click_submit(page_for):
    p = page_for("workday_step.html")
    p.evaluate("window.__events = 0; document.querySelectorAll('[data-automation-id=pageFooter] button')"
               ".forEach(b => ['click', 'keydown', 'keyup'].forEach(t => b.addEventListener(t, () => window.__events++)))")
    back = "[data-automation-id=bottom-navigation-back-button]"      # the "field": its widget root is the footer
    out = run(p, "[data-automation-id=pageFooter]", [
        {"do": "click", "selector": "[data-automation-id=bottom-navigation-next-button]"},
        {"do": "click", "selector": "button:last-child"},
        {"do": "key", "selector": "[data-automation-id=bottom-navigation-next-button]", "key": "Enter"},
        {"do": "click", "selector": back}], back)
    assert p.evaluate("window.__events") == 0
    assert out["ran"] == [] and len(out["skipped"]) == 4
    assert all(s["why"] for s in out["skipped"])
    assert "leaves" in out["skipped"][3]["why"]      # Back, the field itself, is refused for what it says


def test_actions_scoped_to_container(page_for):
    p = page_for("workday_step.html")
    out = run(p, COUNTRY, [{"do": "type", "selector": "[data-automation-id=legalNameSection_firstName]", "text": "Ada"},
                           {"do": "type", "selector": "#input-5", "text": "Ada"}])
    assert p.input_value("#input-5") == ""
    assert out["ran"] == [] and len(out["skipped"]) == 2


@pytest.mark.parametrize("selector, action, probe", [
    ("#out:not([role=option])", {"do": "type", "text": "X"}, "document.getElementById('out').value"),
    ("#del:not([role=listbox])", {"do": "click"}, "window.__clicks.del || 0"),
    ("#del, [role=option]", {"do": "click"}, "window.__clicks.del || 0"),
    ("#lagree", {"do": "click"}, "document.getElementById('agree').checked"),
    ("#s2", {"do": "click"}, "document.getElementById('c2').checked"),
    ("#sub", {"do": "click"}, "window.__clicks.sub || 0"),
    ("#nxt", {"do": "click"}, "window.__clicks.nxt || 0"),
    ("#rc", {"do": "click"}, "window.__clicks.rc || 0"),
    ("#lsub", {"do": "click"}, "window.__submitted"),
    ("#nextdiv", {"do": "click"}, "window.__clicks.nextdiv || 0"),
    ("#cancel", {"do": "click"}, "window.__clicks.cancel || 0"),
    ("#plain", {"do": "click"}, "window.__clicks.plain || 0"),       # a link never gets clicked
], ids=["not-escape-type", "not-escape-click", "comma-escape", "label-for-consent", "span-in-consent-label",
        "javascript-submit-link", "hash-next-link", "role-checkbox-consent", "label-for-submit-button",
        "div-continue", "div-cancel", "plain-link"])
def test_indirect_reach_is_refused(page_for, selector, action, probe):
    p = page_for("fix_probe.html")
    out = run(p, "#box", [{**action, "selector": selector}], "#inside")
    assert not p.evaluate(probe)
    assert out["ran"] == [] and len(out["skipped"]) == 1 and out["skipped"][0]["why"]


def test_only_the_fields_own_widget_is_touched(page_for):
    p = page_for("fix_probe.html")
    out = run(p, "#box", [{"do": "click", "selector": "#lfine"}, {"do": "type", "selector": "#inside", "text": "ok"}], "#inside")
    assert [a["do"] for a in out["ran"]] == ["type"] and "not part of this field" in out["skipped"][0]["why"]
    assert p.evaluate("document.getElementById('fine').checked") is False      # another control, even a harmless one
    assert p.input_value("#inside") == "ok"


def test_password_and_bad_selectors_skipped(page_for):
    p = page_for("fix_probe.html")
    p.evaluate("document.getElementById('box').insertAdjacentHTML('beforeend', '<input type=password id=pw>')")
    out = run(p, "#box", [{"do": "type", "selector": "#pw", "text": "hunter2"}, {"do": "click", "selector": "###"},
                          {"do": "type", "selector": "#inside", "text": "555"}], "#inside")
    assert p.input_value("#pw") == "" and p.input_value("#inside") == "555"
    assert [a["do"] for a in out["ran"]] == ["type"] and len(out["skipped"]) == 2


def test_keys_are_limited_to_navigation_and_enter_needs_an_open_list(page_for):
    p = page_for("workday_step.html")
    keys = lambda *ks: run(p, COUNTRY, [{"do": "key", "selector": TRIGGER, "key": k} for k in ks], TRIGGER)
    out = keys("F5", "Enter", " ", "Control", "Meta")        # the list is closed
    assert out["ran"] == [] and len(out["skipped"]) == 5
    out = keys("ArrowDown", "a", "Backspace", "Tab", "Escape")
    assert len(out["ran"]) == 5 and out["skipped"] == []
    run(p, COUNTRY, [{"do": "click", "selector": TRIGGER}], TRIGGER)
    assert [a["key"] for a in keys("ArrowDown", "Enter")["ran"]] == ["ArrowDown", "Enter"]       # the list is open now
    assert p.evaluate("document.getElementById('input-4').textContent") == "Canada"


def test_key_only_on_the_field_itself(page_for):
    p = page_for("workday_step.html")
    out = run(p, COUNTRY, [{"do": "key", "selector": "label", "key": "ArrowDown"}], TRIGGER)
    assert out["ran"] == []


def test_wait_clamp(page_for):
    p = page_for("fix_probe.html")
    ms = lambda timeout, left=60000: p.evaluate("([t, l]) => __jc.actions.waitMs({do: 'wait_for', selector: 'x', timeout_ms: t ?? undefined}, l)", [timeout, left])
    assert ms(99999) == 5000
    assert ms(300) == 300
    assert ms(-5) == 0
    assert ms(None) == 2000
    assert ms(4000, 1200) == 1200      # never past what is left of the round


def test_round_is_time_bounded(page_for):
    p = page_for("fix_probe.html")
    out = run(p, "#box", [{"do": "type", "selector": "#inside", "text": "late"}], "#inside", budget=0)
    assert out["ran"] == [] and "time" in out["skipped"][0]["why"]
    assert p.input_value("#inside") == ""
