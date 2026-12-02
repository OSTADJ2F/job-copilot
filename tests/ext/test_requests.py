def test_request_tracker_resolves_by_id(page_for):
    r = page_for("plain_article.html").evaluate("""async () => { const t = new __jc.RequestTracker();
        const sent = [];
        const p = t.send('ping', {x: 1}, (m) => sent.push(m));
        const q = t.send('ping', {}, (m) => sent.push(m));
        t.receive({id: sent[1].id, ok: true, result: 'second'});
        t.receive({id: sent[0].id, ok: true, result: 'first'});
        return [sent[0].type, sent[0].x, await p, await q] }""")
    assert r == ["ping", 1, "first", "second"]


def test_request_tracker_rejects_error_with_code(page_for):
    r = page_for("plain_article.html").evaluate("""async () => { const t = new __jc.RequestTracker();
        let sent; const p = t.send('digest', {}, (m) => { sent = m });
        t.receive({id: sent.id, ok: false, error: 'limit hit', code: 'usage_limit', reset_at: '5pm'});
        try { await p; return ['resolved'] } catch (e) { return [e.message, e.reset_at, e.code] } }""")
    assert r == ["usage_limit: limit hit", "5pm", "usage_limit"]


def test_request_tracker_rejects_pending_on_disconnect(page_for):
    r = page_for("plain_article.html").evaluate("""async () => { const t = new __jc.RequestTracker();
        const p = t.send('digest', {}, () => {}); t.failAll('helper_disconnected');
        try { await p; return 'resolved' } catch (e) { return e.message } }""")
    assert r == "helper_disconnected"


def test_request_tracker_ignores_unknown_id(page_for):
    r = page_for("plain_article.html").evaluate("""() => { const t = new __jc.RequestTracker();
        t.receive({id: 999, ok: true, result: 1}); return 'ok' }""")
    assert r == "ok"
