"""runActions and fixField: Claude-planned actions run inside one field's container, with refusals."""

GREEN, AMBER, RED = "rgb(22, 163, 74)", "rgb(245, 158, 11)", "rgb(220, 38, 38)"
COUNTRY = "[data-automation-id=formField-countryDropdown]"
OPEN_AND_CHOOSE = [{"do": "click", "selector": "button[aria-haspopup=listbox]"},
                   {"do": "wait_for", "selector": "[role=option]", "timeout_ms": 1000},
                   {"do": "choose", "selector": "[role=listbox]", "text": "canada"}]


def fields(page):
    return {f["label"]: f for f in page.evaluate("__jc.snapshot.snapshotFields(document, 0)")}


def run(page, container, actions):
    page.evaluate("([sel, acts]) => __jc.actions.runActions(document.querySelector(sel), acts)", [container, actions])


def test_actions_operate_custom_dropdown(page_for):
    p = page_for("workday_step.html")
    run(p, COUNTRY, OPEN_AND_CHOOSE)
    assert p.evaluate("document.getElementById('input-4').textContent") == "Canada"
    assert p.evaluate("document.getElementById('input-4').value") == "Canada"


def test_actions_never_click_submit(page_for):
    p = page_for("workday_step.html")
    p.evaluate("window.__clicks = 0; document.querySelectorAll('[data-automation-id=pageFooter] button')"
               ".forEach(b => b.addEventListener('click', () => window.__clicks++))")
    run(p, "[data-automation-id=pageFooter]", [
        {"do": "click", "selector": "[data-automation-id=bottom-navigation-next-button]"},
        {"do": "click", "selector": "button:last-child"},
        {"do": "key", "selector": "[data-automation-id=bottom-navigation-next-button]", "key": "Enter"},
        {"do": "choose", "selector": "button", "text": "Save and Continue"}])
    assert p.evaluate("window.__clicks") == 0
    run(p, "[data-automation-id=pageFooter]", [{"do": "click", "selector": "[data-automation-id=bottom-navigation-back-button]"}])
    assert p.evaluate("window.__clicks") == 1      # a harmless button in the same container does run


def test_actions_scoped_to_container(page_for):
    p = page_for("workday_step.html")
    run(p, COUNTRY, [{"do": "type", "selector": "[data-automation-id=legalNameSection_firstName]", "text": "Ada"},
                     {"do": "type", "selector": "#input-5", "text": "Ada"}])
    assert p.input_value("#input-5") == ""


def test_actions_skip_password_consent_links_and_bad_selectors(page_for):
    p = page_for("workday_step.html")
    p.evaluate("""() => { const d = document.querySelector('[data-automation-id=formField-phone-number]');
      d.insertAdjacentHTML('beforeend', '<input type=password id=pw><input type=checkbox id=agree>'
        + '<label for=agree>I agree to the terms</label><a id=out href="https://other.test/x">x</a>');
      window.__nav = 0; document.getElementById('out').addEventListener('click', e => { e.preventDefault(); window.__nav++; });
      window.__agree = 0; document.getElementById('agree').addEventListener('click', () => window.__agree++); }""")
    run(p, "[data-automation-id=formField-phone-number]", [
        {"do": "type", "selector": "#pw", "text": "hunter2"},
        {"do": "click", "selector": "#agree"},
        {"do": "click", "selector": "#out"},
        {"do": "click", "selector": "###"},
        {"do": "type", "selector": "#input-7", "text": "555"}])
    assert p.input_value("#pw") == ""
    assert p.evaluate("[window.__agree, window.__nav]") == [0, 0]
    assert p.input_value("#input-7") == "555"        # a bad selector skipped, the rest still ran


def test_wait_for_is_capped(page_for):
    p = page_for("workday_step.html")
    ms = p.evaluate("""async () => { const t = performance.now();
      await __jc.actions.runActions(document.querySelector('[data-automation-id=formField-countryDropdown]'),
        [{do: 'wait_for', selector: '#never', timeout_ms: 300}]); return performance.now() - t; }""")
    assert 250 < ms < 1500


def test_fix_field_runs_actions_and_outlines(page_for):
    p = page_for("workday_step.html")
    f = fields(p)["Country"]
    asked = []
    p.expose_function("ask", lambda req: asked.append(req) or OPEN_AND_CHOOSE)
    res = p.evaluate("([f]) => __jc.fill.fixField(f, 'Canada', (r) => window.ask(r), {attempts: ['generic fill: nope']})", [f])
    assert res == {"id": f["id"], "ok": True, "got": "Canada"}
    assert len(asked) == 1 and asked[0]["attempts"] == ["generic fill: nope"] and asked[0]["target"] == "Canada"
    assert len(asked[0]["html"]) <= 8000 and "aria-haspopup" in asked[0]["html"]
    assert p.evaluate("getComputedStyle(document.getElementById('input-4')).outlineColor") == AMBER


def test_fix_field_gives_up_after_two_rounds(page_for):
    p = page_for("workday_step.html")
    f = fields(p)["Country"]
    calls = []
    p.expose_function("ask", lambda req: calls.append(req) or [{"do": "click", "selector": "button[aria-haspopup=listbox]"},
                                                              {"do": "key", "selector": "button[aria-haspopup=listbox]", "key": "Escape"}])
    res = p.evaluate("([f]) => __jc.fill.fixField(f, 'Canada', (r) => window.ask(r))", [f])
    assert res["ok"] is False and res["error"] == "value did not stick"
    assert len(calls) == 2 and "round 1" in calls[1]["attempts"][0]
    assert p.evaluate("getComputedStyle(document.getElementById('input-4')).outlineColor") == RED


def test_fix_field_refuses_consent_target(page_for):
    p = page_for("workday_step.html")
    f = fields(p)["Country"]
    p.expose_function("ask", lambda req: [])
    res = p.evaluate("([f]) => __jc.fill.fixField(f, 'I agree', (r) => window.ask(r))", [f])
    assert res["error"] == "refused"
