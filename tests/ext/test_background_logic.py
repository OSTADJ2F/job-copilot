def test_wait_returns_at_once_without_previous_text(page_for):
    r = page_for("plain_article.html").evaluate(
        "async () => await __jc.waitForNewText(() => 'A', null, 10, 1000)")
    assert r == "A"


def test_wait_returns_when_text_changes_after_delay(page_for):
    r = page_for("plain_article.html").evaluate("""async () => {
        let text = 'A'; setTimeout(() => { text = 'B' }, 120);
        const t0 = Date.now();
        const got = await __jc.waitForNewText(() => text, 'A', 20, 3000);
        return [got, Date.now() - t0 < 2000] }""")
    assert r == ["B", True]


def test_wait_times_out_with_current_text(page_for):
    r = page_for("plain_article.html").evaluate("""async () => {
        const t0 = Date.now();
        const got = await __jc.waitForNewText(() => 'A', 'A', 20, 150);
        const dt = Date.now() - t0;
        return [got, dt >= 140 && dt < 2000] }""")
    assert r == ["A", True]


def test_in_flight_dedupe_only_for_identical_reading_request(page_for):
    r = page_for("plain_article.html").evaluate("""() => {
        const k = __jc.requestKey('u', 'hello');
        const same = __jc.isInFlight({url: 'u', status: 'reading', reqKey: k}, k);
        const other = __jc.isInFlight({url: 'u', status: 'reading', reqKey: k}, __jc.requestKey('u', 'hellp'));
        const done = __jc.isInFlight({url: 'u', status: 'ready', reqKey: k}, k);
        const none = __jc.isInFlight(null, k);
        return [same, other, done, none, k === __jc.requestKey('u', 'hello')] }""")
    assert r == [True, False, False, False, True]
