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


def test_url_patterns_case_insensitive_and_negative(page_for):
    p = page_for("plain_article.html")
    ok = p.evaluate("""[
      'https://boards.greenhouse.io/acme/jobs/1', 'https://JOBS.LEVER.CO/acme/1',
      'https://acme.wd1.myworkdayjobs.com/en/x', 'https://www.linkedin.com/jobs/view/123',
      'https://www.glassdoor.com/job-listing/x-JV.htm',
    ].map(u => __jc.detect.isPosting(document, u))""")
    assert all(ok)
    assert p.evaluate("__jc.detect.isPosting(document, 'https://site.test/blog')") is False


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
