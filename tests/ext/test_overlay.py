"""The overlay (Task 25): one host per document, a closed shadow root that never moves the site's layout or touches its
form, and one animation-frame loop that places each anchored control, hidden when its field is covered or off screen."""
FIELDS = """<style>body { margin: 0; height: 3000px; font: 14px sans-serif; } input { display: block; width: 300px; height: 30px;
  box-sizing: border-box; margin: 10px; }</style>
<input id=a style="margin-top: 500px"><input id=b><input id=c style="position: absolute; top: 2600px">
<input id=z style="width: 0; height: 0; padding: 0; border: 0">
<div id=cover style="position: fixed; left: 0; top: 0; width: 400px; height: 2000px; background: white; display: none"></div>"""


def fields_page(page_for):
    p = page_for("plain_article.html")
    p.evaluate("(html) => { document.body.innerHTML = html; window.__boxes = {}; }", FIELDS)
    return p


TRACK = """(ids) => ids.map((id) => __jc.overlay.track({el: document.getElementById(id), side: 'inside',
  place: (b) => { window.__boxes[id] = b; }}))"""


def boxes(p, n=3):
    p.evaluate(f"() => new Promise((ok) => {{ let i = 0; const f = () => ++i >= {n} ? ok() : requestAnimationFrame(f); requestAnimationFrame(f); }})")
    return p.evaluate("window.__boxes")


def layout(p):
    return p.evaluate("""() => [[...document.querySelectorAll('input,select,textarea')].map((e) => JSON.stringify(e.getBoundingClientRect())),
                                document.querySelector('form').innerHTML, document.body.innerHTML.length]""")


def test_overlay_changes_no_layout_and_no_form_dom(page_for):                          # G8
    p = page_for("lever_apply.html")
    before = layout(p)
    p.evaluate("""() => { window.__boxes = {}; const { root } = __jc.overlay.overlayHost(); for (const el of document.querySelectorAll('input'))
      __jc.overlay.track({el, side: 'inside', place: () => {}}); root.appendChild(document.createElement('div')); }""")
    p.wait_for_timeout(100)
    assert layout(p) == before
    assert p.evaluate("document.documentElement.lastElementChild.shadowRoot") is None      # closed
    host = p.evaluate("""() => { const s = getComputedStyle(document.documentElement.lastElementChild);
      return [s.position, s.pointerEvents, s.zIndex, s.top, s.left]; }""")
    assert host == ["fixed", "none", "2147483647", "0px", "0px"]


def test_one_host_per_document_and_isours(page_for):
    p = fields_page(page_for)
    r = p.evaluate("""() => { const O = __jc.overlay, a = O.overlayHost(), b = O.overlayHost(), d = document.createElement('div');
      a.root.appendChild(d);
      const out = [a.host === b.host, document.querySelectorAll(a.host.localName).length, O.isOurs(a.host), O.isOurs(d),
        O.isOurs(document.body), O.isOurs(document.getElementById('a'))];
      a.destroy(); out.push(a.host.isConnected, O.overlayHost().host !== a.host); return out; }""")
    assert r == [True, 1, True, True, False, False, False, True]


def test_overlay_per_frame(page_for, dom_bundle):                                        # Review Focus 3
    p = page_for("greenhouse_iframe.html", "https://careers.acme.test/jobs/4012345")
    frame = p.frames[1]
    frame.wait_for_selector("#first_name")
    frame.add_script_tag(path=str(dom_bundle))
    tag = frame.evaluate("() => { const h = __jc.overlay.overlayHost().host; return h.localName; }")
    assert frame.evaluate(f"document.querySelectorAll('{tag}').length") == 1
    assert p.evaluate(f"document.querySelectorAll('{tag}').length") == 0                # the top page has none until it asks
    p.evaluate("__jc.overlay.overlayHost()")
    assert p.evaluate(f"document.querySelectorAll('{tag}').length") == 1
    assert frame.evaluate(f"document.querySelectorAll('{tag}').length") == 1


def test_hidden_when_covered_or_offscreen(page_for):
    p = fields_page(page_for)
    p.evaluate(TRACK, ["a", "b", "c", "z"])
    b = boxes(p)
    assert [b[i]["visible"] for i in "abcz"] == [True, True, False, False]            # c is below the fold; z has no size
    p.evaluate("document.getElementById('cover').style.display = 'block'")
    b = boxes(p)
    assert [b[i]["visible"] for i in "ab"] == [False, False]                          # covered
    p.evaluate("() => { const o = __jc.overlay.overlayHost(); const d = document.createElement('div'); "
               "d.style.cssText = 'position: fixed; inset: 0; pointer-events: auto'; o.root.appendChild(d); "
               "document.getElementById('cover').style.display = 'none'; }")
    b = boxes(p)
    assert [b[i]["visible"] for i in "ab"] == [True, True]                            # our own layer does not hide them


def test_tracks_scroll(page_for):
    p = fields_page(page_for)
    p.evaluate(TRACK, ["a"])
    y = boxes(p)["a"]["y"]
    p.evaluate("window.scrollBy(0, 200)")
    after = boxes(p)["a"]
    assert abs((y - after["y"]) - 200) < 1 and after["visible"]


def test_trailing_icon_offset(page_for):
    p = fields_page(page_for)
    r = p.evaluate("""() => { const O = __jc.overlay, a = document.getElementById('a'), rect = a.getBoundingClientRect();
      const plain = O.badgePoint(a, 'inside', 'text');
      a.style.paddingRight = '40px'; const icon = O.badgePoint(a, 'inside', 'text');
      a.style.paddingRight = '20px'; const small = O.badgePoint(a, 'inside', 'text');
      const out = O.badgePoint(a, 'outside', 'text');
      const ta = document.createElement('textarea'); ta.style.cssText = 'display:block;width:300px;height:120px';
      document.body.append(ta); const t = O.badgePoint(ta, 'inside', 'textarea'), tr = ta.getBoundingClientRect();
      return [rect.right, rect.top, rect.bottom, plain, icon, small, out, [tr.top, tr.bottom], t]; }""")
    right, top, bottom, plain, icon, small, out, (ttop, tbottom), t = r
    assert plain["x"] < right and abs(plain["y"] - (top + bottom) / 2) < 1
    assert abs((plain["x"] - icon["x"]) - 40) < 0.5                                     # a trailing icon: step past it
    assert small["x"] == plain["x"]                                                     # ordinary padding: no step
    assert out["x"] > right
    assert t["y"] < ttop + 20                                                           # a tall field: the top corner


def test_loop_stops_with_no_anchors(page_for):
    p = fields_page(page_for)
    p.evaluate("() => { window.__stops = (" + TRACK + ")(['a', 'b']); }")
    boxes(p, 1)
    assert p.evaluate("__jc.overlay.loopRunning()") is True
    p.evaluate("window.__stops[0]()")
    boxes(p, 1)
    assert p.evaluate("__jc.overlay.loopRunning()") is True
    p.evaluate("window.__stops[1]()")
    boxes(p, 2)
    assert p.evaluate("__jc.overlay.loopRunning()") is False
    p.evaluate("() => { window.__boxes = {}; }")
    boxes(p, 2)
    assert p.evaluate("window.__boxes") == {}


def test_place_is_called_only_when_the_box_changes(page_for):
    p = fields_page(page_for)
    p.evaluate("""() => { window.__n = 0; __jc.overlay.track({el: document.getElementById('a'), side: 'inside',
      place: () => { window.__n++; }}); }""")
    boxes(p, 5)
    assert p.evaluate("window.__n") == 1
    p.evaluate("window.scrollBy(0, 50)")
    boxes(p, 3)
    assert p.evaluate("window.__n") == 2


def test_the_watcher_ignores_the_overlay(page_for):
    p = page_for("lever_apply.html")
    p.evaluate("""() => { window.__signals = [];
      __jc.watcher.watchForm(document, (s) => window.__signals.push(s), {quietMs: 50, ignore: __jc.overlay.isOurs}); }""")
    p.wait_for_function("window.__signals.length === 1")
    p.evaluate("() => { const o = __jc.overlay.overlayHost(); for (let i = 0; i < 5; i++) o.root.appendChild(document.createElement('div')); }")
    p.wait_for_timeout(200)
    p.evaluate("() => { const i = document.createElement('input'); i.name = 'extra'; document.querySelector('form').append(i); }")
    p.wait_for_function("window.__signals.length === 2")                              # the site's own change still counts
    assert p.evaluate("window.__signals.length") == 2
