"""Passive scans, scans on command, and the watcher's signal (spec §5.1, §5.6; G2)."""

WORKDAY = "https://acme.wd3.myworkdayjobs.com/en-US/careers/job/apply"
SPY = """() => { window.__pointer = 0;
  for (const t of ['pointerdown', 'mousedown', 'click', 'focusin']) document.addEventListener(t, () => window.__pointer++, true); }"""


def test_passive_scan_never_opens_a_combobox(page_for):                       # G2
    for name, url in [("react_select.html", "https://site.test/"), ("workday_step.html", WORKDAY)]:
        p = page_for(name, url)
        p.evaluate(SPY)
        active = p.evaluate("document.activeElement === document.body")
        fields = p.evaluate("__jc.scan.scanCommand(document, 0, 'all', false).then((r) => r.fields)")
        assert len(fields) > 0
        assert p.evaluate("window.__pointer") == 0, name
        assert p.evaluate("[...document.querySelectorAll('[aria-expanded]')].every((e) => e.getAttribute('aria-expanded') !== 'true')")
        assert p.evaluate("document.activeElement === document.body") == active
        assert p.evaluate("(window.__listboxOpens || 0) + (window.__menuOpens || 0)") == 0


def test_probing_scan_reads_options(page_for):
    p = page_for("workday_step.html", WORKDAY)
    r = p.evaluate("__jc.scan.scanCommand(document, 0, 'all', true)")
    country = next(f for f in r["fields"] if f["label"] == "Country")
    assert "Canada" in country["options"]
    assert r["doc"] and r["frame"] == 0 and r["url"] == WORKDAY and r["has_password"] is False


def test_fresh_scope_returns_only_untagged(page_for):
    p = page_for("lever_apply.html")
    first = p.evaluate("__jc.scan.scanCommand(document, 0, 'all', false).then((r) => r.fields)")
    assert len(first) >= 3
    p.evaluate("""() => document.querySelector('form').insertAdjacentHTML('beforeend',
        '<label>Pronouns <input name=pronouns></label>')""")
    fresh = p.evaluate("__jc.scan.scanCommand(document, 0, 'fresh', false).then((r) => r.fields)")
    assert [f["label"] for f in fresh] == ["Pronouns"]
    assert fresh[0]["id"] not in {f["id"] for f in first}
    assert p.evaluate("__jc.scan.scanCommand(document, 0, 'fresh', false).then((r) => r.fields.length)") == 0


def test_single_field_scope(page_for):
    p = page_for("lever_apply.html")
    first = p.evaluate("__jc.scan.scanCommand(document, 0, 'all', false).then((r) => r.fields)")
    one = p.evaluate("(id) => __jc.scan.scanCommand(document, 0, {id}, false).then((r) => r.fields)", first[1]["id"])
    assert [f["id"] for f in one] == [first[1]["id"]]
    # the focused field, before any scan: it gets tagged
    p = page_for("lever_apply.html")
    p.focus("input[name=email]")
    got = p.evaluate("__jc.scan.scanCommand(document, 0, {focused: true}, false).then((r) => r.fields)")
    assert len(got) == 1 and got[0]["kind"] == "email"
    assert p.evaluate("document.querySelector('input[name=email]').getAttribute('data-jc-id')") == got[0]["id"]
    assert p.evaluate("document.querySelectorAll('[data-jc-id]').length") == 1


WATCH = """([quiet]) => { window.__sig = [];
  window.__stop = __jc.watcher.watchForm(document, (s) => window.__sig.push(s), {quietMs: quiet,
    ignore: (n) => !!(window.__host && window.__host.contains(n))}); }"""


def test_watcher_reports_signal_only(page_for):
    p = page_for("lever_apply.html")
    p.evaluate(WATCH, [100])
    p.wait_for_function("window.__sig.length === 1")
    s = p.evaluate("window.__sig[0]")
    assert s["form"] is True and s["fields"] >= 3 and s["fresh"] == s["fields"] and s["kept"] == 0
    p.wait_for_timeout(300)
    assert p.evaluate("window.__sig.length") == 1
    assert p.evaluate("document.querySelectorAll('[data-jc-id]').length") == 0


def test_watcher_stays_quiet_without_a_form(page_for):
    for name in ("plain_article.html", "login.html"):
        p = page_for(name)
        p.evaluate(WATCH, [50])
        p.evaluate("document.body.append(document.createElement('div'))")
        p.wait_for_timeout(250)
        assert p.evaluate("window.__sig.length") == 0, name


def test_watcher_reports_added_fields(page_for):
    p = page_for("lever_apply.html")
    n = len(p.evaluate("__jc.scan.scanCommand(document, 0, 'all', false).then((r) => r.fields)"))
    p.evaluate(WATCH, [80])
    p.wait_for_function("window.__sig.length === 1")
    assert p.evaluate("window.__sig[0]")["kept"] == n
    p.evaluate("""() => document.querySelector('form').insertAdjacentHTML('beforeend',
        '<label>A <input name=a1></label><label>B <input name=b1></label><label>C <input name=c1></label>')""")
    p.wait_for_function("window.__sig.length === 2")
    s = p.evaluate("window.__sig[1]")
    assert (s["fresh"], s["kept"]) == (3, n)


def test_watcher_next_step_has_kept_zero(page_for):
    p = page_for("lever_apply.html")
    p.evaluate("__jc.scan.scanCommand(document, 0, 'all', false)")
    p.evaluate(WATCH, [80])
    p.wait_for_function("window.__sig.length === 1")
    p.evaluate("""() => { const f = document.querySelector('form'); f.replaceChildren();
        f.insertAdjacentHTML('beforeend', '<label>Salary <input name=s></label><label>Start <input name=t></label>'
          + '<label>Notice <input name=n></label><input type=file name=resume><button type=submit>Submit</button>'); }""")
    p.wait_for_function("window.__sig.length === 2")
    s = p.evaluate("window.__sig[1]")
    assert s["kept"] == 0 and s["fresh"] >= 3 and s["form"] is True


def test_watcher_ignores_overlay_host(page_for):
    p = page_for("lever_apply.html")
    p.evaluate("() => { window.__host = document.createElement('div'); document.documentElement.append(window.__host); }")
    p.evaluate(WATCH, [80])
    p.wait_for_function("window.__sig.length === 1")
    p.evaluate("() => { for (let i = 0; i < 5; i++) window.__host.append(document.createElement('input')); }")
    p.wait_for_timeout(250)
    assert p.evaluate("window.__sig.length") == 1


def test_describe_reads_no_field(page_for):
    p = page_for("lever_apply.html")
    p.evaluate("document.body.insertAdjacentHTML('afterbegin', '<h2>Software Engineer</h2>')")
    d = p.evaluate("__jc.scan.describeCommand(document)")
    assert d["title"] == "Lever apply" and d["headings"] == ["Software Engineer"]
    assert "Full name" not in d["text"] and d["doc"] and d["has_password"] is False
    assert p.evaluate("document.querySelectorAll('[data-jc-id]').length") == 0


def test_watcher_reports_again_when_asked(page_for):
    # a restarted worker knows nothing of the page: the frame says again what it shows, though nothing changed
    p = page_for("lever_apply.html")
    p.evaluate(WATCH, [100])
    p.wait_for_function("window.__sig.length === 1")
    p.evaluate("window.__stop.again()")
    assert p.evaluate("window.__sig.length") == 2
    assert p.evaluate("window.__sig[1]") == p.evaluate("window.__sig[0]")
