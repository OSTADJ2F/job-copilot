def test_wait_returns_at_once_without_previous_text(page_for):
    r = page_for("plain_article.html").evaluate(
        "async () => await __jc.waitForPosting(() => 'A', null, () => true, 10, 0, 1000)")
    assert r == "A"


def test_wait_returns_when_text_changes_after_delay(page_for):
    r = page_for("plain_article.html").evaluate("""async () => {
        let text = 'A'; setTimeout(() => { text = 'B' }, 120);
        const t0 = Date.now();
        const got = await __jc.waitForPosting(() => text, 'A', () => true, 20, 0, 3000);
        return [got, Date.now() - t0 < 2000] }""")
    assert r == ["B", True]


def test_wait_times_out_with_current_text(page_for):
    r = page_for("plain_article.html").evaluate("""async () => {
        const t0 = Date.now();
        const got = await __jc.waitForPosting(() => 'A', 'A', () => true, 20, 0, 150);
        const dt = Date.now() - t0;
        return [got, dt >= 140 && dt < 2000] }""")
    assert r == ["A", True]


def test_wait_holds_until_the_posting_is_shown(page_for):
    # Indeed's results page: the URL changes at once, its detail pane shows a placeholder, then the posting
    r = page_for("plain_article.html").evaluate("""async () => {
        let text = 'Results\\nLoading', shown = false;
        setTimeout(() => { text = 'Results\\nBackend Developer\\nFull job description'; shown = true }, 200);
        return await __jc.waitForPosting(() => text, null, () => shown, 20, 0, 3000) }""")
    assert r == "Results\nBackend Developer\nFull job description"


def test_wait_holds_until_the_text_stops_changing(page_for):
    # a page still filling in is read once it has been quiet for quietMs
    r = page_for("plain_article.html").evaluate("""async () => {
        let text = 'A'; setTimeout(() => { text = 'AB' }, 100); setTimeout(() => { text = 'ABC' }, 200);
        const t0 = Date.now();
        const got = await __jc.waitForPosting(() => text, null, () => true, 20, 150, 3000);
        return [got, Date.now() - t0 >= 330] }""")
    assert r == ["ABC", True]


def test_in_flight_dedupe_only_for_identical_reading_request(page_for):
    r = page_for("plain_article.html").evaluate("""() => {
        const k = __jc.requestKey('u', 'hello');
        const same = __jc.isInFlight({url: 'u', status: 'reading', reqKey: k}, k);
        const other = __jc.isInFlight({url: 'u', status: 'reading', reqKey: k}, __jc.requestKey('u', 'hellp'));
        const done = __jc.isInFlight({url: 'u', status: 'ready', reqKey: k}, k);
        const none = __jc.isInFlight(null, k);
        return [same, other, done, none, k === __jc.requestKey('u', 'hello')] }""")
    assert r == [True, False, False, False, True]
