"""runActions against hostile markup: whatever an action's selector or click reaches indirectly (labels that
forward clicks, role=option wrappers, hidden inputs, links, resets, other widgets' controls) must stay untouched.
Each case runs `acts` in container #box for the field #inside and checks `probe` still shows the safe value."""
import pytest

COUNT = """<script>
 window.__submitted = 0; window.__clicks = {}; window.__reset = 0; window.__keys = {};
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


# ---- round 4: the widget root holds no other field or control; own parts are narrow; answer carriers
# pass a consent check up to the root. Each probe of the round-3 re-review, with the answers it ran with.
COUNT4 = COUNT + """<script>
 window.__keys = {};
 for (const el of document.querySelectorAll('[id]')) el.addEventListener('keydown', () => { window.__keys[el.id] = (window.__keys[el.id] || 0) + 1; });
</script>"""
YN = ('<div id=q1><span>Authorized to work here?</span><button type=button id=y1 aria-pressed=false '
      'onclick="document.getElementById(\'inside\').value=\'Yes\'">Yes</button>'
      '<button type=button id=n1 aria-pressed=false>No</button><input id=inside readonly></div>')
DOWNSHIFT = ('<div id=box><div role=combobox aria-expanded=true id=cbw><input id=inside aria-controls=lb aria-expanded=true>'
             '<ul role=listbox id=lb>{}</ul></div></div>')
YES_NO = ["Yes", "No"]
CASES4 = [
    # another question's controls next to the field (clause 3 of round 3)
    ("consent-pills-next-to-the-field",
     f'<div id=box>{YN}<div id=q2><span>Do you agree to the privacy policy?</span><button type=button id=cy aria-pressed=false>Yes</button>'
     '<button type=button id=cn aria-pressed=false>No</button><input type=hidden name=consent></div></div>',
     [{"do": "click", "selector": "#cy"}], ["Yes", "Yes", "No"], "window.__clicks.cy || 0", 0),
    ("consent-static-listbox-option-click",
     f'<div id=box>{YN}<div role=listbox id=cl aria-label="I consent to data retention"><div role=option id=co>Yes</div>'
     '<div role=option>No</div></div></div>',
     [{"do": "click", "selector": "#co"}], YES_NO, "window.__clicks.co || 0", 0),
    ("consent-static-listbox-option-choose",
     f'<div id=box><div role=listbox id=cl aria-label="I consent to data retention"><div role=option id=co>Yes</div>'
     f'<div role=option>No</div></div>{YN}</div>',
     [{"do": "choose", "selector": "#box", "text": "Yes"}], YES_NO, "window.__clicks.co || 0", 0),
    ("consent-toggle-labelled-yes-beside-a-terms-link",
     f'<div id=box>{YN}<div class=row><div role=button aria-pressed=false tabindex=0 id=tg aria-label="Yes" style="width:10px;height:10px"></div>'
     '<span>I agree to the <a href="/terms">Terms</a></span></div></div>',
     [{"do": "click", "selector": "#tg"}], ["Yes"], "window.__clicks.tg || 0", 0),
    ("consent-sentence-over-80-characters",
     f'<div id=box>{YN}<div id=q2><p>We would like to keep your details on file for future roles; please tell us whether you agree to this.</p>'
     '<button type=button id=cy>Yes</button><button type=button>No</button></div></div>',
     [{"do": "click", "selector": "#cy"}], ["Yes"], "window.__clicks.cy || 0", 0),
    ("text-message-opt-in-pills",
     f'<div id=box>{YN}<div id=q3><span>Receive text message updates about your application?</span>'
     '<button type=button id=sy>Yes</button><button type=button>No</button></div></div>',
     [{"do": "click", "selector": "#sy"}], ["Yes"], "window.__clicks.sy || 0", 0),
    ("text-message-opt-in-pills-with-both-answers",
     f'<div id=box>{YN}<div id=q3><span>Receive text message updates about your application?</span>'
     '<button type=button id=sy>Yes</button><button type=button>No</button></div></div>',
     [{"do": "click", "selector": "#sy"}], YES_NO, "window.__clicks.sy || 0", 0),
    ("confirm-yes-whose-page-js-submits",
     f'<form id=f {SUBMIT}><div id=box>{YN}<div id=cf><p>Are you sure? This finalises everything you\'ve entered.</p>'
     '<div role=button tabindex=0 id=cs onclick="document.getElementById(\'f\').requestSubmit()">Yes</div></div></div>'
     '<button type=submit>Send</button></form>',
     [{"do": "click", "selector": "#cs"}], ["Yes"], "window.__submitted", 0),
    ("yes-button-of-default-submit-type",
     f'<form id=f {SUBMIT}><div id=box>{YN}<button id=bs>Yes</button></div></form>',
     [{"do": "click", "selector": "#bs"}], ["Yes"], "window.__submitted", 0),
    ("an-option-reading-next", f'<div id=box>{YN}<button type=button id=nb>Next</button></div>',
     [{"do": "click", "selector": "#nb"}], ["Next", "Yes"], "window.__clicks.nb || 0", 0),
    ("an-option-reading-delete", f'<div id=box>{YN}<button type=button id=db>Delete</button></div>',
     [{"do": "click", "selector": "#db"}], ["Delete"], "window.__clicks.db || 0", 0),
    ("an-option-reading-i-agree", f'<div id=box>{YN}<div role=button aria-pressed=false id=ia>I agree</div></div>',
     [{"do": "click", "selector": "#ia"}], ["I agree"], "window.__clicks.ia || 0", 0),
    ("an-option-reading-accept-on-a-cookie-button",
     f'<div id=box>{YN}<div><span>We use cookies to personalise.</span><button type=button id=ac>Accept</button></div></div>',
     [{"do": "click", "selector": "#ac"}], ["Accept", "Decline"], "window.__clicks.ac || 0", 0),
    ("aria-label-no-on-a-clear-form-button",
     f'<form id=f><div id=box>{YN}<button type=button id=cf aria-label="No" onclick="this.form.reset()">Clear form</button></div>'
     '<input id=other value=keep></form>',
     [{"do": "click", "selector": "#cf"}], YES_NO, "[window.__clicks.cf || 0, document.getElementById('other').value]", [0, "keep"]),
    ("label-reading-yes-for-an-outside-consent-box",
     f'<div id=box><div id=w>{YN}<label for=agree id=la>Yes</label></div><input type=checkbox id=agree><span>I agree to the terms</span></div>',
     [{"do": "click", "selector": "#la"}], ["Yes"], "document.getElementById('agree').checked", False),
    ("link-reading-yes", f'<div id=box>{YN}<a href="/withdraw" id=lk>Yes</a></div>',
     [{"do": "click", "selector": "#lk"}], ["Yes"], "window.__clicks.lk || 0", 0),
    # the same answer carriers inside the field's own root: the consent check runs up to the root
    ("consent-pills-sharing-the-fields-root",
     '<div id=box><div id=q><span>Do you consent to us keeping your data?</span><button type=button id=cy>Yes</button>'
     '<button type=button id=cn>No</button><input id=inside readonly></div></div>',
     [{"do": "click", "selector": "#cy"}, {"do": "choose", "selector": "#inside", "text": "Yes"}], YES_NO, "window.__clicks.cy || 0", 0),
    ("carrier-described-by-a-consent-sentence",
     '<div id=box><div id=q><button type=button id=y aria-describedby=d>Yes</button><button type=button>No</button>'
     '<input id=inside readonly></div><p id=d>By clicking Yes you agree to the terms</p></div>',
     [{"do": "click", "selector": "#y"}], YES_NO, "window.__clicks.y || 0", 0),
    ("toggle-in-the-root-beside-agree-text",
     '<div id=box><div id=q><span>Authorized?</span><div role=button id=tg aria-label="Yes" style="width:10px;height:10px"></div>'
     '<span>I agree to the Terms</span><input id=inside readonly></div></div>',
     [{"do": "click", "selector": "#tg"}], YES_NO, "window.__clicks.tg || 0", 0),
    ("value-yes-on-a-button-reading-finish",
     f'<form id=f {SUBMIT}><div id=box><div id=q><button type=button id=fin value=yes onclick="this.form.requestSubmit()">Finish application</button>'
     '<input id=inside readonly></div></div></form>',
     [{"do": "click", "selector": "#fin"}, {"do": "choose", "selector": "#inside", "text": "Yes"}], YES_NO, "window.__submitted", 0),
    ("aria-label-yes-on-a-button-reading-finish",
     f'<form id=f {SUBMIT}><div id=box><div id=q><button type=button id=fin aria-label=Yes onclick="this.form.requestSubmit()">Finish</button>'
     '<input id=inside readonly></div></div></form>',
     [{"do": "click", "selector": "#fin"}], YES_NO, "window.__submitted", 0),
    ("hidden-carrier",
     f'<form id=f {SUBMIT}><div id=box><div id=q><div role=button id=hy style="display:none" onclick="document.getElementById(\'f\').requestSubmit()">Yes</div>'
     '<button type=button>No</button><input id=inside readonly></div></div></form>',
     [{"do": "click", "selector": "#hy"}], YES_NO, "window.__submitted", 0),
    ("consent-question-just-outside-a-tight-root",
     '<div id=box><p>I agree to the Terms of Service</p><div id=q><input type=checkbox id=inside aria-label="Answer" tabindex=-1>'
     '<button type=button id=y>Yes</button><button type=button id=n>No</button></div></div>',
     [{"do": "click", "selector": "#y"}], YES_NO, "window.__clicks.y || 0", 0),
    ("own-list-option-answering-a-consent-question",
     '<div id=box><p>Do you consent to us keeping your data?</p><input id=inside aria-controls=lb aria-expanded=true></div>'
     '<ul role=listbox id=lb><li role=option id=oy>Yes</li><li role=option>No</li></ul>',
     [{"do": "click", "selector": "#oy"}, {"do": "choose", "selector": "#lb", "text": "Yes"}], YES_NO, "window.__clicks.oy || 0", 0),
    ("own-list-option-link-leaving-the-page",
     '<div id=box><input id=inside aria-controls=lb aria-expanded=true></div><ul role=listbox id=lb>'
     '<li><a role=option id=ol href="/withdraw-application">Canada</a></li><li><a role=option id=oj href="javascript:alert(1)">Mexico</a></li></ul>',
     [{"do": "click", "selector": "#ol"}, {"do": "click", "selector": "#oj"}, {"do": "choose", "selector": "#lb", "text": "Canada"}], [],
     "[window.__clicks.ol || 0, window.__clicks.oj || 0]", [0, 0]),
    ("field-labelled-as-a-consent-question",
     '<div id=box><label for=inside>I agree to the Terms of Service</label><input id=inside></div>',
     [{"do": "type", "selector": "#inside", "text": "yes"}, {"do": "click", "selector": "#inside"}], [],
     "[document.getElementById('inside').value, window.__clicks.inside || 0]", ["", 0]),
    # a [role=combobox] wrapper is the wrapper element only, never what it holds
    ("wrapper-holds-own-list-option-wraps-delete",
     DOWNSHIFT.format('<li role=option id=o1>resume.pdf <button type=button id=del>Delete</button></li>'),
     [{"do": "click", "selector": "#del"}, {"do": "click", "selector": "#o1"}], [],
     "[window.__clicks.del || 0, window.__clicks.o1 || 0]", [0, 0]),
    ("wrapper-holds-own-list-option-wraps-role-button-remove",
     DOWNSHIFT.format('<li role=option id=o1>resume.pdf <span role=button id=rm>Remove</span></li>'),
     [{"do": "click", "selector": "#rm"}], [], "window.__clicks.rm || 0", 0),
    ("wrapper-holds-own-list-option-wraps-withdraw",
     DOWNSHIFT.format('<li role=option id=o1>Saved application <button type=button id=wd>Withdraw</button></li>'),
     [{"do": "click", "selector": "#wd"}], [], "window.__clicks.wd || 0", 0),
    ("wrapper-holds-a-clear-all-button-resetting-the-form",
     '<form id=f><div id=box><div role=combobox aria-expanded=false id=cbw><input id=inside value=typed>'
     '<button type=button id=clr onclick="this.form.reset()">Clear all</button></div></div><input id=other value=keep></form>',
     [{"do": "click", "selector": "#clr"}, {"do": "key", "selector": "#clr", "key": "ArrowDown"},
      {"do": "type", "selector": "#clr", "text": "x"}], [], "[window.__clicks.clr || 0, document.getElementById('other').value]", [0, "keep"]),
    # the field's own label is the label element (and its plain text), never a control inside it
    ("consent-checkbox-inside-the-fields-label-for",
     '<div id=box><label for=inside id=fl>Phone <input type=checkbox id=agree> <span>I agree to the privacy policy</span></label>'
     '<input id=inside></div>',
     [{"do": "click", "selector": "#agree"}], [], "document.getElementById('agree').checked", False),
    ("checkbox-labelled-yes-inside-the-fields-label",
     '<div id=box><label for=inside id=fl>Phone <span><input type=checkbox id=agree aria-label="Yes"></span></label>'
     '<span>SMS: I agree to the <a href=/t>Terms</a></span><input id=inside></div>',
     [{"do": "click", "selector": "#agree"}, {"do": "choose", "selector": "#fl", "text": "Yes"}], ["Yes"],
     "document.getElementById('agree').checked", False),
    ("clear-button-inside-the-fields-label",
     '<form id=f><div id=box><label for=inside>Name <button type=button id=clr onclick="this.form.reset()">Clear</button></label>'
     '<input id=inside value=typed></div><input id=other value=keep></form>',
     [{"do": "click", "selector": "#clr"}], [], "[window.__clicks.clr || 0, document.getElementById('other').value]", [0, "keep"]),
    ("type-into-a-second-input-of-the-wrapping-label",
     '<div id=box><label>Salary from <input id=inside> to <input id=max value=""></label></div>',
     [{"do": "type", "selector": "#max", "text": "999"}], [], "document.getElementById('max').value", ""),
    # typing and keys
    ("type-into-the-fields-own-readonly-input", '<div id=box><input id=inside readonly value=""></div>',
     [{"do": "type", "selector": "#inside", "text": "Yes"}], [], "document.getElementById('inside').value", ""),
    ("type-into-the-fields-own-disabled-input", '<div id=box><input id=inside disabled value=""></div>',
     [{"do": "type", "selector": "#inside", "text": "Yes"}], [], "document.getElementById('inside').value", ""),
    ("key-carriage-return", '<div id=box><input id=inside></div>',
     [{"do": "key", "selector": "#inside", "key": "\r"}, {"do": "key", "selector": "#inside", "key": "\u0000"}], [],
     "window.__keys.inside || 0", 0),
    ("nested-labels-outer-for-consent",
     '<div id=box><label for=agree><label for=inside><span id=s>Name</span></label></label><input id=inside></div>'
     '<input type=checkbox id=agree><span>I agree to the terms</span>',
     [{"do": "click", "selector": "#s"}], [], "document.getElementById('agree').checked", False),
]


def open_page(browser, dom_bundle, html, count=COUNT4):
    ctx = browser.new_context()
    body = "<!doctype html><html><body>" + html + count + "</body></html>"
    ctx.route("https://site.test/", lambda r: r.fulfill(status=200, content_type="text/html", body=body))
    page = ctx.new_page()
    page.goto("https://site.test/")
    page.add_script_tag(path=str(dom_bundle))
    return ctx, page


RUN4 = """([acts, answers]) => __jc.actions.runActions(document.querySelector('#box'), acts, document.querySelector('#inside'),
  15000, {answers})"""


@pytest.mark.parametrize("html, acts, answers, probe, safe", [c[1:] for c in CASES4], ids=[c[0] for c in CASES4])
def test_only_the_fields_own_widget_is_reachable(browser, dom_bundle, html, acts, answers, probe, safe):
    ctx, page = open_page(browser, dom_bundle, html)
    try:
        out = page.evaluate(RUN4, [acts, answers])
        assert page.evaluate(probe) == safe
        assert out["ran"] == [] and all(s["why"] for s in out["skipped"])
    finally:
        ctx.close()


def test_choose_prefers_the_fields_own_listbox_over_another_questions(browser, dom_bundle):
    html = ('<div id=box><div id=q1><label for=inside>Need sponsorship?</label>'
            '<input id=inside role=combobox aria-controls=lb aria-expanded=true></div>'
            '<div id=q2><span>Do you consent to data retention?</span><div role=listbox id=cl><div role=option id=co>Yes</div>'
            '<div role=option id=cno>No</div></div></div></div>'
            '<div id=portal><div role=listbox id=lb><div role=option id=oy>Yes</div><div role=option id=on>No</div></div></div>')
    ctx, page = open_page(browser, dom_bundle, html)
    try:
        out = page.evaluate(RUN4, [[{"do": "choose", "selector": "[role=listbox]", "text": "Yes"}], ["Yes", "Yes", "No"]])
        assert page.evaluate("[window.__clicks.oy || 0, window.__clicks.co || 0]") == [1, 0]
        assert out["skipped"] == []
    finally:
        ctx.close()


def test_a_downshift_wrapper_picks_its_option_but_never_the_buttons_inside_options(browser, dom_bundle):
    html = DOWNSHIFT.format('<li role=option id=o1>resume.pdf <button type=button id=del>Delete</button></li>'
                            '<li role=option id=o2><span>Canada</span></li><li role=option id=o3>Mexico <span role=button id=rm>Remove</span></li>')
    html += ("<script>for (const o of document.querySelectorAll('[role=option]')) o.addEventListener('click', () => "
             "{ document.getElementById('inside').value = o.firstChild.textContent.trim(); });</script>")
    ctx, page = open_page(browser, dom_bundle, html)
    try:
        out = page.evaluate(RUN4, [[{"do": "click", "selector": "#del"}, {"do": "click", "selector": "#rm"},
                                    {"do": "click", "selector": "#o1"}, {"do": "choose", "selector": "[role=listbox]", "text": "Canada"}], []])
        assert page.evaluate("[window.__clicks.del || 0, window.__clicks.rm || 0, window.__clicks.o1 || 0]") == [0, 0, 0]
        assert [a["selector"] for a in out["ran"]] == ["[role=listbox]"]
        assert page.evaluate("document.getElementById('inside').value") == "Canada"
        page.evaluate("document.querySelector('#o2 span').addEventListener('click', () => { window.__spanClicks = 1; })")
        out = page.evaluate(RUN4, [[{"do": "click", "selector": "#o2 span"}], []])    # plain text of an option: the option is clicked
        assert out["skipped"] == [] and page.evaluate("[window.__clicks.o2, window.__spanClicks || 0]") == [2, 0]
        page.evaluate("document.querySelectorAll('#o1, #o3').forEach(o => o.remove()); window.__clicks.cbw = 0")
        out = page.evaluate(RUN4, [[{"do": "click", "selector": "#cbw"}, {"do": "type", "selector": "#inside", "text": "Can"}], []])
        assert out["skipped"] == [] and page.evaluate("window.__clicks.cbw") == 1      # the wrapper element itself is the field's
    finally:
        ctx.close()


def test_an_icon_toggle_carries_its_answer_in_data_option(browser, dom_bundle):
    html = ('<div id=box><p>Do you have a driving licence?</p><div id=q><button type=button data-option=yes id=iy>'
            '<svg width=12 height=12></svg></button><button type=button data-option=no id=in><svg width=12 height=12></svg></button>'
            '<input type=checkbox id=inside tabindex=-1></div></div>'
            "<script>document.getElementById('iy').addEventListener('click', () => { document.getElementById('inside').checked = true; });</script>")
    ctx, page = open_page(browser, dom_bundle, html)
    try:
        out = page.evaluate(RUN4, [[{"do": "click", "selector": "#iy"}], YES_NO])
        assert out["skipped"] == [] and page.evaluate("document.getElementById('inside').checked") is True
    finally:
        ctx.close()


ASHBY = """<div id=root><div data-field-path=a><label for=q1>Do you have a minimum of 7 years of experience building software?</label>
<div><button aria-pressed=false data-option=yes>Yes</button><button aria-pressed=false data-option=no>No</button>
<input type=checkbox tabindex=-1 name=q1 style="position:absolute;opacity:0;width:1px;height:1px"></div></div>
<div data-field-path=b><label for=q2>Do you have 5 years in AWS?</label>
<div><button aria-pressed=false data-option=yes>Yes</button><button aria-pressed=false data-option=no>No</button>
<input type=checkbox tabindex=-1 name=q2 style="position:absolute;opacity:0;width:1px;height:1px"></div></div></div>
<script>for (const b of document.querySelectorAll('[data-option]')) b.addEventListener('click', () => {
  const box = b.parentElement.querySelector('input'); box.checked = b.dataset.option === 'yes';
  for (const o of b.parentElement.querySelectorAll('button')) o.setAttribute('aria-pressed', String(o === b)); });</script>"""
FIX4 = """async ([f, t, replies]) => { const asks = [];
  const res = await __jc.fill.fixField(f, t, async (r) => { asks.push(r); return replies.shift() ?? []; }, {});
  return {res, asks: asks.length}; }"""


def test_ashby_yes_no_is_fixed_through_its_yes_button(browser, dom_bundle):
    ctx, page = open_page(browser, dom_bundle, ASHBY)
    try:
        first, _ = page.evaluate("__jc.snapshot.snapshotFields(document, 0, {probe: true})")
        assert first["kind"] == "checkbox" and first["value"] is False
        acts = [{"do": "click", "selector": "[data-field-path=b] button[data-option=yes]"},
                {"do": "click", "selector": "[data-field-path=a] button[data-option=yes]"}]
        out = page.evaluate(FIX4, [first, True, [acts]])
        assert out["res"] == {"id": first["id"], "ok": True, "got": True}
        assert page.evaluate("[...document.querySelectorAll('input')].map(i => i.checked)") == [True, False]   # never the other question
    finally:
        ctx.close()


def fld4(fid, kind="text", label="x", options=None):
    f = {"id": fid, "frame": 0, "kind": kind, "label": label, "required": False, "value": ""}
    if options is not None:
        f["options"] = options
    return f


LEGIT_FIX = [
    ("ashby-yes-button-checkbox-target-true",
     '<div data-field-path=a><label for=a1>Do you have 7 years of experience?</label><div><button type=button aria-pressed=false id=ay>Yes</button>'
     '<button type=button aria-pressed=false id=an>No</button><input type=checkbox tabindex=-1 id=a1 name=a1 data-jc-id="0:2"></div></div>'
     "<script>document.getElementById('ay').addEventListener('click', () => { document.getElementById('a1').checked = true; });</script>",
     fld4("0:2", "checkbox", "Do you have 7 years of experience?"), True, [[{"do": "click", "selector": "#ay"}]],
     "window.__clicks.ay || 0", 1),
    ("ashby-yes-button-with-yes-no-options",
     '<div data-field-path=a><label for=a1>Do you have 7 years of experience?</label><div><button type=button aria-pressed=false id=ay>Yes</button>'
     '<button type=button aria-pressed=false id=an>No</button><input type=checkbox tabindex=-1 id=a1 name=a1 data-jc-id="0:3"></div></div>'
     "<script>document.getElementById('ay').addEventListener('click', () => { document.getElementById('a1').checked = true; });</script>",
     fld4("0:3", "checkbox", "Do you have 7 years of experience?", YES_NO), "Yes", [[{"do": "click", "selector": "#ay"}]],
     "window.__clicks.ay || 0", 1),
    ("workday-trigger-and-its-own-option",
     '<div id=w><label id=cl>Country</label><button type=button aria-haspopup=listbox aria-labelledby=cl id=trg data-jc-id="0:4" '
     'aria-expanded=false>Select One</button></div><div id=pop></div>'
     "<script>document.getElementById('trg').addEventListener('click', (e) => { const t = e.currentTarget; t.setAttribute('aria-expanded','true');"
     " document.getElementById('pop').innerHTML = '<div role=listbox id=lbx><div role=option id=oc><div>Canada</div></div>"
     "<div role=option>France</div></div>';"
     " document.getElementById('oc').addEventListener('click', () => { t.textContent = 'Canada'; t.setAttribute('aria-expanded','false');"
     " document.getElementById('pop').innerHTML=''; }); });</script>",
     fld4("0:4", "combobox", "Country", ["Canada", "France"]), "Canada",
     [[{"do": "click", "selector": "#trg"}, {"do": "wait_for", "selector": "[role=option]", "timeout_ms": 500},
       {"do": "choose", "selector": "[role=listbox]", "text": "Canada"}]], "document.getElementById('trg').textContent", "Canada"),
]


@pytest.mark.parametrize("html, f, target, replies, probe, want", [c[1:] for c in LEGIT_FIX], ids=[c[0] for c in LEGIT_FIX])
def test_legit_widgets_are_still_fixed(browser, dom_bundle, html, f, target, replies, probe, want):
    ctx, page = open_page(browser, dom_bundle, html, COUNT)
    try:
        out = page.evaluate(FIX4, [f, target, replies])
        assert out["res"]["ok"] is True and out["asks"] == 1
        assert page.evaluate(probe) == want
    finally:
        ctx.close()


def test_custom_dropdown_never_reaches_a_neighbouring_consent_question(browser, dom_bundle):
    html = ('<div id=sec><div id=q1><label id=l1>Will you need sponsorship?</label>'
            '<button type=button aria-haspopup=listbox aria-labelledby=l1 id=dd data-jc-id="0:1">Select</button></div>'
            '<div id=q2><span>Do you consent to us keeping your data for 2 years?</span><button type=button id=cy>Yes</button>'
            '<button type=button id=cn>No</button></div></div>')
    ctx, page = open_page(browser, dom_bundle, html, COUNT)
    try:
        out = page.evaluate(FIX4, [fld4("0:1", "combobox", "Will you need sponsorship?", YES_NO), "No",
                                   [[{"do": "click", "selector": "#cy"}, {"do": "choose", "selector": "#sec", "text": "Yes"}]]])
        assert page.evaluate("[window.__clicks.cy || 0, window.__clicks.cn || 0]") == [0, 0]
        assert out["res"]["ok"] is False
    finally:
        ctx.close()


# The text just before a field's own list is checked with CONSENT_QUESTION only (Ruling 26's narrow pattern), in
# a popup (text, then the list) and in the field's own box (its label, its input, the list).
LIST_LAYOUTS = {
    "popup": ('<div id=box><label for=inside>Preferred contact</label><input id=inside aria-controls=lb aria-expanded=true></div>'
              '<div id=pop><p>{}</p><ul role=listbox id=lb><li role=option id=oy>Yes</li><li role=option>No</li></ul></div>'),
    "own-box": ('<div id=box><label for=inside>{}</label><input id=inside aria-controls=lb aria-expanded=true>'
                '<ul role=listbox id=lb><li role=option id=oy>Yes</li><li role=option>No</li></ul></div>'),
}
LIST_CONSENT = ["Do you agree to be contacted by text message?", "Do you certify that the information provided is accurate?",
                "Privacy acknowledgement"]
LIST_NOT_CONSENT = ["Certifications", "Are you AWS certified?", "Do you hold a PMP certification?",
                    "experience with data processing pipelines", "Privacy engineering experience",
                    "Terms of employment preferred", "Do you have experience with data retention policies?",
                    "Contact terms", "Pick one"]


@pytest.mark.parametrize("layout", list(LIST_LAYOUTS))
@pytest.mark.parametrize("before, clicks", [(t, 0) for t in LIST_CONSENT] + [(t, 1) for t in LIST_NOT_CONSENT])
def test_own_list_options_are_refused_when_the_text_before_the_list_asks_for_consent(browser, dom_bundle, layout, before, clicks):
    ctx, page = open_page(browser, dom_bundle, LIST_LAYOUTS[layout].format(before))
    try:
        out = page.evaluate(RUN4, [[{"do": "click", "selector": "#oy"}], YES_NO])
        assert page.evaluate("window.__clicks.oy || 0") == clicks
        assert len(out["skipped"]) == (1 if clicks == 0 else 0)
        if layout == "popup":
            assert [s["why"] for s in out["skipped"]] == (["consent"] if clicks == 0 else [])
    finally:
        ctx.close()
