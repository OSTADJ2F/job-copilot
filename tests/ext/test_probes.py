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
]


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
