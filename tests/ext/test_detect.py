import pytest

LINKEDIN = "https://www.linkedin.com/jobs/search/?currentJobId=4012345678"


def test_jsonld_posting_detected(page_for):
    p = page_for("posting_jsonld.html")
    assert p.evaluate("__jc.detect.isPosting(document, location.href)") is True


def test_linkedin_search_url_detected_with_hint(page_for):
    p = page_for("linkedin_search.html", LINKEDIN)
    assert p.evaluate("__jc.detect.isPosting(document, location.href)") is True
    assert p.evaluate("__jc.detect.selectedHint(location.href)") == "4012345678"


def test_indeed_viewjob_and_vjk_hint(page_for):
    p = page_for("indeed_viewjob.html", "https://www.indeed.com/viewjob?jk=abc")
    assert p.evaluate("__jc.detect.isPosting(document, location.href)") is True
    assert p.evaluate("__jc.detect.selectedHint('https://www.indeed.com/jobs?q=x&vjk=9f8e7d')") == "9f8e7d"
    assert p.evaluate("__jc.detect.selectedHint('https://www.indeed.com/jobs?q=x')") is None


def test_indeed_posting_is_shown_once_its_description_is(page_for):
    p = page_for("plain_article.html", "https://ca.indeed.com/jobs?q=dev&vjk=9f8e7d")
    assert p.evaluate("__jc.detect.postingShown(document, location.href)") is False   # the pane's placeholder
    p.evaluate("""() => { const h = document.createElement('h4');
        h.dataset.testid = 'vj-job-description-heading'; h.textContent = 'Full job description';
        document.body.append(h) }""")
    assert p.evaluate("__jc.detect.postingShown(document, location.href)") is True


def test_indeed_older_markup_posting_is_shown(page_for):
    p = page_for("indeed_viewjob.html", "https://www.indeed.com/viewjob?jk=abc")
    assert p.evaluate("__jc.detect.postingShown(document, location.href)") is True


def test_a_site_without_a_posting_marker_is_shown_at_once(page_for):
    p = page_for("plain_article.html")
    assert p.evaluate("__jc.detect.postingShown(document, location.href)") is True


def test_url_patterns_case_insensitive_and_negative(page_for):
    p = page_for("plain_article.html")
    ok = p.evaluate("""[
      'https://boards.greenhouse.io/acme/jobs/1', 'https://JOBS.LEVER.CO/acme/1',
      'https://acme.wd1.myworkdayjobs.com/en/x', 'https://www.linkedin.com/jobs/view/123',
      'https://www.glassdoor.com/job-listing/x-JV.htm',
      'https://apply.workable.com/acme/j/ABC123/', 'https://acme.bamboohr.com/careers/42',
      'https://acme.recruitee.com/o/backend-developer', 'https://jobs.jobvite.com/acme/job/oAbc1',
      'https://acme.breezy.hr/p/abc123-backend-developer', 'https://acme.teamtailor.com/jobs/123-backend',
      'https://www.jobbank.gc.ca/jobsearch/jobposting/12345678', 'https://wellfound.com/jobs/123-backend',
      'https://ats.rippling.com/acme/jobs/1f2e', 'https://acme.pinpointhq.com/en/postings/1f2e',
      'https://jobs.dayforcehcm.com/en-US/acme/CANDIDATEPORTAL/jobs/123',
      'https://acme.taleo.net/careersection/2/jobdetail.ftl?job=123',
    ].map(u => __jc.detect.isPosting(document, u))""")
    assert all(ok)
    assert p.evaluate("__jc.detect.isPosting(document, 'https://site.test/blog')") is False


@pytest.mark.parametrize("fixture, url", [
    ("generic_posting.html", "https://www.northwind.test/team/backend-developer"),   # no telling URL, no structured data
    ("generic_posting_fr.html", "https://carrieres.nordvent.test/p/42"),
    ("posting_microdata.html", "https://site.test/x"),
])
def test_a_posting_on_an_unknown_site_is_detected_from_its_content(page_for, fixture, url):
    assert page_for(fixture, url).evaluate("__jc.detect.isPosting(document, location.href)") is True


@pytest.mark.parametrize("fixture, url", [
    ("resume_tips.html", "https://blog.example.test/resume-tips"),        # résumé headings, "full-time", "contract"
    ("shop_coupon.html", "https://shop.example.test/cart"),               # "Apply", "Benefits", "$120 a year"
    ("plain_article.html", "https://example.com/jobs/view/1"),            # a job word in the URL alone
    ("generic_posting.html", "https://www.linkedin.com/feed/"),           # a job board's other pages: its URLs decide
])
def test_pages_that_look_only_a_little_like_postings_are_not(page_for, fixture, url):
    assert page_for(fixture, url).evaluate("__jc.detect.isPosting(document, location.href)") is False


@pytest.mark.parametrize("url, posting", [("https://acme.test/careers/123", True), ("https://acme.test/p/123", False)])
def test_a_job_word_in_the_url_lowers_the_bar(page_for, url, posting):
    p = page_for("plain_article.html", url)
    p.evaluate("""() => { document.body.innerHTML = '<main><h1>Backend Developer</h1><h2>Responsibilities</h2>'
        + '<p>Build services.</p><a href="#">Apply now</a></main>'; }""")
    assert p.evaluate("__jc.detect.isPosting(document, location.href)") is posting


def test_qualified_headings_and_decorated_apply_buttons_count(page_for):
    # as on the City of Toronto's job site: "Key Qualifications:", "Apply now »"
    p = page_for("plain_article.html", "https://city.test/p/1")
    p.evaluate("""() => { document.body.innerHTML = '<main><h1>Shift Leader</h1><p>Job Type: Part-Time</p>'
        + '<p>Key Qualifications:</p><p>Five years of shift supervision.</p><a href="#">Apply now »</a></main>'; }""")
    assert p.evaluate("__jc.detect.isPosting(document, location.href)") is True


def test_plain_article_not_posting(page_for):
    p = page_for("plain_article.html")
    assert p.evaluate("__jc.detect.isPosting(document, location.href)") is False


def test_visible_text_drops_nav_footer_when_over_cap(page_for):
    p = page_for("linkedin_search.html", LINKEDIN)
    full = p.evaluate("__jc.pagetext.visibleMainText(document)")
    assert "NAVHOME" in full and "FOOTERLEGAL" in full and len(full) > 500
    text = p.evaluate("__jc.pagetext.visibleMainText(document, 500)")
    for chrome in ("NAVHOME", "FOOTERLEGAL", "ASIDEPROMO", "Global Header"):
        assert chrome not in text
    assert "DETAILBODY" in text and "Platform Engineer" in text
    # the live page is untouched
    assert p.evaluate("!!document.querySelector('nav') && !!document.querySelector('footer')")


def test_truncates_when_still_over_cap(page_for):
    p = page_for("linkedin_search.html", LINKEDIN)
    text = p.evaluate("__jc.pagetext.visibleMainText(document, 40)")
    assert len(text) == 40


def test_hidden_text_excluded(page_for):
    p = page_for("plain_article.html")
    text = p.evaluate("__jc.pagetext.visibleMainText(document)")
    assert "bake bread" in text and "HIDDENSECRET" not in text


def test_invalid_jsonld_skipped(page_for):
    p = page_for("plain_article.html")
    assert p.evaluate("__jc.pagetext.jsonLd(document)") == []
    p2 = page_for("posting_jsonld.html")
    blocks = p2.evaluate("__jc.pagetext.jsonLd(document)")
    assert len(blocks) == 1 and blocks[0]["@type"] == "JobPosting"


def test_url_false_positives(page_for):
    p = page_for("plain_article.html")
    urls = ["https://site.test/apply", "https://example.com/search?jl=5", "https://example.com/?vjk=abc",
            "https://example.com/viewjobs", "https://example.com/jobs/view/1"]
    assert p.evaluate("(us) => us.map(u => __jc.detect.isPosting(document, u))", urls) == [False] * 5


def test_jsonld_shapes_detected(page_for):
    p = page_for("plain_article.html")
    shapes = [
        '[{"@type":"Thing"},{"@type":"JobPosting"}]',
        '{"@graph":[{"@type":"WebPage"},{"@type":"JobPosting"}]}',
        '{"@type":["Thing","JobPosting"]}',
        '{"@type":"Article"}',
    ]
    got = p.evaluate("""(shapes) => shapes.map(s => {
      const d = document.implementation.createHTMLDocument('');
      const el = d.createElement('script'); el.type = 'application/ld+json'; el.textContent = s;
      d.head.append(el); return __jc.detect.isPosting(d, 'https://site.test/');
    })""", shapes)
    assert got == [True, True, True, False]


def test_watch_url(page_for):
    p = page_for("plain_article.html")
    p.evaluate("window.seen = []; window.stopWatch = __jc.detect.watchUrl(u => window.seen.push(u)); 0")
    p.wait_for_timeout(700)
    assert p.evaluate("window.seen") == []
    p.evaluate("history.pushState({}, '', '/next')")
    p.wait_for_timeout(900)
    assert p.evaluate("window.seen") == ["https://site.test/next"]
    p.evaluate("window.stopWatch(); history.pushState({}, '', '/later')")
    p.wait_for_timeout(900)
    assert p.evaluate("window.seen.length") == 1


def test_under_cap_returns_everything(page_for):
    p = page_for("article_header.html")
    text = p.evaluate("__jc.pagetext.visibleMainText(document)")
    assert text == p.evaluate("document.body.innerText")
    assert "NAVLINKONE" in text and "FOOTERTEXT" in text


def test_over_cap_keeps_article_header_drops_nav(page_for):
    p = page_for("article_header.html")
    n = p.evaluate("document.body.innerText.length")
    text = p.evaluate("(c) => __jc.pagetext.visibleMainText(document, c)", n - 1)
    assert "ARTICLETITLE" in text and "ARTICLECO" in text and "BODYTEXT" in text
    assert "NAVLINKONE" not in text and "NAVSPACED" not in text and "FOOTERTEXT" not in text
    assert "HIDDENBODY" not in text


def test_cut_does_not_split_surrogate_pair(page_for):
    p = page_for("article_header.html")
    p.evaluate(r"document.querySelector('article').append('\u{1F600}'.repeat(3))")
    for cap in range(60, 90):
        t = p.evaluate("(c) => __jc.pagetext.visibleMainText(document, c)", cap)
        assert len(t) <= cap
        assert not (0xD800 <= ord(t[-1]) <= 0xDBFF)

# ---- form detection, settling, Apply clicks (from test_session.py)

LINKEDIN_VIEW = "https://www.linkedin.com/jobs/view/4012345678/"
WORKDAY = "https://acme.wd3.myworkdayjobs.com/en-US/careers/job/apply"
FORM = "__jc.detect.isApplicationForm(document, location.href)"


def test_application_form_detection(page_for):
    assert page_for("lever_apply.html").evaluate(FORM) is True              # 3+ fields and a file input
    assert page_for("ashby_apply.html").evaluate(FORM) is True
    assert page_for("linkedin_easy_apply.html", LINKEDIN_VIEW).evaluate(FORM) is True   # the Easy Apply dialog
    assert page_for("linkedin_easy_apply.html").evaluate(FORM) is True      # its 3 fields alone have no file or submit
    assert page_for("login.html").evaluate(FORM) is False
    assert page_for("login.html", "https://jobs.lever.co/acme/1/apply").evaluate(FORM) is False   # a password wins
    assert page_for("plain_article.html").evaluate(FORM) is False
    assert page_for("plain_article.html", "https://jobs.lever.co/acme/1/apply").evaluate(FORM) is True   # apply URL
    assert page_for("plain_article.html", "https://site.test/applying-for-jobs").evaluate(FORM) is False
    # a job board's own pages (search, postings) never count by their fields; only its apply flows do
    assert page_for("lever_apply.html", LINKEDIN).evaluate(FORM) is False
    assert page_for("linkedin_search.html", LINKEDIN).evaluate(FORM) is False


def test_detection_is_synchronous_and_never_opens_a_combobox(page_for):
    p = page_for("workday_step.html")
    signals = p.evaluate("__jc.snapshot.formSignals(document)")
    assert signals["fields"] >= 3 and signals["file"] is False and signals["submit"] is False
    assert p.evaluate(f"[{FORM}, window.__listboxOpens || 0]") == [False, 0]
    p = page_for("workday_step.html", WORKDAY)
    assert p.evaluate(f"(() => {{ const r = {FORM}; return [r === true, window.__listboxOpens || 0]; }})()") == [True, 0]
    # fields in site chrome (a header search box) don't make a page a form
    p = page_for("plain_article.html")
    p.evaluate("""() => document.body.insertAdjacentHTML('afterbegin', '<header><input aria-label=a><input aria-label=b>'
      + '<input aria-label=c><button type=submit>Go</button></header>')""")
    assert p.evaluate("__jc.snapshot.formSignals(document).fields") == 0 and p.evaluate(FORM) is False


def test_settle_waits_for_quiet_ignores_attributes_and_busy_and_is_capped(page_for):
    p = page_for("plain_article.html")
    r = p.evaluate("""async () => {
      const calls = []; let busy = false; const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const stop = __jc.settle.watchSettle(document, () => calls.push(Date.now()), () => busy, {quietMs: 100, capMs: 400});
      document.body.setAttribute('data-x', '1'); await wait(250);
      const afterAttr = calls.length;
      busy = true; document.body.append(document.createElement('div')); await wait(250); busy = false;
      const afterBusy = calls.length;
      document.body.append(document.createElement('div')); await wait(250);
      const afterChild = calls.length;
      const t0 = Date.now(); const id = setInterval(() => document.body.append(document.createElement('i')), 30);
      await wait(700); clearInterval(id); stop();
      const capped = calls.slice(afterChild).map((t) => t - t0);
      return [afterAttr, afterBusy, afterChild, capped.length >= 1 && capped[0] >= 350 && capped[0] < 600]; }""")
    assert r == [0, 0, 1, True]


def test_apply_click_ignores_filter_toggles_and_search_or_navigation_chrome(page_for):
    # LinkedIn's "Easy Apply" search filter pill on /jobs/search?currentJobId=...: a toggle, not an Apply
    p = page_for("posting_jsonld.html")
    p.evaluate("""() => { window.__n = 0;
      document.body.insertAdjacentHTML('afterbegin', '<header id=site><a id=hdr href="#h">Apply</a></header>'
        + '<nav><a id=nav href="#n">Easy Apply jobs</a></nav>'
        + '<div role=search><button type=button id=insearch>Easy Apply</button></div>'
        + '<div role=toolbar><button type=button id=intool>Easy Apply</button></div>');
      document.querySelector('main').insertAdjacentHTML('beforeend',
        '<button type=button id=pill aria-pressed=false>Easy Apply</button>'
        + '<button type=button id=chk role=checkbox aria-checked=false>Easy Apply</button>'
        + '<div role=tablist><button type=button id=tab role=tab aria-selected=false>Apply</button></div>'
        + '<article><header><h1>Backend Developer</h1><button type=button id=real>Apply for this job</button></header></article>');
      __jc.settle.watchApplyClicks(document, () => window.__n++); }""")
    for sel in ("#hdr", "#nav", "#insearch", "#intool", "#pill", "#chk", "#tab"):
        p.click(sel)
    assert p.evaluate("window.__n") == 0
    p.click("#real")                                                       # the posting's own header: an Apply
    assert p.evaluate("window.__n") == 1


def test_apply_click_reported_and_not_blocked(page_for):
    p = page_for("posting_jsonld.html")
    p.context.route("https://site.test/apply/1", lambda r: r.fulfill(status=200, content_type="text/html", body="<p>Form</p>"))
    p.evaluate("""() => { document.querySelector('main').insertAdjacentHTML('beforeend',
        '<button type=button id=save>Save job</button><button type=button id=easy><span>Easy Apply</span></button>'
        + '<a id=apply href="/apply/1">Apply now</a>');
      sessionStorage.setItem('applied', '0');
      __jc.settle.watchApplyClicks(document, () => sessionStorage.setItem('applied', String(+sessionStorage.getItem('applied') + 1))); }""")
    p.click("#save")
    assert p.evaluate("sessionStorage.getItem('applied')") == "0"
    p.click("#easy span")                                                   # a click inside the button counts
    assert p.evaluate("sessionStorage.getItem('applied')") == "1"
    with p.expect_navigation():
        p.click("#apply")
    assert p.url == "https://site.test/apply/1"                            # the click still navigates
    assert p.evaluate("sessionStorage.getItem('applied')") == "2"
    # not on a page that isn't a posting
    p = page_for("plain_article.html")
    p.evaluate("""() => { document.body.insertAdjacentHTML('beforeend', '<button type=button id=b>Apply</button>');
      window.__n = 0; __jc.settle.watchApplyClicks(document, () => window.__n++); }""")
    p.click("#b")
    assert p.evaluate("window.__n") == 0


