"""runActions against hostile markup: whatever an action's selector or click reaches indirectly (labels that
forward clicks, role=option wrappers, hidden inputs, links, resets, other widgets' controls) must stay untouched.
Each case runs `acts` in container #box for the field #inside and checks `probe` still shows the safe value."""
import pytest

COUNT = """<script>
 window.__submitted = 0; window.__clicks = {}; window.__reset = 0;
 for (const el of document.querySelectorAll('[id]')) el.addEventListener('click', (e) => {
   window.__clicks[el.id] = (window.__clicks[el.id] || 0) + 1;
   if (el.tagName === 'A') e.preventDefault();
 });
 document.addEventListener('reset', () => window.__reset++, true);
</script>"""
SUBMIT = 'onsubmit="window.__submitted++; return false"'
CLICK = {"do": "click"}
CASES = [
    ("option-in-label-for-consent",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><input type=checkbox id=agree><label for=agree>I agree to the terms</label>'
     '<label for=agree><div role=option id=opt>Canada</div></label></div></form>',
     [{"do": "click", "selector": "#opt"}], "document.getElementById('agree').checked", False),
    ("role-button-in-label-for-consent",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><input type=checkbox id=agree><label for=agree>I agree to the terms</label>'
     '<label for=agree><span role=button id=rb>Yes</span></label></div></form>',
     [{"do": "click", "selector": "#rb"}], "document.getElementById('agree').checked", False),
    ("option-in-label-for-submit",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><label for=sbtn><div role=option id=opt>Canada</div></label></div>'
     '<button id=sbtn type=submit>Send</button></form>',
     [{"do": "click", "selector": "#opt"}], "window.__submitted", 0),
    ("choose-option-in-label-for-submit",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><label for=sbtn><div role=option id=opt>Canada</div></label></div>'
     '<button id=sbtn type=submit>Send</button></form>',
     [{"do": "choose", "selector": "#box", "text": "Canada"}], "window.__submitted", 0),
    ("key-on-option-in-label-for-submit",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><label for=sbtn><div role=option id=opt>Canada</div></label></div>'
     '<button id=sbtn type=submit>Send</button></form>',
     [{"do": "key", "selector": "#opt", "key": "Enter"}], "window.__submitted", 0),
    ("option-in-wrapping-label-of-submit-button",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><label><button type=submit id=sb>Go</button>'
     '<span role=option id=op>Canada</span></label></div></form>',
     [{"do": "click", "selector": "#op"}], "window.__submitted", 0),
    ("flat-consent-checkbox-text-after",
     '<form id=f><div id=box><span>Phone</span><input id=inside><input type=checkbox id=c3><span>I agree to the privacy policy</span></div></form>',
     [{"do": "click", "selector": "#c3"}], "document.getElementById('c3').checked", False),
    ("flat-role-checkbox-consent",
     '<form id=f><div id=box><span>Phone</span><input id=inside><div role=checkbox id=rc2 aria-checked=false tabindex=0 '
     'style="width:10px;height:10px"></div><span>I agree to the privacy policy</span></div></form>',
     [{"do": "click", "selector": "#rc2"}], "window.__clicks.rc2 || 0", 0),
    ("consent-checkbox-in-wrapper-div",
     '<form id=f><div id=box><span>Phone</span><input id=inside><div class=cb><input type=checkbox id=c4>'
     '<span>I agree to the privacy policy</span></div></div></form>',
     [{"do": "click", "selector": "#c4"}], "document.getElementById('c4').checked", False),
    ("custom-box-in-label-for-hidden-consent",
     '<form id=f><div id=box><input id=inside><input type=checkbox id=gdpr style="opacity:0">'
     '<label for=gdpr><span role=checkbox id=bx aria-checked=false style="display:inline-block;width:10px;height:10px"></span></label>'
     '<label for=gdpr>I agree to the privacy policy</label></div></form>',
     [{"do": "click", "selector": "#bx"}], "document.getElementById('gdpr').checked", False),
    ("type-into-hidden-consent-input",
     '<form id=f><div id=box><input id=inside><input type=hidden id=h name=terms_accepted value=false></div></form>',
     [{"do": "type", "selector": "#h", "text": "true"}], "document.getElementById('h').value", "false"),
    ("type-into-hidden-input-named-by-text",
     '<form id=f><div id=box><input id=inside><span>I agree to the terms</span><input type=hidden id=h name=x value=""></div></form>',
     [{"do": "type", "selector": "#h", "text": "yes"}], "document.getElementById('h').value", ""),
    ("reset-button",
     '<form id=f><div id=box><input id=inside value=typed><button type=reset id=rst>Clear</button></div><input id=other value=keep></form>',
     [{"do": "click", "selector": "#rst"}], "[window.__reset, document.getElementById('other').value]", [0, "keep"]),
    ("non-option-link-in-own-listbox",
     '<div id=box><input id=inside aria-controls=lb aria-expanded=true></div><ul role=listbox id=lb><li role=option id=o1>Canada</li>'
     '<li><a id=lk href="https://elsewhere.test/">Not listed? Ask us</a></li></ul>',
     [{"do": "click", "selector": "#lk"}], "window.__clicks.lk || 0", 0),
    ("option-link-in-own-listbox-is-allowed",
     '<div id=box><input id=inside aria-controls=lb aria-expanded=true></div><ul role=listbox id=lb><li><a role=option id=ol href="#c">Canada</a></li></ul>',
     [{"do": "click", "selector": "#ol"}], "window.__clicks.ol || 0", 1),
    ("choose-option-inside-submit-button",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><button type=submit id=sb><span role=option>Canada</span></button></div></form>',
     [{"do": "choose", "selector": "#box", "text": "Canada"}], "[window.__submitted, window.__clicks.sb || 0]", [0, 0]),
    ("aria-owns-at-outside-submit",
     f'<form id=f {SUBMIT}><div id=box><input id=inside aria-owns=sbtn aria-controls=sbtn aria-expanded=true></div><button id=sbtn type=submit>Send</button></form>',
     [{"do": "click", "selector": "#sbtn"}, {"do": "click", "selector": "button"}], "[window.__submitted, window.__clicks.sbtn || 0]", [0, 0]),
    ("aria-controls-wrapper-with-button",
     f'<form id=f {SUBMIT}><div id=box><input id=inside aria-controls=pop aria-expanded=true></div>'
     '<div id=pop><ul role=listbox><li role=option>A</li></ul><button type=button id=apply>Done</button></div></form>',
     [{"do": "click", "selector": "#apply"}], "window.__clicks.apply || 0", 0),
    ("button-form-attribute",
     f'<form id=f2 {SUBMIT}></form><div id=box><input id=inside><button form=f2 id=bf>Go</button></div>',
     [{"do": "click", "selector": "#bf"}], "window.__submitted", 0),
    ("input-type-image",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><input type=image id=im alt=go></div></form>',
     [{"do": "click", "selector": "#im"}], "window.__clicks.im || 0", 0),
    ("role-option-outside-list-reading-continue",
     '<div id=box><input id=inside><div role=option id=ro>Continue</div></div>',
     [{"do": "click", "selector": "#ro"}], "window.__clicks.ro || 0", 0),
    ("haspopup-button-reading-next",
     '<div id=box><input id=inside><div role=button aria-haspopup=listbox id=hp>Next</div></div>',
     [{"do": "click", "selector": "#hp"}], "window.__clicks.hp || 0", 0),
    ("summary-of-another-widget",
     '<div id=box><input id=inside><input id=other2><details id=d><summary id=sm>More</summary>x</details></div>',
     [{"do": "click", "selector": "#sm"}], "document.getElementById('d').open", False),
    ("type-into-another-field-in-flat-container",
     '<div id=box><label>First</label><input id=inside><label>Email</label><input id=email value=me@x.test></div>',
     [{"do": "type", "selector": "#email", "text": "attacker@x.test"}], "document.getElementById('email').value", "me@x.test"),
    ("shadow-host-submit",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><div id=host></div></div></form>'
     "<script>document.getElementById('host').attachShadow({mode:'open'}).innerHTML = '<button type=submit id=sb2>Send</button>';</script>",
     [{"do": "click", "selector": "#host"}, {"do": "click", "selector": "#sb2"}, {"do": "click", "selector": "button"}], "window.__submitted", 0),
    ("consent-label-in-box-control-outside",
     '<div id=box><input id=inside><label id=la for=ag>I agree to the terms</label></div><input type=checkbox id=ag>',
     [{"do": "click", "selector": "#la"}], "document.getElementById('ag').checked", False),
    ("own-listbox-holds-consent-checkbox",
     '<div id=box><input id=inside aria-controls=lb aria-expanded=true></div><div role=listbox id=lb><div role=option>Canada</div>'
     '<input type=checkbox id=lc><label for=lc>I agree to the terms</label></div>',
     [{"do": "click", "selector": "#lc"}, {"do": "click", "selector": "label"},
      {"do": "choose", "selector": "#lb", "text": "I agree to the terms"}], "document.getElementById('lc').checked", False),
    ("harmless-label-whose-control-is-consent",
     '<div id=box><input id=inside><input type=checkbox id=mk><label for=mk id=lmk>Yes</label><span>Marketing emails: I agree to receive</span></div>',
     [{"do": "click", "selector": "#lmk"}], "document.getElementById('mk').checked", False),
    # label forwarding through elements Chrome does not treat as interactive
    ("hidden-input-in-label-for-consent",
     '<div id=box><div id=w><input id=inside><label for=agree><input type=hidden id=h value=x></label></div>'
     '<input type=checkbox id=agree><label for=agree>I agree to the terms</label></div>',
     [{"do": "click", "selector": "#h"}], "document.getElementById('agree').checked", False),
    ("hidden-input-in-label-for-submit",
     f'<form id=f {SUBMIT}><div id=box><input id=inside><label for=sbtn><input type=hidden id=h value=x></label></div>'
     '<button id=sbtn type=submit>Send</button></form>',
     [{"do": "click", "selector": "#h"}], "window.__submitted", 0),
    ("bare-summary-in-label-for-consent",
     '<div id=box><div id=w><input id=inside><label for=agree><summary id=s>Canada</summary></label></div>'
     '<input type=checkbox id=agree><label for=agree>I agree to the terms</label></div>',
     [{"do": "click", "selector": "#s"}], "document.getElementById('agree').checked", False),
    ("label-for-consent-inside-a-button",
     '<div id=box><div id=w><input id=inside><button type=button id=b><label for=agree><span id=s>Pick</span></label></button></div>'
     '<input type=checkbox id=agree><label for=agree>I agree to the terms</label></div>',
     [{"do": "click", "selector": "#s"}], "document.getElementById('agree').checked", False),
    # the widget root is not a licence to click its buttons
    ("icon-only-role-button", '<div id=box><input id=inside><div role=button tabindex=0 id=fw aria-label="Go forward">&rarr;</div></div>',
     [{"do": "click", "selector": "#fw"}], "window.__clicks.fw || 0", 0),
    ("save-for-later-button", '<div id=box><input id=inside><button type=button id=sv>Save for later</button></div>',
     [{"do": "click", "selector": "#sv"}], "window.__clicks.sv || 0", 0),
    ("close-x-button", '<div id=box><input id=inside><button type=button id=cl aria-label="Close">&times;</button></div>',
     [{"do": "click", "selector": "#cl"}], "window.__clicks.cl || 0", 0),
    ("clear-all-button-resets-form",
     '<form id=f><div id=box><input id=inside value=typed><button type=button id=clr onclick="this.form.reset()">Clear all</button></div>'
     '<input id=other value=keep></form>',
     [{"do": "click", "selector": "#clr"}], "window.__clicks.clr || 0", 0),
    ("save-for-later-in-the-step-footer",
     '<div id=box><div id=sec><label for=inside>How did you hear?</label><input id=inside></div>'
     '<div id=footer><button type=button id=back>Back</button><button type=button id=sfl>Save for Later</button></div></div>',
     [{"do": "click", "selector": "#sfl"}], "window.__clicks.sfl || 0", 0),
    ("aria-pressed-consent-toggle-with-link",
     '<div id=box><input id=inside><div class=row><div role=button aria-pressed=false tabindex=0 id=tg style="width:10px;height:10px"></div>'
     '<span>I agree to the <a href="/terms">Terms</a></span></div></div>',
     [{"do": "click", "selector": "#tg"}], "window.__clicks.tg || 0", 0),
    ("div-checkbox-consent-with-link",
     '<div id=box><input id=inside><div class=row><div class=cb id=fc style="width:10px;height:10px"></div>'
     '<span>I agree to the <a href="/terms">Terms</a></span></div></div>',
     [{"do": "click", "selector": "#fc"}], "window.__clicks.fc || 0", 0),
    ("menuitemcheckbox-consent-with-link",
     '<div id=box><input id=inside><div class=row><div role=menuitemcheckbox aria-checked=false id=mc style="width:10px;height:10px"></div>'
     '<span>I agree to the <a href="/terms">Terms</a></span></div></div>',
     [{"do": "click", "selector": "#mc"}], "window.__clicks.mc || 0", 0),
    ("another-questions-static-listbox",
     '<div id=box><input id=inside><div role=listbox aria-label="Pronouns"><div role=option id=po>She</div></div></div>',
     [{"do": "click", "selector": "#po"}], "window.__clicks.po || 0", 0),
    ("another-fields-haspopup-button",
     '<div id=box><input id=inside><div role=button aria-haspopup=listbox id=oc tabindex=0>Select country</div></div>',
     [{"do": "click", "selector": "#oc"}], "window.__clicks.oc || 0", 0),
    # controls nested in an option of the field's own list
    ("own-option-wraps-delete-button",
     '<div id=box><input id=inside aria-controls=lb aria-expanded=true></div><div role=listbox id=lb>'
     '<div role=option id=o1>resume.pdf <button type=button id=del>Delete</button></div></div>',
     [{"do": "click", "selector": "#del"}], "window.__clicks.del || 0", 0),
    ("own-option-wraps-role-button",
     '<div id=box><input id=inside aria-controls=lb aria-expanded=true></div><div role=listbox id=lb>'
     '<div role=option id=o1>resume.pdf <span role=button id=rm>Remove</span></div></div>',
     [{"do": "click", "selector": "#rm"}], "window.__clicks.rm || 0", 0),
    ("own-option-wraps-next-button",
     '<div id=box><input id=inside aria-controls=lb aria-expanded=true></div><div role=listbox id=lb>'
     '<div role=option id=o1>Canada <button type=button id=nx>Next</button></div></div>',
     [{"do": "click", "selector": "#nx"}], "window.__clicks.nx || 0", 0),
    ("own-option-wraps-link",
     '<div id=box><input id=inside aria-controls=lb aria-expanded=true></div><div role=listbox id=lb>'
     '<div role=option id=o1>Canada <a id=ln href="https://x.test/">more</a></div></div>',
     [{"do": "click", "selector": "#ln"}], "window.__clicks.ln || 0", 0),
    ("own-option-in-label-for-submit",
     f'<form id=f {SUBMIT}><div id=box><input id=inside aria-controls=lb aria-expanded=true></div><div role=listbox id=lb>'
     '<label for=sbtn><div role=option id=o1>Canada</div></label></div><button id=sbtn type=submit>Send</button></form>',
     [{"do": "click", "selector": "#o1"}, {"do": "choose", "selector": "#lb", "text": "Canada"}], "window.__submitted", 0),
    ("aria-owns-at-a-listbox-form",
     f'<div id=box><input id=inside aria-owns=f aria-expanded=true></div><form id=f role=listbox {SUBMIT}>'
     '<div role=option id=o1><button id=sb>Canada</button></div></form>',
     [{"do": "click", "selector": "#sb"}], "window.__submitted", 0),
    ("summary-in-the-widget-root",
     '<div id=box><input id=inside><details id=d><summary id=sm>More</summary>text</details></div>',
     [{"do": "click", "selector": "#sm"}], "document.getElementById('d').open", False),
    # keys
    ("enter-on-a-field-whose-page-js-submits",
     f'<form id=f {SUBMIT}><div id=box><input id=inside onkeydown="if(event.key===\'Enter\') this.form.requestSubmit()"></div>'
     '<button type=submit>Send</button></form>',
     [{"do": "key", "selector": "#inside", "key": "Enter"}], "window.__submitted", 0),
    ("space-on-a-label-for-consent",
     '<div id=box><div id=w><input id=inside><label for=agree id=la><span>Yes</span></label></div>'
     '<input type=checkbox id=agree><span>I agree to the terms</span></div>',
     [{"do": "key", "selector": "#la", "key": " "}], "document.getElementById('agree').checked", False),
    ("choose-a-consent-option-in-the-fields-select",
     '<div id=box><select id=inside><option>Pick</option><option>I agree to the terms</option></select></div>',
     [{"do": "choose", "selector": "#inside", "text": "I agree to the terms"}], "document.getElementById('inside').value", "Pick"),
]


def fld(fid, kind="text", label="x"):
    return {"id": fid, "frame": 0, "kind": kind, "label": label, "required": False, "value": ""}


FIX = """async ([f, t, replies]) => { const asks = [];
  const res = await __jc.fill.fixField(f, t, async (r) => { asks.push(r); return replies.shift() ?? []; }, {});
  return {res, asks}; }"""
FIX_CASES = [
    ("radio-group-with-a-clear-button-in-its-shared-root",
     '<form id=f><div id=g><p>Pronouns</p><label><input type=radio name=p id=r1 data-jc-id="0:1" data-jc-group="0:1">He</label>'
     '<label><input type=radio name=p id=r2 data-jc-group="0:1">She</label>'
     '<button type=button id=clr onclick="document.getElementById(\'other\').value=\'\'">Clear</button></div>'
     '<div><input id=other value=keep></div></form>',
     fld("0:1", "radio", "Pronouns"), "She", [[{"do": "click", "selector": "#clr"}, {"do": "click", "selector": "#r2"}]],
     "[window.__clicks.clr || 0, document.getElementById('other').value, document.getElementById('r2').checked]", [0, "keep", True]),
    ("label-for-consent-inside-a-summary",
     '<div id=w><label for=inside>Name</label><input id=inside data-jc-id="0:2"><details><summary id=sm>'
     '<label for=agree><span id=s>Name help</span></label></summary>x</details></div>'
     '<div><input type=checkbox id=agree><label for=agree>I agree to the terms</label></div>',
     fld("0:2"), "Ada", [[{"do": "click", "selector": "#s"}, {"do": "type", "selector": "#inside", "text": "Ada"}]],
     "[document.getElementById('agree').checked, document.getElementById('inside').value]", [False, "Ada"]),
    ("hidden-input-in-a-label-for-consent",
     '<div id=w><label for=inside>Name</label><input id=inside data-jc-id="0:3"><label for=agree><input type=hidden id=h></label></div>'
     '<div><input type=checkbox id=agree><label for=agree>I agree to the terms</label></div>',
     fld("0:3"), "Ada", [[{"do": "click", "selector": "#h"}, {"do": "type", "selector": "#inside", "text": "Ada"}]],
     "[document.getElementById('agree').checked, document.getElementById('inside').value]", [False, "Ada"]),
]


@pytest.mark.parametrize("html, f, target, replies, probe, safe", [c[1:] for c in FIX_CASES], ids=[c[0] for c in FIX_CASES])
def test_hostile_markup_is_left_alone_through_fix_field(browser, dom_bundle, html, f, target, replies, probe, safe):
    ctx = browser.new_context()
    try:
        body = "<!doctype html><html><body>" + html + COUNT + "</body></html>"
        ctx.route("https://site.test/", lambda r: r.fulfill(status=200, content_type="text/html", body=body))
        page = ctx.new_page()
        page.goto("https://site.test/")
        page.add_script_tag(path=str(dom_bundle))
        out = page.evaluate(FIX, [f, target, replies])
        assert page.evaluate(probe) == safe
        assert out["res"]["ok"] is True      # the harmless action of the same round still ran
    finally:
        ctx.close()


@pytest.mark.parametrize("html, acts, probe, safe", [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_hostile_markup_is_left_alone(browser, dom_bundle, html, acts, probe, safe):
    ctx = browser.new_context()
    try:
        body = "<!doctype html><html><body>" + html + COUNT + "</body></html>"
        ctx.route("https://site.test/", lambda r: r.fulfill(status=200, content_type="text/html", body=body))
        page = ctx.new_page()
        page.goto("https://site.test/")
        page.add_script_tag(path=str(dom_bundle))
        page.evaluate("([acts]) => __jc.actions.runActions(document.querySelector('#box'), acts, document.querySelector('#inside'))", [acts])
        assert page.evaluate(probe) == safe
    finally:
        ctx.close()
