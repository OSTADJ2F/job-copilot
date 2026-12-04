"""My jobs, per-site settings and the pause after a usage limit: the pure pieces (pause time, Pause, Sites), the panel's
views, the Change relink of an application, and the real background with a fake helper."""
from datetime import datetime, timedelta, timezone

from jobflow import db
from tests.ext.test_session import (
    FAKE_BACKGROUND_CHROME, PANEL, SAY, STARTED, bg, digest_of, fill_item, fld, form, on_form, plan,
)

POSTING = "https://jobs.example.test/p/1"
PAGE = {"kind": "page", "text": "Backend Developer at Acme", "jsonld": [], "hint": None}


def row(**kw):
    return {"id": 1, "key": "url:a", "company": "Acme", "title": "Dev", "status": "saved", "applied_at": None,
            "url": "https://a.example.test/1"} | kw


# ---- the pause

def test_pause_ends_at_the_reset_time_or_in_an_hour(page_for):
    r = page_for("plain_article.html").evaluate("""() => {
      const now = Date.parse('2026-12-02T10:00:00Z'), P = __jc.bgPause;
      return [P.pauseUntil('2026-12-02T15:30:00Z', now) - now, P.pauseUntil(undefined, now) - now,
              P.pauseUntil('2026-12-02T09:00:00Z', now) - now, P.pauseUntil('soon', now) - now,
              P.pauseUntil('2026-12-02T10:00:00Z', now) - now] }""")
    hour = 3600 * 1000
    assert r == [5.5 * hour, hour, hour, hour, hour]


def test_pause_starts_ends_and_survives_a_restart(page_for):
    r = page_for("plain_article.html").evaluate("""async () => {
      let t = Date.parse('2026-12-02T10:00:00Z'), kept, changes = 0;
      const store = {get: async () => kept, set: (v) => { kept = v; }};
      const pause = new __jc.bgPause.Pause(store, () => { changes++; }, () => t);
      const out = [pause.until()];
      pause.note('2026-12-02T12:00:00Z');
      await Promise.resolve(); await Promise.resolve();
      out.push(pause.until() === Date.parse('2026-12-02T12:00:00Z'), kept === pause.until(), changes);
      pause.note();                                    // a limit without a reset time never shortens the pause
      out.push(pause.until() === Date.parse('2026-12-02T12:00:00Z'));
      const again = new __jc.bgPause.Pause(store, () => {}, () => t);   // the worker restarted
      await again.load();
      out.push(again.until() === pause.until());
      t = Date.parse('2026-12-02T12:00:01Z');
      out.push(pause.until());                         // over
      const broken = new __jc.bgPause.Pause({get: async () => { throw new Error('no storage'); }, set: () => { throw new Error('x'); }},
        () => {}, () => t);
      await broken.load(); broken.note();
      out.push(broken.until() === t + 3600000);
      return out }""")
    assert r == [None, True, True, 1, True, True, None, True]


def test_a_reported_reset_time_replaces_the_pause_and_the_default_hour_never_shortens_it(page_for):
    r = page_for("plain_article.html").evaluate("""() => {
      const t = Date.parse('2026-12-02T10:00:00Z'), at = (s) => Date.parse(`2026-12-02T${s}:00Z`);
      const pause = new __jc.bgPause.Pause({get: async () => undefined, set: () => {}}, () => {}, () => t);
      const out = [];
      pause.note(); out.push(pause.until() === at('11:00'));                // no reset time: an hour
      pause.note('2026-12-02T10:30:00Z'); out.push(pause.until() === at('10:30'));   // the reported time replaces it
      pause.note('2026-12-02T15:00:00Z'); out.push(pause.until() === at('15:00'));
      pause.note('2026-12-02T12:00:00Z'); out.push(pause.until() === at('12:00'));   // a later report: the new reset time
      pause.note(); out.push(pause.until() === at('12:00'));                // the default hour never shortens it
      pause.note('2026-12-02T09:00:00Z'); out.push(pause.until() === at('12:00'));   // a reset time passed: the default rule
      return out }""")
    assert r == [True] * 6


def test_a_restarted_worker_reads_its_kept_pause_before_reading_a_posting(page_for, dom_bundle):
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, {"ping": {}, "digest": digest_of("url:x")})
    p.evaluate("() => { window.__stored = {pausedUntil: Date.now() + 3600 * 1000}; window.__storageDelay = 300; }")
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(PANEL)
    p.evaluate(SAY, [PAGE | {"url": POSTING}, 0])                          # before the kept pause has loaded
    p.wait_for_timeout(600)
    assert digests(p) == []
    assert p.evaluate("window.__pushes.at(-1).pausedUntil") is not None


def test_the_tracker_reports_every_failed_reply(page_for):
    r = page_for("plain_article.html").evaluate("""async () => { const seen = [];
      const t = new __jc.RequestTracker((e) => seen.push([e.code, e.reset_at]));
      let sent; const p = t.send('digest', {}, (m) => { sent = m });
      t.receive({id: sent.id, ok: false, error: 'limit', code: 'usage_limit', reset_at: '2026-12-02T12:00:00Z'});
      await p.catch(() => {});
      const q = t.send('digest', {}, (m) => { sent = m }); t.receive({id: sent.id, ok: true, result: 1}); await q;
      const bad = new __jc.RequestTracker(() => { throw new Error('observer'); });
      const w = bad.send('x', {}, (m) => { sent = m }); bad.receive({id: sent.id, ok: false, error: 'e', code: 'internal'});
      let rejected = false; await w.catch(() => { rejected = true; });
      return [seen, rejected] }""")
    assert r == [[["usage_limit", "2026-12-02T12:00:00Z"]], True]


# ---- the site settings

def test_the_old_site_settings_move_over_once_the_helper_answers(page_for, dom_bundle):
    # the helper's per-site settings ({settings: {host: {auto_digest, auto_fill}}}) become per-site switches, once
    p = background(page_for, dom_bundle, {"__unmigrated": True,
        "site_settings": {"settings": {"jobs.example.test": {"auto_digest": False, "auto_fill": True}}}})
    p.wait_for_function("window.__local.settings.migrated === true")
    s = p.evaluate("window.__local.settings")
    assert s["sites"] == {"jobs.example.test": {"postings": "manual"}}
    p.evaluate("() => window.__on.updated[0](7, {url: 'https://jobs.example.test/p/1'})")
    p.wait_for_function("window.__pushes.at(-1).behaviour && window.__pushes.at(-1).host === 'jobs.example.test'")
    assert p.evaluate("window.__pushes.at(-1).behaviour.postings") == "manual"
    assert [m.get("get") for m in p.evaluate("window.__posted") if m["type"] == "site_settings"] == [True]


def test_host_of(page_for):
    r = page_for("plain_article.html").evaluate("""() => ['https://Jobs.Example.TEST/a?b', 'http://site.test/', 'chrome://newtab/',
      'chrome-extension://abc/panel.html', 'file:///C:/x.html', '', undefined].map((u) => __jc.bgUtil.hostOf(u))""")
    assert r == ["jobs.example.test", "site.test", "", "", "", "", ""]   # a web page's host only


def test_the_site_part_of_the_panel_is_for_web_pages_only(page_for):
    r = page_for("plain_article.html").evaluate("""() => {
      const S = __jc.panelSite, sent = [], b = __jc.settings.DEFAULTS.defaults;
      const texts = (push) => S.siteNodes(push, (c) => sent.push(c)).map((e) => e.textContent);
      const paused = Date.now() + 3600000;
      return [texts({state: null, connected: true, tabId: 7, host: '', pausedUntil: paused}),          // chrome://newtab
              texts({state: null, connected: true, tabId: 7, host: 'jobs.example.test', behaviour: b, pausedUntil: paused}),
              texts({state: null, connected: false, tabId: 7, host: 'jobs.example.test', behaviour: b, pausedUntil: paused}),
              texts({state: null, connected: true, tabId: 7, host: 'jobs.example.test', behaviour: b})] }""")
    settings = "Settings for jobs.example.testMode ManualAssistAutoOff Pause this tab"
    assert r == [[], ["Read this posting", "", settings], ["", settings], ["Read this posting", "", settings]]


def test_the_model_part_of_the_panel(page_for):
    r = page_for("plain_article.html").evaluate("""() => {
      const S = __jc.panelSite, sent = [];
      const box = S.modelSection('sonnet', (c) => sent.push(c));
      const sel = box.querySelector('select');
      const shown = [box.querySelector('h2').textContent, [...sel.options].map((o) => [o.value, o.textContent]), sel.value];
      sel.value = 'haiku'; sel.dispatchEvent(new Event('change'));
      const texts = (push, belowSite) => S.modelNodes(push, () => {}, belowSite).map((e) => e.tagName);
      return [shown, sent, texts({state: null, connected: true, model: 'haiku'}, false),
              texts({state: null, connected: true, model: 'haiku'}, true),
              texts({state: null, connected: false, model: 'haiku'}, false), texts({state: null, connected: true}, false)] }""")
    assert r == [["Claude model", [["sonnet", "Sonnet (recommended)"], ["haiku", "Haiku"]], "sonnet"],
                 [{"kind": "model_set", "model": "haiku"}],
                 ["HR", "SECTION"], ["SECTION"], [], []]   # every tab while connected; under the site's settings


def test_the_model_is_read_from_the_helper_shown_and_set(page_for, dom_bundle):
    p = background(page_for, dom_bundle, {"model": {"model": "haiku"}})
    p.wait_for_function("window.__pushes.some((m) => m.model === 'haiku')")
    asks = lambda: [m for m in p.evaluate("window.__posted") if m["type"] == "model"]   # noqa: E731
    assert [m.get("get") for m in asks()] == [True]
    p.evaluate("() => window.__panelSays({kind: 'model_set', model: 'sonnet'})")
    p.wait_for_function("window.__pushes.at(-1).model === 'sonnet'")
    p.evaluate("() => window.__panelSays({kind: 'model_set', model: 'opus'})")   # never sent on
    p.wait_for_timeout(100)
    assert [m.get("model") for m in asks()] == [None, "sonnet"]


def test_a_tab_without_a_web_page_has_no_site_settings(page_for, dom_bundle):
    p = background(page_for, dom_bundle, {})
    p.evaluate("() => window.__on.updated[0](7, {url: 'chrome://newtab/'})")
    p.wait_for_function("window.__pushes.length > 0 && !window.__pushes.at(-1).kind")
    push = p.evaluate("window.__pushes.at(-1)")
    assert push["host"] == "" and "behaviour" not in push


def test_the_badge_is_for_a_posting_found(page_for):
    r = page_for("plain_article.html").evaluate("""() => { const t = __jc.tabs;
      t.setState(1, {url: 'u', status: 'ready', result: {key: 'k', cached: false, found: false, digest: {}}});
      t.setState(2, {url: 'u', status: 'ready', result: {key: 'k', cached: false, found: true, digest: {title: 'T'}}});
      const out = [t.hasDigest(1), t.hasDigest(2)]; t.clearState(1); t.clearState(2); return out; }""")
    assert r == [False, True]


# ---- the panel's views

def test_the_outcome_moves_are_the_helpers(page_for):
    moves = page_for("plain_article.html").evaluate("__jc.status.OUTCOME_MOVES")
    for status, allowed in db.ALLOWED.items():
        assert set(moves.get(status, [])) == allowed & db.OUTCOMES, status


def test_my_jobs_rows_buttons_notes_and_text_safety(page_for):
    rows = [row(id=1, status="applying"), row(id=2, status="applied", applied_at="2026-12-01T10:00:00+00:00"),
            row(id=3, status="interview", company="<img src=x onerror=window.__pwned=1>", title="<b>T</b>", url="javascript:alert(1)"),
            row(id=4, status="offer")]
    r = page_for("plain_article.html").evaluate("""(rows) => {
      const sent = [], s = __jc.panelJobs.newJobsState(); s.rows = rows;
      const act = {update: (id, c) => sent.push([id, c]), reload: () => sent.push('reload'), markApplied: (id, key) => sent.push(['mark', id, key])};
      const draw = () => __jc.panelJobs.jobsSection(s, act);
      let el = draw(); document.body.append(el);
      const items = [...el.querySelectorAll('li.job')];
      const buttons = items.map((li) => [...li.querySelectorAll('.actions button')].map((b) => b.textContent));
      const links = items.map((li) => { const a = li.querySelector('a'); return a && a.href });
      items[1].querySelector('.actions button').click();                          // Interview, for the applied job
      const note = items[1].querySelector('textarea'); note.value = '  Phone screen  '; note.dispatchEvent(new Event('input'));
      items[1].querySelector('textarea + button').click();
      items[0].querySelector('textarea + button').click();                           // an empty note: nothing
      el.remove(); el = draw();                                                    // a redraw keeps the draft
      const draft = el.querySelectorAll('textarea')[1].value;
      s.busy.add(2); s.failed.set(2, 'not allowed: applied -> offer'); el = draw();
      const busy = [...el.querySelectorAll('li.job')[1].querySelectorAll('button, textarea')].every((b) => b.disabled);
      const why = el.querySelectorAll('li.job')[1].querySelector('.error').textContent;
      return [buttons, links, sent, draft, busy, why, el.querySelectorAll('li.job')[2].querySelector('b').textContent,
              el.querySelector('img'), window.__pwned || null, items[1].querySelector('.meta').textContent.startsWith('applied · applied')] }""", rows)
    buttons, links, sent, draft, busy, why, name, img, pwned, meta = r
    assert buttons == [["Mark applied"], ["Interview", "Rejected", "Offer", "Ghosted"], ["Offer", "Rejected", "Ghosted"], []]
    assert links == ["https://a.example.test/1"] * 2 + [None, "https://a.example.test/1"]
    assert sent == [[2, {"status": "interview"}], [2, {"note": "Phone screen"}]]
    assert draft == "  Phone screen  " and busy is True and why == "not allowed: applied -> offer"
    assert name == "<img src=x onerror=window.__pwned=1> — <b>T</b>"   # shown as text
    assert img is None and pwned is None and meta is True


def test_my_jobs_offers_mark_applied_for_saved_and_applying_jobs(page_for):
    rows = [row(id=1, key="url:a", status="saved"), row(id=2, key="url:b", status="applying"),
            row(id=3, key="url:c", status="applied"), row(id=4, key="url:d", status="closed")]
    r = page_for("plain_article.html").evaluate("""(rows) => {
      const sent = [], s = __jc.panelJobs.newJobsState(); s.rows = rows;
      const act = {update: (id, c) => sent.push(['update', id, c]), reload: () => {}, markApplied: (id, key) => sent.push(['mark', id, key])};
      const el = __jc.panelJobs.jobsSection(s, act);
      const marks = [...el.querySelectorAll('li.job')].map((li) => [...li.querySelectorAll('button')].some((b) => b.textContent === 'Mark applied'));
      for (const b of el.querySelectorAll('button')) if (b.textContent === 'Mark applied') b.click();
      s.busy.add(2);
      const busy = [...__jc.panelJobs.jobsSection(s, act).querySelectorAll('li.job')[1].querySelectorAll('button')]
        .find((b) => b.textContent === 'Mark applied').disabled;
      return [marks, sent, busy] }""", rows)
    assert r == [[True, True, False, False], [["mark", 1, "url:a"], ["mark", 2, "url:b"]], True]


def test_my_jobs_empty_loading_and_error(page_for):
    r = page_for("plain_article.html").evaluate("""() => {
      const s = __jc.panelJobs.newJobsState(), sent = [], act = {update: () => {}, reload: () => sent.push('reload')};
      const text = () => __jc.panelJobs.jobsSection(s, act).textContent;
      const out = [text()]; s.rows = []; out.push(text()); s.error = 'helper_disconnected';
      const el = __jc.panelJobs.jobsSection(s, act); el.querySelector('button').click(); out.push(el.textContent, sent);
      return out }""")
    assert r == ["My jobsLoading…", "My jobsNo saved or applied jobs yet.",
                 "My jobsCouldn't load your jobs: helper_disconnectedTry again", ["reload"]]


def test_the_change_picker_offers_saved_and_applying_jobs_only(page_for):
    rows = [row(id=1, key="url:a", status="applying", company="Acme"), row(id=2, key="url:b", status="saved", company="Beta"),
            row(id=3, key="url:c", status="applied", company="Gamma"), row(id=4, key="url:d", status="saved", company="Delta")]
    r = page_for("plain_article.html").evaluate("""(rows) => {
      const sent = [], pick = (k) => sent.push(k), cancel = () => sent.push('cancel');
      const el = __jc.panelJobs.changePicker(rows, undefined, 'url:a', pick, cancel);
      const names = [...el.querySelectorAll('li')].map((li) => li.textContent);
      el.querySelectorAll('li button')[1].click(); [...el.querySelectorAll('button')].at(-1).click();
      const text = (rows, err) => __jc.panelJobs.changePicker(rows, err, 'url:a', pick, cancel).textContent;
      return [names, sent, text(undefined), text(rows.slice(2, 3)), text(undefined, 'boom')] }""", rows)
    assert r == [["Beta — Dev (saved)", "Delta — Dev (saved)"], ["url:d", "cancel"],
                 "Apply for a different jobLoading…Cancel", "Apply for a different jobNo other saved jobs.Cancel",
                 "Apply for a different jobCouldn't load your jobs: boomCancel"]


def test_site_section_mode_pause_text_and_the_read_button(page_for):
    r = page_for("plain_article.html").evaluate("""() => {
      const sent = [], S = __jc.panelSite, St = __jc.settings;
      const manual = St.withPreset(St.DEFAULTS.defaults, 'manual');
      const el = S.siteSection('jobs.example.test', manual, false, 5, (c) => sent.push(c));
      const select = el.querySelector('select'), box = el.querySelector('input[type=checkbox]');
      const shown = [[...select.options].map((o) => o.value), select.value, box.checked];
      select.value = 'auto'; select.dispatchEvent(new Event('change'));
      box.checked = true; box.dispatchEvent(new Event('change'));
      const custom = S.siteSection('h', {...manual, fill: 'auto'}, true, 5, () => {});
      const until = Date.now() + 3 * 3600 * 1000;
      const read = []; S.readButton(5, (c) => read.push(c)).click();
      const st = (status, found) => ({status, result: found === undefined ? undefined : {found}});
      return [el.querySelector('h2').textContent, shown, sent,
        [custom.querySelector('select').value, custom.querySelector('input').checked],
        S.pauseText(until).startsWith('Claude usage limit reached — automatic reading paused until '),
        S.pauseText(until).endsWith(new Date(until).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'})) || 'other day',
        read, [S.offersRead(null), S.offersRead(st('error')), S.offersRead(st('reading')), S.offersRead(st('ready', true)),
          S.offersRead(st('ready', false))]] }""")
    head, shown, sent, custom, starts, ends, read, offers = r
    assert head == "Settings for jobs.example.test" and shown == [["manual", "assist", "auto", "off"], "manual", False]
    assert sent == [{"kind": "cmd", "tabId": 5, "action": "set_mode", "mode": "auto"},
                    {"kind": "cmd", "tabId": 5, "action": "pause_tab"}]
    assert custom == ["custom", True]                                 # switches that match no preset; a paused tab
    assert starts is True and ends in (True, "other day") and read == [{"kind": "read_posting", "tabId": 5}]
    # offered on any page with nothing read or shown, whatever the site's setting: detection can miss a posting
    assert offers == [True, True, False, False, True]


def test_the_form_controls(page_for):
    r = page_for("plain_article.html").evaluate("""() => {
      const S = __jc.panelSite, b = __jc.settings.DEFAULTS.defaults, sent = [];
      const at = (form, behaviour = b) => S.formNodes({state: null, connected: true, tabId: 5, host: 'h', behaviour, form},
        (c) => sent.push(c));
      const view = (form, behaviour) => at(form, behaviour).map((e) => [e.textContent,
        [...e.querySelectorAll('button')].map((x) => [x.textContent, x.disabled])]);
      const f = {found: true, fields: 14, fresh: 14, scanned: false, entries: []};
      const out = [view(f), view({...f, scanned: true, fresh: 3}), view({...f, scanned: true, fresh: 0, run: {id: 1, kind: 'fill', done: 1, total: 5}}),
        view({...f, scanned: true, fresh: 0, run: {id: 1, kind: 'fill', done: 1, total: 5, paused: true}}),
        view({...f, found: false}), view(f, {...b, enabled: false})];
      for (const x of at({...f, scanned: true, fresh: 3, run: {id: 1, kind: 'fill', done: 1, total: 5}})[0].querySelectorAll('button')) x.click();
      return [out, sent] }""")
    out, sent = r
    assert out[0] == [["Form found · 14 fields — press Scan to read itScanFill all", [["Scan", False], ["Fill all", True]]]]
    assert out[1] == [["3 new fields — Scan newScanFill all", [["Scan new", False], ["Scan", False], ["Fill all", False]]]]
    assert out[2] == [["ScanFill allStop", [["Scan", True], ["Fill all", True], ["Stop", False]]]]
    assert out[3] == [["ScanFill allResume", [["Scan", False], ["Fill all", False], ["Resume", False]]]]
    assert out[4] == [] and out[5] == []                                  # no form; the site is Off
    assert [c["action"] for c in sent] == ["scan_fresh", "stop"]                 # Scan and Fill all wait while a run goes
    assert all(c["kind"] == "cmd" and c["tabId"] == 5 for c in sent)


# ---- Change: the tab applies for another job

OTHER = {"job_id": 77, "title": "Platform Engineer", "company": "Beta", "status": "applying"}


def test_change_starts_the_chosen_job_and_plans_the_form_for_it(page_for):
    # what was filled stays; what was left or asked is asked again for the chosen job
    left = {"id": "0:1", "action": "leave", "reason": "unsure"}
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": [STARTED, OTHER],
                                                              "fill_plan": [plan(fill_item("0:0"), left), plan(fill_item("0:1"))]}})
    on_form(p, 7, 0, form(0, [fld("0:0"), fld("0:1")]))
    assert p.evaluate("window.__apps.view(7).job.job_id") == 42
    assert p.evaluate("window.__apps.change(7, 'url:other')") == "linked"
    got = [a for a in p.evaluate("window.__log.asks") if a[0] in ("start_application", "fill_plan")]
    assert [(a[0], a[1].get("key") or a[1]["job_id"]) for a in got] == [
        ("start_application", "url:own"), ("fill_plan", 42), ("start_application", "url:other"), ("fill_plan", 77)]
    assert [f["id"] for f in got[-1][1]["fields"]] == ["0:1"]
    view = p.evaluate("window.__apps.view(7)")
    assert view["job"] == {"job_id": 77, "key": "url:other", "title": "Platform Engineer", "company": "Beta", "status": "applying"}


def test_change_that_fails_keeps_the_tabs_job(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {
        "start_application": [STARTED, {"error": "no such job", "code": "bad_request"}], "fill_plan": plan(fill_item("0:0"))}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    assert p.evaluate("window.__apps.change(7, 'url:gone')") == "failed"
    view = p.evaluate("window.__apps.view(7)")
    assert view["job"]["job_id"] == 42 and view["status"] == "error" and view["error"]["message"].endswith("no such job")
    assert p.evaluate("window.__apps.change(99, 'url:x')") == "dropped"     # a tab with no application


def test_a_change_in_flight_is_dropped_by_a_relink(page_for):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": [STARTED, OTHER],
                                                              "fill_plan": plan(fill_item("0:0"))}})
    on_form(p, 7, 0, form(0, [fld("0:0")]))
    r = p.evaluate("""async () => { let open;
      window.__cfg.gates = {start_application: new Promise((r) => { open = r; })};
      const changed = window.__apps.change(7, 'url:other');
      await window.__until(() => window.__log.asks.filter((a) => a[0] === 'start_application').length === 2);
      await window.__apps.relink(7);                  // the tab started reading another posting: its own link decides
      open();
      const end = await changed;
      await window.__until(() => window.__linking.job(7)?.job_id === 42);   // linked to its own job again; filled already
      return [end, window.__apps.view(7).job.job_id] }""")
    assert r == ["dropped", 42]
    assert [a[1]["job_id"] for a in p.evaluate("window.__log.asks") if a[0] == "fill_plan"] == [42]   # never planned for 77


# ---- the real background with a fake helper

def usage_limit(reset):
    return {"error": "Claude usage limit reached", "code": "usage_limit", "reset_at": reset}


def background(page_for, dom_bundle, replies):
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, {"ping": {}, **replies})
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(PANEL)
    return p


def digests(p):
    return [m for m in p.evaluate("window.__posted") if m["type"] == "digest"]


def test_a_site_that_reads_postings_only_when_asked_waits_for_read_this_posting(page_for, dom_bundle):
    off = "https://jobs.example.test/p/1"
    p = background(page_for, dom_bundle, {"__sitePatch": {"jobs.example.test": {"postings": "manual"}},
        "digest": digest_of("url:x")})
    p.evaluate(SAY, [PAGE | {"url": off}, 0])
    p.evaluate(SAY, [PAGE | {"url": "https://other.example.test/p/2"}, 0])      # another site: read at once
    p.wait_for_function("window.__posted.some((m) => m.type === 'digest')")
    p.wait_for_timeout(150)
    assert [m["url"] for m in digests(p)] == ["https://other.example.test/p/2"]
    push = p.evaluate("window.__pushes.at(-1)")
    assert push["host"] == "other.example.test" and push["behaviour"]["postings"] == "auto"
    # Read this posting: the tab's top frame is asked for its page, which is digested as usual (a manual read)
    p.evaluate("(m) => { window.__readPage = m; }", PAGE | {"url": off, "text": "From the tab"})
    p.evaluate("() => window.__panelSays({kind: 'read_posting', tabId: 7})")
    p.wait_for_function("window.__posted.filter((m) => m.type === 'digest').length === 2")
    assert p.evaluate("window.__toFrames.at(-1)") == [7, 0, {"kind": "read_page"}]
    assert digests(p)[1]["url"] == off and digests(p)[1]["text"] == "From the tab"
    # a frame that is gone: the panel is told
    p.evaluate("() => { window.__readPage = null; }")
    p.evaluate("() => window.__panelSays({kind: 'read_posting', tabId: 7})")
    p.wait_for_function("window.__pushes.at(-1).state && window.__pushes.at(-1).state.status === 'error'")


def test_a_usage_limit_pauses_automatic_reading_but_not_a_manual_read(page_for, dom_bundle):
    reset = (datetime.now(timezone.utc) + timedelta(hours=5)).replace(microsecond=0)
    p = background(page_for, dom_bundle, {"digest": usage_limit(reset.isoformat())})
    p.evaluate(SAY, [PAGE | {"url": POSTING}, 0])
    p.wait_for_function("window.__pushes.at(-1).pausedUntil")
    assert p.evaluate("window.__pushes.at(-1).pausedUntil") == int(reset.timestamp() * 1000)
    assert p.evaluate("window.__pushes.at(-1).state.error.code") == "usage_limit"
    p.evaluate(SAY, [PAGE | {"url": "https://jobs.example.test/p/2"}, 0, 8])     # paused: not read
    p.wait_for_timeout(150)
    assert [m["url"] for m in digests(p)] == [POSTING]
    p.evaluate("(m) => { window.__readPage = m; }", PAGE | {"url": POSTING, "text": "Again"})
    p.evaluate("() => window.__panelSays({kind: 'read_posting', tabId: 7})")      # a manual read goes through
    p.wait_for_function("window.__posted.filter((m) => m.type === 'digest').length === 2")


def test_a_limit_without_a_reset_time_pauses_for_an_hour(page_for, dom_bundle):
    p = background(page_for, dom_bundle, {"digest": {"error": "limit", "code": "usage_limit"}})
    before = p.evaluate("Date.now()")
    p.evaluate(SAY, [PAGE | {"url": POSTING}, 0])
    p.wait_for_function("window.__pushes.at(-1).pausedUntil")
    until = p.evaluate("window.__pushes.at(-1).pausedUntil")
    assert 3600 * 1000 <= until - before <= 3600 * 1000 + 5000


def test_manual_mode_for_a_site_waits_for_scan_and_fill_all(page_for, dom_bundle):
    url = "https://acme.example.test/apply"
    p = background(page_for, dom_bundle, {"__sites": {"acme.example.test": "manual"},
        "start_application": STARTED, "fill_plan": "computed", "link": {"found": True, "key": "url:acme"}})
    p.evaluate(SAY, [form(0, [fld("0:0")]) | {"url": url}, 0])
    p.wait_for_function("window.__pushes.at(-1).form && window.__pushes.at(-1).form.found")
    p.wait_for_timeout(100)
    assert not [m for m in p.evaluate("window.__posted") if m["type"] in ("fill_plan", "start_application")]
    assert not [c for _, _, c in p.evaluate("window.__toFrames") if c["kind"] == "fill"]
    p.evaluate("() => window.__panelSays({kind: 'cmd', tabId: 7, action: 'scan'})")       # Scan: read and suggest
    p.wait_for_function("window.__pushes.at(-1).app && window.__pushes.at(-1).app.status === 'ready'")
    assert not [c for _, _, c in p.evaluate("window.__toFrames") if c["kind"] == "fill"]
    p.evaluate("() => window.__panelSays({kind: 'cmd', tabId: 7, action: 'fill_all'})")   # Fill all
    p.wait_for_function("window.__pushes.at(-1).app.status === 'done'")
    assert [c["kind"] for _, _, c in p.evaluate("window.__toFrames")] == ["fill"]


def test_only_the_extensions_own_panel_page_gets_the_panel_port(page_for, dom_bundle):
    p = background(page_for, dom_bundle, {"jobs_list": {"jobs": []}})
    r = p.evaluate("""async () => {
      const port = (sender) => { const said = []; let onMsg;
        const q = { name: 'panel', sender, postMessage: (m) => said.push(m), disconnect: () => said.push('disconnected'),
          onMessage: { addListener: (f) => { onMsg = f; } }, onDisconnect: { addListener: () => {} } };
        window.__on.connect.forEach((f) => f(q)); if (onMsg) onMsg({kind: 'jobs_load', rid: 1}); return said; };
      const script = port({ id: 'jcext', url: 'https://evil.test/', tab: { id: 7, url: 'https://evil.test/' } });   // a content script
      const tabbed = port({ id: 'jcext', url: 'chrome-extension://jcext/panel.html', tab: { id: 9 } });
      const other = port({ id: 'other', url: 'chrome-extension://other/panel.html' });
      const own = port({ id: 'jcext', url: 'chrome-extension://jcext/panel.html' });
      await new Promise((r) => setTimeout(r, 200));
      return [script, tabbed, other, own.some((m) => m.kind === 'reply')]; }""")
    assert r == [["disconnected"], ["disconnected"], ["disconnected"], True]


def test_an_iframe_only_form_follows_its_tabs_site_settings(page_for, dom_bundle):
    # after a worker restart only the form's iframe reports: the tab's URL (the company's page) still names the site
    p = background(page_for, dom_bundle, {"__sites": {"careers.acme.example.test": "manual"},
        "start_application": STARTED, "fill_plan": "computed", "link": {"found": True, "key": "url:acme"}})
    frame_form = form(3, [fld("3:0")]) | {"url": "https://boards.greenhouse.io/embed/job_app?for=acme"}
    p.evaluate("""([m, url]) => new Promise((reply) => { window.__pageForms[3] = m;
      const s = {kind: 'signal', doc: m.doc, url: m.url, form: true, fields: m.fields.length, fresh: m.fields.length, kept: 0};
      const r = window.__on.message[0](s, {tab: {id: 7, url}, frameId: 3}, reply); if (r !== true) setTimeout(() => reply(null), 50); })""",
               [frame_form, "https://careers.acme.example.test/jobs/1"])
    p.wait_for_function("window.__pushes.at(-1).app && ['ready', 'done'].includes(window.__pushes.at(-1).app.status)")
    assert p.evaluate("window.__pushes.at(-1).app.status") == "ready"
    assert not [m for m in p.evaluate("window.__posted") if m["type"] == "fill_plan"]


def test_the_panels_jobs_requests_are_answered_with_their_rid_and_change_relinks(page_for, dom_bundle):
    url = "https://acme.example.test/apply"
    jobs = {"jobs": [row()]}
    p = background(page_for, dom_bundle, {
        "jobs_list": jobs, "job_update": row(status="applied"),
        "start_application": {"byKey": {"url:own": STARTED, "url:other": OTHER}},
        "resume_diff": {"state": "running", "changes": 0}, "fill_plan": "computed", "link": {"found": True, "key": "url:own"}})
    p.evaluate("() => window.__panelSays({kind: 'jobs_load', rid: 5})")
    p.wait_for_function("window.__pushes.some((m) => m.kind === 'reply')")
    assert p.evaluate("window.__pushes.find((m) => m.kind === 'reply')") == {"kind": "reply", "rid": 5, "ok": True, "result": jobs}
    p.evaluate("() => window.__panelSays({kind: 'job_update', rid: 6, job_id: 1, status: 'interview', note: ''})")
    p.wait_for_function("window.__pushes.filter((m) => m.kind === 'reply').length === 2")
    sent = [m for m in p.evaluate("window.__posted") if m["type"] == "job_update"]
    assert len(sent) == 1 and (sent[0]["job_id"], sent[0]["status"], "note" in sent[0]) == (1, "interview", False)
    # Change: the chosen job starts, the résumé follows it, and the form is planned for it
    p.evaluate(SAY, [form(0, [fld("0:0"), fld("0:1", "Résumé", "file")]) | {"url": url}, 0])   # the plan leaves the file
    p.wait_for_function("window.__pushes.at(-1).app && window.__pushes.at(-1).app.status === 'done'")
    p.evaluate("() => window.__panelSays({kind: 'change_job', tabId: 7, key: 'url:other'})")
    p.wait_for_function("window.__pushes.at(-1).app.job && window.__pushes.at(-1).app.job.job_id === 77")
    p.wait_for_function("window.__posted.filter((m) => m.type === 'fill_plan').length === 2")
    posted = p.evaluate("window.__posted")
    assert [m["key"] for m in posted if m["type"] == "start_application"] == ["url:own", "url:other"]
    assert [m["job_id"] for m in posted if m["type"] in ("resume_diff", "fill_plan")] == [42, 42, 77, 77]


def test_my_jobs_mark_applied_goes_to_mark_applied_never_job_update(page_for, dom_bundle):
    url = "https://acme.example.test/apply"
    p = background(page_for, dom_bundle, {"mark_applied": {"confirmed": True, "status": "applied"},
                                          "start_application": STARTED, "fill_plan": "computed",
                                          "link": {"found": True, "key": "url:own"}})
    p.evaluate(SAY, [form(0, [fld("0:0")]) | {"url": url}, 0])             # this tab applies for the same job
    p.wait_for_function("window.__pushes.at(-1).app && window.__pushes.at(-1).app.status === 'done'")
    p.evaluate("() => window.__panelSays({kind: 'job_mark_applied', rid: 9, job_id: 42, key: 'url:own'})")
    p.wait_for_function("window.__pushes.some((m) => m.kind === 'reply' && m.rid === 9)")
    assert p.evaluate("window.__pushes.find((m) => m.kind === 'reply' && m.rid === 9)") == {
        "kind": "reply", "rid": 9, "ok": True, "result": {"confirmed": True, "status": "applied"}}
    posted = p.evaluate("window.__posted")
    assert [{k: v for k, v in m.items() if k != "id"} for m in posted if m["type"] == "mark_applied"] == [
        {"type": "mark_applied", "job_id": 42}]
    assert not [m for m in posted if m["type"] == "job_update"]
    p.wait_for_function("window.__pushes.some((m) => m.app?.job?.status === 'applied')")   # the tab's view says so


def test_a_resume_event_with_a_usage_limit_pauses_automatic_reading(page_for, dom_bundle):
    reset = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(microsecond=0)
    p = background(page_for, dom_bundle, {"digest": digest_of("url:x")})
    p.evaluate("(r) => window.__helperSays({event: 'resume_status', job_id: 42, state: 'failed', error: 'limit', code: 'usage_limit', reset_at: r})",
               reset.isoformat())
    p.wait_for_function("window.__pushes.at(-1).pausedUntil")
    assert p.evaluate("window.__pushes.at(-1).pausedUntil") == int(reset.timestamp() * 1000)
    p.evaluate(SAY, [PAGE | {"url": POSTING}, 0])
    p.wait_for_timeout(150)
    assert digests(p) == []
