"""The Page view's résumé, cover letter, application and activity cards (Task 22), ported from the old panel's
résumé, cover letter and record sections."""
import pytest

APP = """(a) => { const s = structuredClone(window.__states.linked_manual); s.app = {...s.app, ...a.app};
  if (a.activity) s.activity = a.activity; window.__push(s); }"""

EDITS = [{"block_id": "p2.r0-0", "old": "Backend developer.", "new": "Backend developer, Python.", "reason": "the posting asks for Python",
          "reverted": False},
         {"block_id": "p3.r0-0", "old": "Led a team.", "new": "Led a team of 4.", "reason": "", "reverted": False}]


def show(p, **app):
    activity = app.pop("activity", None)
    p.evaluate(APP, {"app": app, "activity": activity})
    p.wait_for_selector("[aria-label='Application']")


def sent(p, kind=None):
    return [m for m in p.evaluate("window.__sent") if kind is None or m["kind"] == kind]


def said(p):
    return [m for m in sent(p) if m["kind"] not in ("hello", "docs_load", "doc_file")]


def card(p, name):
    return p.locator(f"section.card[aria-label='{name}']")


# ---- résumé

def test_resume_ready_compare_and_revert(panel_page):
    p = panel_page("linked_manual")
    show(p, resume={"state": "ready", "changes": 2, "attached": "Sam Rivera - Resume.pdf"})
    r = card(p, "Résumé")
    assert "2 changes" in r.inner_text() and "Attached Sam Rivera - Resume.pdf" in r.inner_text()
    r.get_by_role("button", name="Compare").click()
    assert said(p) == [{"kind": "resume_compare", "tabId": 7}]
    assert "Loading the changes…" in r.inner_text()
    edits = [EDITS[0] | {"new": "<b>Backend</b> developer, Python."}, EDITS[1] | {"reverted": True}]
    show(p, resume={"state": "ready", "changes": 1, "edits": edits,
                    "revertError": {"block_id": "p2.r0-0", "message": "Undoing this change would change the page count"}})
    text = r.inner_text()
    assert "<b>Backend</b> developer, Python." in text and r.locator("b").count() == 0
    assert "the posting asks for Python" in text and "Undoing this change would change the page count" in text
    assert r.locator("li.reverted").count() == 1 and "(reverted)" in r.locator("li.reverted").inner_text()
    r.get_by_role("button", name="Revert").click()                       # one: none for a reverted edit
    assert said(p)[-1] == {"kind": "resume_revert", "tabId": 7, "block_id": "p2.r0-0"}
    show(p, resume={"state": "ready", "changes": 2, "edits": EDITS, "reverting": "p2.r0-0"})
    assert all(b.is_disabled() for b in r.get_by_role("button", name="Revert").all())
    assert r.get_by_role("button", name="Reverting…").count() == 1
    r.get_by_role("button", name="Hide").click()
    assert r.locator("li").count() == 0


@pytest.mark.parametrize("res, shows, buttons", [
    ({"state": "none", "changes": 0}, "Not tailored yet", [("Tailor now", "resume_retry")]),
    ({"state": "running", "changes": 0}, "Tailored résumé in progress…", [("Use original résumé", "resume_original")]),
    ({"state": "running", "changes": 0, "autofillStep": True}, "Wait for the tailored résumé before continuing", []),
    ({"state": "failed", "changes": 0, "code": "claude_error", "error": "tailor: bad reply"}, "tailor: bad reply",
     [("Retry", "resume_retry"), ("Use original résumé", "resume_original")]),
    ({"state": "failed", "changes": 0, "code": "usage_limit", "error": "Claude usage limit reached",
      "reset_at": "2026-12-02T15:00:00+00:00"}, "resets 2026-12-02T15:00:00+00:00", [("Retry", "resume_retry")]),
    ({"state": "failed", "changes": 0, "code": "stale_map"}, "run jf resume-map", [("Retry", "resume_retry")]),
    ({"state": "interrupted", "changes": 0}, "Tailoring stopped before it finished", [("Retry", "resume_retry")]),
    ({"state": "ready", "changes": 0, "attachError": "not found"}, "Couldn't attach it: not found", []),
    ({"state": "ready", "changes": 1, "attached": "x.pdf", "original": True}, "Attached your original résumé", []),
    ({"state": "ready", "changes": 1, "removed": True}, "This site removed the file; attach it yourself", []),
    ({"state": "running", "changes": 0, "otherJob": True}, "The résumé field holds the résumé tailored for another job", []),
])
def test_resume_states(panel_page, res, shows, buttons):
    p = panel_page("linked_manual")
    show(p, resume=res)
    r = card(p, "Résumé")
    assert shows in r.inner_text()
    failed = res["state"] in ("failed", "interrupted")
    assert r.get_by_role("button", name="Retry").count() == (1 if failed else 0)
    assert r.get_by_role("button", name="Use original résumé").count() == (0 if res["state"] == "none" else 1)
    for name, kind in buttons:
        r.get_by_role("button", name=name).click()
    assert said(p) == [{"kind": kind, "tabId": 7} for _, kind in buttons]


# ---- cover letter

LETTER = "Dear Acme,\n\nI build payment systems in Python and PostgreSQL, and I would like to build yours.\n\nSam"


def cover(**kw):
    return {"state": "none", "mode": "text", "field": False, **kw}


def test_cover_write_and_the_letter(panel_page):
    p = panel_page("linked_manual")
    show(p, cover=cover())
    c = card(p, "Cover letter")
    c.get_by_role("button", name="Write cover letter").click()
    assert said(p) == [{"kind": "cover_write", "tabId": 7}]
    show(p, cover=cover(state="ready", text="Hi <b>there</b>,\n\nSecond paragraph.", words=4, delivered="Filled into the form", field=True))
    text = c.inner_text()
    assert "Hi <b>there</b>," in text and "4 words" in text and "Filled into the form" in text and c.locator("b").count() == 0
    c.get_by_role("button", name="Regenerate").click()
    c.get_by_role("button", name="Put in the form").click()            # a text field: the letter goes in again
    assert said(p)[1:] == [{"kind": "cover_regenerate", "tabId": 7}, {"kind": "cover_write", "tabId": 7}]
    show(p, cover=cover(state="ready", text="L.", words=1, field=True, mode="file"))
    assert c.get_by_role("button", name="Put in the form").count() == 0   # a file field: the dock's Attach does it
    show(p, cover=cover(state="ready", text="L.", words=1))
    assert c.get_by_role("button", name="Put in the form").count() == 0   # no field at all


@pytest.mark.parametrize("cv, shows", [
    (cover(state="writing"), "Writing the cover letter…"),
    (cover(state="failed", code="cover_unsupported", error="couldn't write a cover letter without unsupported claims"),
     "couldn't write a cover letter without unsupported claims"),
    (cover(state="failed", code="usage_limit", error="Claude usage limit reached", reset_at="2026-12-02T15:00:00+00:00"),
     "resets 2026-12-02T15:00:00+00:00"),
    (cover(state="ready", text="Letter.", words=1, deliverError="You've already changed that field, so it was left alone"),
     "You've already changed that field, so it was left alone"),
])
def test_cover_states(panel_page, cv, shows):
    p = panel_page("linked_manual")
    show(p, cover=cv)
    c = card(p, "Cover letter")
    assert shows in c.inner_text()
    busy = cv["state"] == "writing"
    for name in ("Write cover letter", "Edit", "Regenerate"):
        for b in c.get_by_role("button", name=name).all():
            assert b.is_disabled() == busy


def test_cover_edit_and_save(panel_page):
    p = panel_page("linked_manual")
    show(p, cover=cover(state="ready", text=LETTER, words=15))
    c = card(p, "Cover letter")
    c.get_by_role("button", name="Edit").click()
    area = c.get_by_role("textbox", name="Your cover letter")
    assert area.input_value() == LETTER
    area.fill("My own letter.\n\nSecond.  ")
    show(p, cover=cover(state="ready", text=LETTER, words=15))
    assert area.input_value() == "My own letter.\n\nSecond.  "         # the draft survives a push
    c.get_by_role("button", name="Save").click()
    assert said(p) == [{"kind": "cover_save", "tabId": 7, "text": "My own letter.\n\nSecond.  "}]
    show(p, cover=cover(state="ready", text=LETTER, words=15))
    assert "Saving your letter…" in c.inner_text() and c.get_by_role("button", name="Edit").count() == 0
    show(p, cover=cover(state="writing", busy=True, text=LETTER, words=15))
    assert "Saving your letter…" in c.inner_text()
    show(p, cover=cover(state="ready", busy=True, text="My own letter.\n\nSecond.", words=4))   # saved
    assert "Saving" not in c.inner_text() and "4 words" in c.inner_text()
    c.get_by_role("button", name="Edit").click()
    assert area.input_value() == "My own letter.\n\nSecond."
    area.fill("   ")
    assert c.get_by_role("button", name="Save").is_disabled()
    c.get_by_role("button", name="Cancel").click()
    assert area.count() == 0 and len(said(p)) == 1


def test_cover_a_save_that_fails_gives_the_draft_back(panel_page):
    p = panel_page("linked_manual")
    show(p, cover=cover(state="ready", text=LETTER, words=15))
    c = card(p, "Cover letter")
    c.get_by_role("button", name="Edit").click()
    c.get_by_role("textbox").fill("Mine, unsaved.")
    c.get_by_role("button", name="Save").click()
    show(p, cover=cover(state="failed", text=LETTER, words=15, error="the helper stopped"))
    assert c.get_by_role("textbox").count() == 0                         # a push from before the request began
    show(p, cover=cover(state="writing", busy=True, text=LETTER))
    show(p, cover=cover(state="failed", text=LETTER, words=15, error="the helper stopped"))
    assert c.get_by_role("textbox").input_value() == "Mine, unsaved."
    assert c.get_by_role("button", name="Save").is_enabled()


def test_cover_regenerate_waits_while_a_request_is_in_flight(panel_page):
    p = panel_page("linked_manual")
    show(p, cover=cover(state="ready", text=LETTER, words=15, busy=True))
    c = card(p, "Cover letter")
    assert c.get_by_role("button", name="Regenerate").is_disabled() and c.get_by_role("button", name="Edit").is_enabled()
    show(p, cover=cover(state="none", busy=True))
    assert c.get_by_role("button", name="Write cover letter").is_disabled()


# ---- application

@pytest.mark.parametrize("status, rec, shows, button", [
    ("saved", None, "", True), ("applying", None, "", True), ("closed", None, "This job is closed.", False),
    ("applied", None, "Applied ✓", False), ("interview", None, "Applied ✓", False),
    ("applying", {"applied": True}, "Applied ✓", False),
    ("applying", {"applied": False, "checking": True}, "Checking whether the application went through…", True),
    ("applying", {"applied": False, "error": "the helper stopped"}, "Couldn't record the application: the helper stopped", True),
    ("applying", {"applied": False, "marking": True}, "Marking…", False),
])
def test_application_states(panel_page, status, rec, shows, button):
    p = panel_page("linked_manual")
    job = {"job_id": 3, "key": "k3", "title": "Backend Engineer", "company": "Acme", "status": status}
    show(p, job=job, **({"record": rec} if rec else {}))
    a = card(p, "Application")
    assert shows in a.inner_text()
    assert a.get_by_role("button", name="Mark applied").count() == (1 if button else 0)
    if button:
        a.get_by_role("button", name="Mark applied").click()
        assert said(p) == [{"kind": "mark_applied", "tabId": 7, "job_id": 3}]


# ---- activity

def test_activity_newest_first_with_why(panel_page):
    p = panel_page("linked_manual")
    show(p, activity=[{"text": 'Filled "Email"', "why": "you clicked Fill all", "at": 1_765_000_120_000},
                      {"text": "Scanned 14 fields", "why": "you clicked Scan", "at": 1_765_000_060_000}])
    a = card(p, "Activity")
    a.get_by_role("button", name="Activity").click()                     # collapsed at first
    lines = a.locator("li").all_inner_texts()
    assert len(lines) == 2 and 'Filled "Email"' in lines[0] and "— you clicked Fill all" in lines[0]
    assert "Scanned 14 fields" in lines[1] and "— you clicked Scan" in lines[1]
    assert a.locator("time").count() == 2


def test_resume_parser_banner_sends_restore_or_keep(panel_page):
    p = panel_page("linked_manual")
    show(p, resume={"state": "ready", "changes": 1, "attached": "Sam Rivera - Resume.pdf",
                    "parserChanged": [{"id": "0:1", "label": "First name"}, {"id": "0:2", "label": "Email"}]})
    c = card(p, "Résumé")
    assert "The site changed 2 fields after reading your résumé" in c.inner_text()
    c.get_by_role("button", name="Restore mine").click()
    c.get_by_role("button", name="Keep the site's").click()
    assert said(p)[-2:] == [{"kind": "restore_mine", "tabId": 7}, {"kind": "keep_sites", "tabId": 7}]
    show(p, resume={"state": "ready", "changes": 1, "attached": "Sam Rivera - Resume.pdf",
                    "parserChanged": [{"id": "0:1", "label": "First name"}]})
    assert "The site changed 1 field after reading your résumé" in c.inner_text()
    show(p, resume={"state": "ready", "changes": 1, "attached": "Sam Rivera - Resume.pdf"})
    assert c.get_by_role("button", name="Restore mine").count() == 0
