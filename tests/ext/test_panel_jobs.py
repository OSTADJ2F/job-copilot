"""The Jobs view (Task 24, ported from test_jobs.py's My jobs cases): every saved or applied job with its status, Mark
applied, outcome moves, notes, a text and a status filter, and a Documents button that pins the job in the dock."""


def row(**kw):
    return {"id": 1, "key": "url:a", "company": "Acme", "title": "Dev", "status": "saved", "applied_at": None,
            "url": "https://a.example.test/1"} | kw


ROWS = [row(id=1, key="url:a", status="applying"), row(id=2, key="url:b", status="applied", applied_at="2026-12-01T10:00:00+00:00"),
        row(id=3, key="url:c", status="interview", company="<img src=x onerror=window.__pwned=1>", title="<b>T</b>",
            url="javascript:alert(1)"),
        row(id=4, key="url:d", status="offer", company="Globex", title="Platform Engineer"),
        row(id=5, key="url:e", status="saved", company="Initech", title="Data Engineer")]


def sent(p, kind):
    return [m for m in p.evaluate("window.__sent") if m.get("kind") == kind]


def reply(p, kind, result=None, error=None, n=1):
    """Answer the n-th request of this kind (1-based) the panel sent."""
    p.wait_for_function("([k, n]) => window.__sent.filter((m) => m.kind === k).length >= n", arg=[kind, n])
    rid = sent(p, kind)[n - 1]["rid"]
    p.evaluate("([rid, result, error]) => window.__push(error ? {kind: 'reply', rid, ok: false, error} : {kind: 'reply', rid, ok: true, result})",
               [rid, result, error])


def jobs(panel_page, rows=ROWS):
    p = panel_page("linked_manual")
    p.get_by_role("tab", name="Jobs").click()
    reply(p, "jobs_load", {"jobs": rows})
    p.wait_for_selector("li.job")
    return p


def item(p, i):
    return p.locator("li.job").nth(i)


def test_rows_buttons_and_text_safety(panel_page):
    p = jobs(panel_page)
    buttons = [item(p, i).locator(".job-actions button").all_inner_texts() for i in range(5)]
    assert buttons == [["Mark applied"], ["Interview", "Rejected", "Offer", "Ghosted"], ["Offer", "Rejected", "Ghosted"], [],
                       ["Mark applied"]]
    links = [item(p, i).get_by_role("link", name="Open posting").count() for i in range(5)]
    assert links == [1, 1, 0, 1, 1]                                        # http(s) only
    assert item(p, 2).locator("b").inner_text() == "<img src=x onerror=window.__pwned=1> — <b>T</b>"   # shown as text
    assert p.locator("li.job img").count() == 0 and p.evaluate("window.__pwned || null") is None
    assert item(p, 1).locator(".meta").inner_text().startswith("applied · applied ")


def test_outcome_and_note_go_to_job_update_then_reload(panel_page):
    p = jobs(panel_page)
    item(p, 1).get_by_role("button", name="Interview").click()
    assert [{k: m[k] for k in ("job_id", "status")} for m in sent(p, "job_update")] == [{"job_id": 2, "status": "interview"}]
    assert item(p, 1).get_by_role("button", name="Rejected").is_disabled()            # busy while it goes
    reply(p, "job_update", {"key": "url:b"})
    reply(p, "jobs_load", {"jobs": ROWS}, n=2)                                         # then the list again
    item(p, 1).get_by_role("textbox", name="Note").fill("  Phone screen  ")
    item(p, 1).get_by_role("button", name="Add note").click()
    item(p, 0).get_by_role("button", name="Add note").click()                          # an empty note: nothing
    assert [m.get("note") for m in sent(p, "job_update")] == [None, "Phone screen"]


def test_a_draft_note_survives_a_view_switch_and_a_refusal_shows(panel_page):
    p = jobs(panel_page)
    item(p, 1).get_by_role("textbox", name="Note").fill("Recruiter call")
    p.get_by_role("tab", name="Page").click()
    p.get_by_role("tab", name="Jobs").click()
    reply(p, "jobs_load", {"jobs": ROWS}, n=2)
    p.wait_for_selector("li.job")
    assert item(p, 1).get_by_role("textbox", name="Note").input_value() == "Recruiter call"
    item(p, 1).get_by_role("button", name="Offer").click()
    reply(p, "job_update", error="not allowed: applied -> offer")
    p.wait_for_selector("text=not allowed: applied -> offer")
    assert item(p, 1).get_by_role("button", name="Offer").is_enabled()


def test_mark_applied_for_saved_and_applying_jobs(panel_page):
    p = jobs(panel_page)
    item(p, 4).get_by_role("button", name="Mark applied").click()
    assert [{k: m[k] for k in ("job_id", "key")} for m in sent(p, "job_mark_applied")] == [{"job_id": 5, "key": "url:e"}]
    reply(p, "job_mark_applied", {"status": "saved", "note": "the application folder is missing"})
    p.wait_for_selector("text=the application folder is missing")


def test_empty_loading_and_error(panel_page):
    p = panel_page("linked_manual")
    p.get_by_role("tab", name="Jobs").click()
    p.wait_for_selector("text=Loading your jobs…")
    reply(p, "jobs_load", error="helper_disconnected")
    p.wait_for_selector("text=Couldn't load your jobs: helper_disconnected")
    p.get_by_role("button", name="Try again").click()
    reply(p, "jobs_load", {"jobs": []}, n=2)
    p.wait_for_selector("text=No saved or applied jobs yet.")


def test_text_and_status_filters(panel_page):
    p = jobs(panel_page)
    p.get_by_role("textbox", name="Find a job").fill("engineer")
    assert p.locator("li.job b").all_inner_texts() == ["Globex — Platform Engineer", "Initech — Data Engineer"]
    p.get_by_role("combobox", name="Status").select_option("saved")
    assert p.locator("li.job b").all_inner_texts() == ["Initech — Data Engineer"]
    p.get_by_role("textbox", name="Find a job").fill("zzz")
    p.wait_for_selector("text=No job matches.")
    p.get_by_role("textbox", name="Find a job").fill("")
    p.get_by_role("combobox", name="Status").select_option("all")
    assert p.locator("li.job").count() == 5


def test_documents_button_pins_job(panel_page):
    p = jobs(panel_page)
    item(p, 3).get_by_role("button", name="Documents").click()
    assert sent(p, "docs_load")[-1] == {"kind": "docs_load", "pin": 4}
