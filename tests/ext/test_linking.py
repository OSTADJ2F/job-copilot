"""Linking a tab's application to the right job (R48): which site a URL belongs to, a posting skipped while automatic
reading is off or paused, and a top-frame navigation to another site. Each linking test asserts what the NEXT form in
the tab links to, through the real background script with a fake helper, frames and panel."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.ext.test_session import FAKE_BACKGROUND_CHROME, PANEL, SAY, STARTED, bg, fld, form, on_form, plan, fill_item

PAGE = {"kind": "page", "text": "Backend Developer at Acme", "jsonld": [], "hint": None}
OTHER = {"job_id": 43, "title": "Platform Engineer", "company": "Beta", "status": "applying"}


# ---- which site a URL belongs to (R48 c)

@pytest.mark.parametrize("url, site", [
    ("https://jobs.acme.com/p/1", "acme.com"),
    ("https://careers.acme.co.uk/apply", "acme.co.uk"),
    ("https://www.beta.com.au/jobs", "beta.com.au"),
    ("https://jobs.gamma.gc.ca/x", "gamma.gc.ca"),
    ("https://boards.greenhouse.io/acme/jobs/1", "boards.greenhouse.io/acme"),
    ("https://job-boards.greenhouse.io/Acme/jobs/1", "job-boards.greenhouse.io/acme"),
    ("https://boards.greenhouse.io/embed/job_app?for=beta&token=1", "boards.greenhouse.io/beta"),
    ("https://jobs.lever.co/acme/1234/apply", "jobs.lever.co/acme"),
    ("https://jobs.ashbyhq.com/acme/1/application", "jobs.ashbyhq.com/acme"),
    ("https://apply.workable.com/acme/j/1/", "apply.workable.com/acme"),
    ("https://jobs.smartrecruiters.com/Acme/1", "jobs.smartrecruiters.com/acme"),
    ("https://jobs.jobvite.com/acme/job/1", "jobs.jobvite.com/acme"),
    ("https://acme.wd3.myworkdayjobs.com/en-US/careers/job/1", "acme.wd3.myworkdayjobs.com"),
    ("https://careers-acme.icims.com/jobs/1/job", "careers-acme.icims.com"),
    ("http://localhost:8000/apply", "localhost"),
    ("not a url", ""),
])
def test_site_of(page_for, url, site):
    assert page_for("plain_article.html").evaluate("(u) => __jc.siteId.siteOf(u)", url) == site


@pytest.mark.parametrize("before, after, relinks", [
    ("https://boards.greenhouse.io/acme/jobs/1", "https://boards.greenhouse.io/beta/jobs/2", True),   # two companies
    ("https://boards.greenhouse.io/acme/jobs/1", "https://boards.greenhouse.io/acme/jobs/1/confirm", False),
    ("https://careers.acme.co.uk/apply", "https://jobs.beta.co.uk/apply", True),
    ("https://acme.wd3.myworkdayjobs.com/a", "https://beta.wd5.myworkdayjobs.com/a", True),
    ("https://jobs.lever.co/acme/1/apply", "https://jobs.lever.co/acme/1/thanks", False),
])
def test_a_top_frame_navigation_on_a_shared_host_relinks_only_for_another_company(page_for, before, after, relinks):
    p = bg(page_for, {"own": {"key": "url:own"}, "replies": {"start_application": STARTED, "fill_plan": plan(fill_item("0:0"))}})
    on_form(p, 7, 0, form(0, [fld("0:0")]) | {"url": before})
    assert p.evaluate("window.__apps.job(7).job_id") == 42
    p.evaluate("(u) => window.__apps.dropFrames(7, 0, u)", after)
    assert (p.evaluate("window.__apps.job(7)") is None) == relinks


# ---- a posting skipped while automatic reading is off or paused (R48 a)

URL1, URL2 = "https://jobs.example.test/view/1", "https://jobs.example.test/view/2"
OFF = {"__sitePatch": {"jobs.example.test": {"postings": "manual"}}}   # the site's postings are read only when asked


def background(page_for, dom_bundle, replies):
    p = page_for("plain_article.html")
    p.evaluate(FAKE_BACKGROUND_CHROME, {"ping": {}, **replies})
    p.add_script_tag(path=str(dom_bundle.parent / "background.js"))
    p.evaluate(PANEL)
    return p


def posted(p, kind):
    return [m for m in p.evaluate("window.__posted") if m["type"] == kind]


def digest_of(key):
    return {"key": key, "cached": False, "found": True, "digest": {"title": key, "company": "Acme"}}


def usage_limit(seconds):
    reset = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()
    return {"error": "Claude usage limit reached", "code": "usage_limit", "reset_at": reset}


def pause_for(p, seconds):
    p.evaluate("(r) => window.__helperSays({event: 'resume_status', job_id: 42, state: 'failed', code: 'usage_limit', reset_at: r})",
               usage_limit(seconds)["reset_at"])
    p.wait_for_function("window.__pushes.at(-1).pausedUntil")


def test_a_posting_skipped_while_the_site_reads_postings_only_when_asked_forgets_the_tabs_old_one(page_for, dom_bundle):
    # a job board's search page, read by hand for job 1 and applied to; then the user selects job 2 (an SPA URL change)
    p = background(page_for, dom_bundle, OFF | {
        "digest": {"byUrl": {URL1: digest_of("url:1")}}, "link": {"found": True, "key": "url:2"},
        "start_application": {"byKey": {"url:1": STARTED, "url:2": OTHER}}, "fill_plan": "computed"})
    p.evaluate("(m) => { window.__readPage = m; }", PAGE | {"url": URL1})
    p.evaluate("() => window.__panelSays({kind: 'read_posting', tabId: 7})")
    p.wait_for_function("window.__posted.some((m) => m.type === 'digest')")
    p.evaluate(SAY, [form(0, [fld("0:0", "Name")]) | {"url": URL1}, 0])     # Easy Apply for job 1
    p.wait_for_function("window.__posted.some((m) => m.type === 'fill_plan')")
    p.evaluate(SAY, [form(0, []) | {"url": URL1}, 0])                       # the dialog closes
    p.evaluate(SAY, [PAGE | {"url": URL2}, 0])                              # job 2: not read (postings only when asked)
    p.evaluate(SAY, [form(0, [fld("0:5", "Phone")]) | {"url": URL2}, 0])     # Easy Apply for job 2
    p.wait_for_function("window.__posted.filter((m) => m.type === 'fill_plan').length === 2")
    assert [m["url"] for m in posted(p, "digest")] == [URL1]
    assert [m["key"] for m in posted(p, "start_application")] == ["url:1", "url:2"]   # the helper's link found job 2
    assert [m["job_id"] for m in posted(p, "fill_plan")] == [42, 43]


def test_a_posting_skipped_while_paused_links_nothing_rather_than_the_old_job(page_for, dom_bundle):
    p = background(page_for, dom_bundle, {
        "digest": {"byUrl": {URL1: digest_of("url:1"), URL2: usage_limit(3 * 3600)}}, "link": {"found": False},
        "start_application": STARTED, "fill_plan": "computed"})
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])
    p.evaluate(SAY, [form(0, [fld("0:0", "Name")]) | {"url": URL1}, 0])
    p.wait_for_function("window.__posted.some((m) => m.type === 'fill_plan')")
    pause_for(p, 3 * 3600)
    p.evaluate(SAY, [form(0, []) | {"url": URL1}, 0])
    p.evaluate(SAY, [PAGE | {"url": URL2}, 0])                              # paused: not read
    p.evaluate(SAY, [form(0, [fld("0:5", "Phone")]) | {"url": URL2}, 0])
    p.wait_for_function("window.__posted.filter((m) => m.type === 'digest').length === 2", timeout=3000)   # the form page
    p.wait_for_function("window.__pushes.at(-1).app && window.__pushes.at(-1).app.status === 'error'")
    assert [m["url"] for m in posted(p, "digest")] == [URL1, URL2]
    assert [m["key"] for m in posted(p, "start_application")] == ["url:1"]
    assert len(posted(p, "fill_plan")) == 1                                 # never planned for job 1's job


def test_a_skipped_posting_is_read_once_the_site_reads_postings_by_itself(page_for, dom_bundle):
    p = background(page_for, dom_bundle, OFF | {"digest": digest_of("url:1")})
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])
    p.wait_for_timeout(150)
    assert posted(p, "digest") == []
    p.evaluate("() => window.__panelSays({kind: 'settings_patch', patch: {scope: 'site', host: 'jobs.example.test', patch: {postings: 'auto'}}})")
    p.wait_for_function("window.__posted.some((m) => m.type === 'digest')", timeout=3000)
    assert [m["url"] for m in posted(p, "digest")] == [URL1]


def test_a_skipped_posting_is_not_read_after_the_tab_moved_on(page_for, dom_bundle):
    p = background(page_for, dom_bundle, OFF | {"digest": digest_of("url:1")})
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])
    p.evaluate("() => window.__on.updated[0](7, {url: 'https://jobs.example.test/view/3'})")
    p.evaluate("() => window.__panelSays({kind: 'settings_patch', patch: {scope: 'site', host: 'jobs.example.test', patch: {postings: 'auto'}}})")
    p.wait_for_timeout(300)
    assert posted(p, "digest") == []


def test_a_posting_skipped_while_paused_is_read_when_the_pause_ends(page_for, dom_bundle):
    p = background(page_for, dom_bundle, {"digest": digest_of("url:1")})
    pause_for(p, 1.5)
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])
    p.wait_for_timeout(300)
    assert posted(p, "digest") == []
    p.wait_for_function("window.__posted.some((m) => m.type === 'digest')", timeout=5000)
    assert [m["url"] for m in posted(p, "digest")] == [URL1]


# ---- a top-frame navigation to another site (R48 b)

ATS = "https://careers.other.test/apply"
CROSS = {"digest": {"byUrl": {URL1: digest_of("url:1")}}, "link": {"found": True, "key": "url:2"},
         "start_application": {"byKey": {"url:1": STARTED, "url:2": OTHER}}, "fill_plan": "computed"}


def commit(p, url, transition, quals=(), tab=7):
    p.evaluate("([t, u, k, q]) => window.__on.committed[0]({tabId: t, frameId: 0, url: u, transitionType: k, transitionQualifiers: q})",
               [tab, url, transition, list(quals)])


def next_form_links_to(p, url=ATS, tab=7):
    """The job the next form in the tab is planned for."""
    n = len(posted(p, "fill_plan"))
    p.evaluate(SAY, [form(0, [fld("0:0", "Name")]) | {"url": url}, 0, tab])
    p.wait_for_function("(n) => window.__posted.filter((m) => m.type === 'fill_plan').length > n", arg=n)
    return posted(p, "fill_plan")[-1]["job_id"]


@pytest.mark.parametrize("transition, quals, clicked, keeps", [
    ("typed", ["from_address_bar"], False, False),
    ("typed", [], True, False),                         # typed by hand: never Apply, even right after a click
    ("auto_bookmark", [], True, False),
    ("generated", ["from_address_bar"], True, False),
    ("link", [], False, False),                         # a search result or an email link, no Apply click
    ("link", ["forward_back"], True, False),
    ("link", [], True, True),                           # the user followed Apply to the company's ATS
    ("form_submit", [], True, True),
    ("auto_toplevel", ["client_redirect"], True, True),
], ids=["typed", "typed-after-click", "bookmark", "generated", "link-without-click", "back", "apply-link", "apply-form",
        "apply-redirect"])
def test_a_navigation_to_another_site_keeps_the_tabs_posting_only_when_following_apply(page_for, dom_bundle, transition,
                                                                                       quals, clicked, keeps):
    p = background(page_for, dom_bundle, CROSS)
    commit(p, URL1, "typed")
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])                              # posting 1, read in this tab
    p.wait_for_function("window.__pushes.at(-1).state && window.__pushes.at(-1).state.status === 'ready'")
    if clicked:
        p.evaluate(SAY, [{"kind": "apply_clicked", "url": URL1}, 0])
    commit(p, ATS, transition, quals)
    assert next_form_links_to(p) == (42 if keeps else 43)


def test_an_apply_click_long_ago_is_not_followed(page_for, dom_bundle):
    p = background(page_for, dom_bundle, CROSS)
    commit(p, URL1, "typed")
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])
    p.wait_for_function("window.__pushes.at(-1).state && window.__pushes.at(-1).state.status === 'ready'")
    p.evaluate(SAY, [{"kind": "apply_clicked", "url": URL1}, 0])
    p.evaluate("() => { const now = Date.now; Date.now = () => now() + 11 * 60 * 1000; }")
    commit(p, ATS, "link")
    assert next_form_links_to(p) == 43


def test_a_step_on_the_same_site_keeps_the_tabs_posting(page_for, dom_bundle):
    p = background(page_for, dom_bundle, CROSS)
    commit(p, URL1, "typed")
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])
    p.wait_for_function("window.__pushes.at(-1).state && window.__pushes.at(-1).state.status === 'ready'")
    commit(p, "https://apply.example.test/form", "typed")                  # the same company's site
    assert next_form_links_to(p, "https://apply.example.test/form") == 42


def test_a_tab_opened_by_apply_keeps_its_openers_posting_until_the_user_goes_elsewhere_by_hand(page_for, dom_bundle):
    p = background(page_for, dom_bundle, CROSS)
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])                              # tab 7 shows posting 1
    p.wait_for_function("window.__pushes.at(-1).state && window.__pushes.at(-1).state.status === 'ready'")
    p.evaluate("() => { window.__openerOf = {8: 7}; window.__on.created[0]({id: 8, openerTabId: 7}); }")
    commit(p, "https://jobs.example.test/redirect?to=ats", "link", tab=8)  # Apply opened tab 8, through a redirect
    commit(p, ATS, "link", ["server_redirect"], tab=8)
    assert next_form_links_to(p, tab=8) == 42
    commit(p, "https://careers.third.test/apply", "typed", ["from_address_bar"], tab=8)
    assert next_form_links_to(p, "https://careers.third.test/apply", tab=8) == 43


# ---- a digest still in flight when the tab moves on (Ruling 56)

SLOW = {"byUrl": {URL1: digest_of("url:1") | {"delay": 800}}}


def test_a_digest_in_flight_when_the_tab_goes_to_another_site_by_hand_is_not_remembered(page_for, dom_bundle):
    p = background(page_for, dom_bundle, CROSS | {"digest": SLOW})
    commit(p, URL1, "typed")
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])                              # posting 1: its digest in flight
    p.wait_for_function("window.__posted.some((m) => m.type === 'digest')")
    commit(p, ATS, "typed", ["from_address_bar"])                          # typed to company B while it is read
    p.evaluate("(u) => window.__on.updated[0](7, {url: u})", ATS)          # Chrome's onUpdated for the new URL
    p.wait_for_timeout(1200)                                               # posting 1's digest comes back
    assert next_form_links_to(p) == 43


def test_a_digest_in_flight_when_another_posting_is_skipped_is_not_remembered(page_for, dom_bundle):
    p = background(page_for, dom_bundle, OFF | {"digest": SLOW, "link": {"found": True, "key": "url:2"},
                                                "start_application": {"byKey": {"url:1": STARTED, "url:2": OTHER}},
                                                "fill_plan": "computed"})
    p.evaluate("(m) => { window.__readPage = m; }", PAGE | {"url": URL1})
    p.evaluate("() => window.__panelSays({kind: 'read_posting', tabId: 7})")   # Read this posting (auto-digest off)
    p.wait_for_function("window.__posted.some((m) => m.type === 'digest')")
    p.evaluate("(u) => window.__on.updated[0](7, {url: u})", URL2)          # the user selects job 2 (an SPA URL change)
    p.evaluate(SAY, [PAGE | {"url": URL2}, 0])                              # job 2: not read (postings only when asked)
    p.wait_for_timeout(1200)                                                # job 1's digest comes back
    assert next_form_links_to(p, URL2) == 43
    assert [m["key"] for m in posted(p, "start_application")] == ["url:2"]


def test_following_apply_while_the_posting_is_still_read_keeps_it(page_for, dom_bundle):
    p = background(page_for, dom_bundle, CROSS | {"digest": SLOW})
    commit(p, URL1, "typed")
    p.evaluate(SAY, [PAGE | {"url": URL1}, 0])                              # posting 1: its digest in flight
    p.wait_for_function("window.__posted.some((m) => m.type === 'digest')")
    p.evaluate(SAY, [{"kind": "apply_clicked", "url": URL1}, 0])           # Apply, before the digest is back
    commit(p, ATS, "link")
    p.evaluate("(u) => window.__on.updated[0](7, {url: u})", ATS)
    p.wait_for_timeout(1200)
    assert next_form_links_to(p) == 42


# ---- two-stage linking (Linking): match is free, start is the application

LINK = """(cfg) => { window.__cfg = cfg; window.__asks = []; window.__events = [];
  window.__L = new __jc.linking.Linking({
    ask: async (type, payload) => { __asks.push([type, payload]); const r = (__cfg.replies || {})[type];
      if (r && r.error) throw Object.assign(new Error(r.error), {code: r.code}); return r; },
    ownPosting: async () => __cfg.own ?? null, openerPosting: async () => __cfg.opener ?? null,
    prepare: () => __cfg.prepare ?? true, changed: () => {},
    linked: (t, j) => __events.push(['linked', j.key]), unlinked: () => __events.push(['unlinked']) }); }"""
LPAGE = {"doc": "d0", "url": "https://acme.example.test/apply", "title": "Backend Developer - Acme",
        "headings": ["Backend Developer"], "text": "Backend Developer at Acme", "jsonld": [], "has_password": False}
LSTARTED = {"job_id": 42, "title": "Backend Developer", "company": "Acme", "status": "applying"}


def linking(page_for, **cfg):
    p = page_for("plain_article.html")
    p.evaluate(LINK, cfg)
    return p


def test_match_changes_nothing(page_for):
    p = linking(page_for, replies={"link": {"found": True, "key": "k1", "title": "Backend Developer", "company": "Acme"}})
    ref = p.evaluate("(page) => __L.match(7, page)", LPAGE)
    assert ref == {"key": "k1", "title": "Backend Developer", "company": "Acme"}
    assert [a[0] for a in p.evaluate("__asks")] == ["link"]
    assert p.evaluate("__L.job(7) ?? null") is None and p.evaluate("__L.matched(7)")["key"] == "k1"


def test_start_sends_prepare_flag(page_for):
    p = linking(page_for, own={"key": "url:own"}, prepare=False, replies={"start_application": LSTARTED})
    job = p.evaluate("(page) => __L.start(7, page, false)", LPAGE)
    assert job == {"job_id": 42, "key": "url:own", "title": "Backend Developer", "company": "Acme", "status": "applying"}
    assert p.evaluate("__asks") == [["start_application", {"key": "url:own", "prepare": False}]]
    assert p.evaluate("__events") == [["linked", "url:own"]]


def test_start_without_match_digests_only_when_allowed(page_for):
    replies = {"link": {"found": False}, "digest": {"found": True, "key": "url:page", "digest": {"title": "T"}},
               "start_application": LSTARTED}
    p = linking(page_for, replies=replies)
    assert p.evaluate("(page) => __L.start(7, page, false)", LPAGE) is None
    assert [a[0] for a in p.evaluate("__asks")] == ["link"]
    p = linking(page_for, replies=replies)
    assert p.evaluate("(page) => __L.start(7, page, true)", LPAGE)["key"] == "url:page"
    assert [a[0] for a in p.evaluate("__asks")] == ["link", "digest", "start_application"]


@pytest.mark.parametrize("cfg, steps, key", [
    ({"opener": {"key": "linkedin:1"}, "own": {"key": "url:own"}}, [], "url:own"),
    ({"opener": {"key": "linkedin:1"}}, [], "linkedin:1"),
    ({"replies": {"link": {"found": True, "key": "k1", "job_id": 42}}}, ["link"], "k1"),
    ({"replies": {"link": {"found": False}, "digest": {"found": True, "key": "url:page", "digest": {}}}},
     ["link", "digest"], "url:page"),
], ids=["own-digest-wins-over-opener", "opener", "saved-job", "digest-the-page"])
def test_linking_order_two_stage(page_for, cfg, steps, key):
    cfg.setdefault("replies", {}).update(start_application=LSTARTED)
    p = linking(page_for, **cfg)
    job = p.evaluate("(page) => __L.start(7, page, true)", LPAGE)
    got = p.evaluate("__asks")
    assert [a[0] for a in got] == [*steps, "start_application"]
    assert got[len(steps)][1] == {"key": key, "prepare": True}
    if "link" in steps:
        assert got[0][1] == {"url": LPAGE["url"], "title": LPAGE["title"], "headings": LPAGE["headings"], "text": LPAGE["text"]}
    if "digest" in steps:
        assert got[1][1] == {"url": LPAGE["url"], "text": LPAGE["text"], "jsonld": [], "selected_hint": None}
    assert job["job_id"] == 42 and job["key"] == key


def test_relink_drops_a_start_in_flight_and_change_keeps_the_old_job_on_failure(page_for):
    p = linking(page_for, own={"key": "url:a"}, replies={"start_application": LSTARTED})
    r = p.evaluate("""async (page) => { const s = __L.start(7, page, false); __L.relink(7); return await s; }""", LPAGE)
    assert r is None and p.evaluate("__L.job(7) ?? null") is None
    assert p.evaluate("(page) => __L.start(7, page, false).then((j) => j.key)", LPAGE) == "url:a"
    p.evaluate("() => { __cfg.replies.start_application = {error: 'nope', code: 'bad_request'}; }")
    assert p.evaluate("__L.change(7, 'url:b')") == "failed"
    assert p.evaluate("__L.job(7).key") == "url:a"
