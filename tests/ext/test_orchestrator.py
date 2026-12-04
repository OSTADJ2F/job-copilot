"""The orchestrator: page signals and the user's commands become scan, suggest and fill (fake helper and frames)."""

import pytest

from tests.ext.orch_harness import STARTED, asks, cmd, entries, filled_ids, fld, form, harness, kinds, sent, show

THREE = [fld("0:1", "First Name"), fld("0:2", "Last Name"), fld("0:3", "Email")]


def test_manual_signal_does_nothing_but_notify(page_for):
    p = harness(page_for, "manual", own=None)
    show(p, 0, form(THREE))
    assert kinds(p) == ["describe"]
    assert [t for t, _ in asks(p)] == ["link"]
    assert entries(p) == {}
    v = p.evaluate("__orch.form(7)")
    assert (v["found"], v["fields"], v["fresh"], v["scanned"]) == (True, 3, 3, False)
    assert p.evaluate("__log.logs")[-1] == ["A form with 3 fields", "a form appeared"]


def test_assist_scans_passively_and_suggests_without_fill(page_for):
    p = harness(page_for, "assist")
    show(p, 0, form(THREE))
    assert [c for _, c in sent(p, "scan")] == [{"kind": "scan", "scope": "all", "probe": False}]
    assert len(asks(p, "fill_plan")) == 1
    assert sent(p, "fill") == []
    assert {e["status"] for e in entries(p).values()} == {"suggested"}
    assert p.evaluate("__orch.app(7).status") == "ready"


@pytest.mark.parametrize("page_changes, refilled", [("suggest", []), ("fill", [["0:5", "0:6"]])])
def test_auto_fills_then_added_fields_touch_only_new(page_for, page_changes, refilled):
    p = harness(page_for, "auto", behaviour={"pageChanges": page_changes})
    five = [fld(f"0:{i}", f"Q{i}") for i in range(5)]
    show(p, 0, form(five))
    assert filled_ids(p) == [[f"0:{i}" for i in range(5)]]
    show(p, 0, form(five + [fld("0:5", "Q5"), fld("0:6", "Q6")]))   # fresh=2, kept=5
    assert [c for _, c in sent(p, "scan")][1] == {"kind": "scan", "scope": "fresh", "probe": False}
    assert [a["targets"] for a in asks(p, "fill_plan")] == [[f"0:{i}" for i in range(5)], ["0:5", "0:6"]]
    assert [f["id"] for f in asks(p, "fill_plan")[1]["fields"]] == [f"0:{i}" for i in range(7)]   # the rest as context
    assert filled_ids(p)[1:] == refilled                     # never an earlier field again
    assert {e["status"] for e in entries(p).values()} == ({"filled"} if refilled else {"filled", "suggested"})


def test_added_fields_with_ids_seen_before_are_suggested_once(page_for):
    p = harness(page_for, "auto", behaviour={"pageChanges": "fill"})
    show(p, 0, form(THREE))
    show(p, 0, form(THREE + [fld("0:4", "Phone"), fld("0:5", "City")]))
    plans = asks(p, "fill_plan")
    assert [pl["targets"] for pl in plans] == [["0:1", "0:2", "0:3"], ["0:4", "0:5"]]
    assert filled_ids(p) == [["0:1", "0:2", "0:3"], ["0:4", "0:5"]]


def test_next_step_is_a_new_form(page_for):
    p = harness(page_for, "auto")
    show(p, 0, form(THREE))
    step2 = [fld("0:7", "Years of experience"), fld("0:8", "Salary expectations")]
    show(p, 0, form(step2))                                  # same document, none of the scanned fields left
    assert filled_ids(p) == [["0:1", "0:2", "0:3"], ["0:7", "0:8"]]
    assert sorted(entries(p)) == ["0:7", "0:8"]
    show(p, 0, form([fld("0:1", "Cover note"), fld("0:2", "Start date")], doc="d1"))   # a new document: IDs restart
    assert filled_ids(p)[-1] == ["0:1", "0:2"]
    assert {e["doc"] for e in entries(p).values()} == {"d1"}
    show(p, 0, form(THREE, doc="d2"))                        # the first step again (a reload): suggested, never
    assert len(filled_ids(p)) == 3                           # filled by itself a second time
    assert {e["status"] for e in entries(p).values()} == {"suggested"}


def test_user_fill_one_without_suggestion_chains(page_for):
    p = harness(page_for, "manual", behaviour={"suggest": "manual"})
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    assert [c for _, c in sent(p, "scan")] == [{"kind": "scan", "scope": "all", "probe": True}]
    assert asks(p, "fill_plan") == []
    cmd(p, {"action": "fill", "ids": ["0:2"]})
    assert [a["targets"] for a in asks(p, "fill_plan")] == [["0:2"]]
    assert [f["id"] for f in asks(p, "fill_plan")[0]["fields"]] == ["0:1", "0:2", "0:3"]
    sigs = asks(p, "fill_plan")[0]["sigs"]                        # the plan cache's keys, one per field
    assert sorted(sigs) == ["0:1", "0:2", "0:3"] and sigs["0:2"] == entries(p)["0:2"]["sig"]
    (frame, fill), = sent(p, "fill")
    assert frame == 0 and fill["explicit"] is True and [i["id"] for i in fill["items"]] == ["0:2"]
    assert entries(p)["0:2"]["status"] == "filled" and entries(p)["0:1"]["status"] == "scanned"


def test_fill_selected_only_ticked(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    assert {e["status"] for e in entries(p).values()} == {"suggested"}     # Manual: a click's scan is suggested
    cmd(p, {"action": "unselect", "ids": ["0:2"]})
    cmd(p, {"action": "fill_selected"})
    assert filled_ids(p) == [["0:1", "0:3"]]
    assert sent(p, "fill")[0][1]["explicit"] is False
    cmd(p, {"action": "skip", "ids": ["0:2"]})
    cmd(p, {"action": "fill_all"})
    assert len(filled_ids(p)) == 1                           # never a skipped field
    cmd(p, {"action": "include", "ids": ["0:2"]})
    cmd(p, {"action": "fill_all"})
    assert filled_ids(p)[1:] == [["0:2"]]


def test_stop_aborts_and_drops_late_suggest(page_for):
    p = harness(page_for, "assist")
    p.evaluate("() => { __cfg.gates = {fill_plan: new Promise((r) => { window.__open = r; })}; }")
    show(p, 0, form(THREE), wait=False)
    p.evaluate("__until(() => __log.asks.some(([t]) => t === 'fill_plan'))")
    run = p.evaluate("__orch.form(7).run")
    assert run["kind"] == "suggest"
    p.evaluate("__orch.stop(7)")
    assert [c for _, c in sent(p, "abort")] == [{"kind": "abort", "run": run["id"]}]
    p.evaluate("async () => { __open(); await __pending; }")
    assert {e["status"] for e in entries(p).values()} == {"scanned"}
    assert all("suggestion" not in e for e in entries(p).values())
    assert p.evaluate("__orch.form(7).run ?? null") is None


def test_settings_change_mid_run_stops_automatic_run(page_for):
    p = harness(page_for, "auto")
    p.evaluate("() => { window.__fillGate = new Promise((r) => { window.__openFill = r; }); }")
    show(p, 0, form(THREE), wait=False)
    p.evaluate("__until(() => __log.sent.some(([, , c]) => c.kind === 'fill'))")
    p.evaluate("() => { __orch.onSettings(7); }")
    assert sent(p, "abort") == []                            # still allowed
    p.evaluate("() => { __b.fill = 'manual'; __orch.onSettings(7); }")
    run = sent(p, "fill")[0][1]["run"]
    assert [c for _, c in sent(p, "abort")] == [{"kind": "abort", "run": run}]
    p.evaluate("async () => { __openFill(); await __pending; }")
    assert {e["status"] for e in entries(p).values()} == {"suggested"}


def test_activity_pauses_run_and_marks_field(page_for):
    p = harness(page_for, "auto")
    p.evaluate("() => { window.__fillGate = new Promise((r) => { window.__openFill = r; }); }")
    show(p, 0, form(THREE), wait=False)
    p.evaluate("__until(() => __log.sent.some(([, , c]) => c.kind === 'fill'))")
    p.evaluate("__orch.onActivity(7, 0, {kind: 'activity', doc: 'd0', id: '0:2'})")
    assert len(sent(p, "abort")) == 1
    p.evaluate("async () => { __openFill(); await __pending; }")
    assert p.evaluate("__orch.form(7).run.paused") is True
    assert entries(p)["0:2"]["owner"] == "user"
    p.evaluate("() => __orch.resume(7)")
    assert filled_ids(p)[-1] == ["0:1", "0:3"]               # never the field the user took
    assert p.evaluate("__orch.form(7).run ?? null") is None


def test_activity_without_pause_when_typing_only_marks_the_field(page_for):
    p = harness(page_for, "auto", behaviour={"pauseWhenTyping": False})
    p.evaluate("() => { window.__fillGate = new Promise((r) => { window.__openFill = r; }); }")
    show(p, 0, form(THREE), wait=False)
    p.evaluate("__until(() => __log.sent.some(([, , c]) => c.kind === 'fill'))")
    p.evaluate("__orch.onActivity(7, 0, {kind: 'activity', doc: 'd0', id: '0:2'})")
    assert sent(p, "abort") == []
    assert entries(p)["0:2"]["owner"] == "user"
    p.evaluate("async () => { __openFill(); await __pending; }")


def test_commands_route_to_owning_frame(page_for):
    p = harness(page_for, "auto")
    show(p, 0, form([fld("0:1", "First Name")]))
    show(p, 4, form([fld("4:1", "Portfolio URL")], doc="f4"))
    fills = [(f, c["doc"], [i["id"] for i in c["items"]]) for f, c in sent(p, "fill")]
    assert fills == [(0, "d0", ["0:1"]), (4, "f4", ["4:1"])]
    assert [f for f, _ in sent(p, "scan")] == [0, 4]         # each signal scans only its own frame
    p.evaluate("() => __ledger.undone(7, ['0:1', '4:1'])")
    cmd(p, {"action": "fill_all"})
    assert sorted((f, c["doc"], [i["id"] for i in c["items"]]) for f, c in sent(p, "fill")[2:]) == \
        [(0, "d0", ["0:1"]), (4, "f4", ["4:1"])]


def test_fill_after_rerender_targets_same_sig(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    again = [fld("0:7", "First Name"), fld("0:8", "Last Name"), fld("0:9", "Email")]
    show(p, 0, form(again))                                  # the page rendered the same fields again
    cmd(p, {"action": "scan"})
    assert len(asks(p, "fill_plan")) == 1                    # what they were known for, by signature
    cmd(p, {"action": "fill_all"})
    (_, fill), = sent(p, "fill")
    assert [(i["id"], i["value"]) for i in fill["items"]] == [("0:7", "v:First Name"), ("0:8", "v:Last Name"), ("0:9", "v:Email")]


def test_rerender_in_auto_is_not_planned_or_filled_again(page_for):
    p = harness(page_for, "auto")
    show(p, 0, form(THREE))
    show(p, 0, form([fld("0:7", "First Name"), fld("0:8", "Last Name"), fld("0:9", "Email")]))
    assert len(asks(p, "fill_plan")) == 1
    assert len(sent(p, "fill")) == 1
    assert {e["status"] for e in entries(p).values()} == {"filled"}


@pytest.mark.parametrize("code", ["helper_disconnected", "usage_limit"])
def test_suggest_failure_leaves_entries_scanned(page_for, code):
    p = harness(page_for, "assist", replies={"fill_plan": {"error": "nope", "code": code}})
    show(p, 0, form(THREE))
    assert {e["status"] for e in entries(p).values()} == {"scanned"}
    app = p.evaluate("__orch.app(7)")
    assert app["status"] == "error" and app["error"]["code"] == code
    assert p.evaluate("__orch.form(7).run ?? null") is None


def test_restart_reports_run_stopped(page_for):
    p = harness(page_for, "auto")
    p.evaluate("() => { window.__fillGate = new Promise((r) => { window.__openFill = r; }); }")
    show(p, 0, form(THREE), wait=False)
    p.evaluate("__until(() => __log.sent.some(([, , c]) => c.kind === 'fill'))")
    before = len(p.evaluate("__log.sent"))
    p.evaluate("() => { window.__orch = new __jc.orch.Orchestrator(__deps); }")   # a restarted worker, same ledger
    assert p.evaluate("__orch.form(7)?.run ?? null") is None
    assert len(p.evaluate("__log.sent")) == before
    p.evaluate("() => window.__openFill()")


def test_run_ids_grow_across_restarts(page_for):
    p = harness(page_for, "auto")
    show(p, 0, form(THREE))
    first = sent(p, "fill")[0][1]["run"]
    p.wait_for_timeout(5)
    p.evaluate("() => { window.__orch = new __jc.orch.Orchestrator(__deps); }")
    show(p, 0, form([fld("0:1", "Start date")], doc="d1"))
    assert len(sent(p, "fill")) == 2 and sent(p, "fill")[-1][1]["run"] > first


def test_password_page_is_not_a_form(page_for):
    p = harness(page_for, "assist", replies={"fill_plan": [{"error": "a sign-in page", "code": "not_application_form"},
                                                           "computed"]})
    show(p, 0, form(THREE, pw=True))
    app = p.evaluate("__orch.app(7)")
    assert "error" not in app and "counts" not in app
    show(p, 0, form(THREE + [fld("0:4", "Phone")], pw=True))   # more fields: still a sign-in page
    assert len(asks(p, "fill_plan")) == 1
    show(p, 0, form(THREE, doc="d1"))                        # a page without a password is planned again
    assert len(asks(p, "fill_plan")) == 2


# ---- linking and the panel (ported from the old session)

def test_linking_starts_only_at_suggest_and_digests_only_when_allowed(page_for):
    p = harness(page_for, "manual", own=None, replies={"digest": {"key": "url:d", "found": True, "cached": False,
                                                                  "digest": {"title": "T", "company": "C"}}})
    show(p, 0, form(THREE, text="We are hiring a backend developer."))
    assert [t for t, _ in asks(p)] == ["link"]
    cmd(p, {"action": "scan"})                               # a click's suggest may digest the page
    assert [t for t, _ in asks(p)] == ["link", "digest", "start_application", "quick_values", "fill_plan"]
    assert asks(p, "start_application") == [{"key": "url:d", "prepare": True}]


def test_unlinked_form_is_not_suggested(page_for):
    p = harness(page_for, "assist", own=None)
    show(p, 0, form(THREE))                                  # no posting, nothing found, no page text to digest
    assert asks(p, "fill_plan") == []
    assert p.evaluate("__orch.app(7).status") == "unlinked"
    assert {e["status"] for e in entries(p).values()} == {"scanned"}


def test_a_job_already_applied_is_not_planned(page_for):
    p = harness(page_for, "auto", replies={"start_application": {**STARTED, "status": "applied"}})
    show(p, 0, form(THREE))
    assert asks(p, "fill_plan") == [] and sent(p, "fill") == []
    app = p.evaluate("__orch.app(7)")
    assert app["job"]["status"] == "applied" and "counts" not in app


def test_change_suggests_again_for_the_new_job(page_for):
    p = harness(page_for, "manual", replies={"start_application": [STARTED, {"job_id": 43, "title": "Other"}]})
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    assert p.evaluate("() => __orch.change(7, 'url:b')") == "linked"
    plans = asks(p, "fill_plan")
    assert [pl["job_id"] for pl in plans] == [42, 43]
    assert p.evaluate("__orch.app(7).job.job_id") == 43


def test_relink_drops_a_suggest_in_flight_and_suggests_for_the_new_posting(page_for):
    p = harness(page_for, "assist", replies={"start_application": [STARTED, {"job_id": 43}]})
    p.evaluate("() => { __cfg.gates = {fill_plan: new Promise((r) => { window.__open = r; })}; }")
    show(p, 0, form(THREE), wait=False)
    p.evaluate("__until(() => __log.asks.some(([t]) => t === 'fill_plan'))")
    p.evaluate("() => { __cfg.own = {key: 'url:b'}; window.__relinked = __orch.relink(7); __open(); }")
    p.evaluate("async () => { await __pending; await __relinked; }")
    assert [pl["job_id"] for pl in asks(p, "fill_plan")] == [42, 43]
    assert {e["status"] for e in entries(p).values()} == {"suggested"}
    assert p.evaluate("__orch.app(7).job.job_id") == 43


def test_relink_before_the_application_started_only_matches_again(page_for):
    # Manual: a posting read on the form's tab (a digest) relinks it; nothing started, so nothing starts now either
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    p.evaluate("() => { __cfg.own = {key: 'url:b'}; return __orch.relink(7); }")
    assert asks(p, "start_application") == [] and asks(p, "fill_plan") == []
    assert p.evaluate("__linking.matched(7).key") == "url:b"
    cmd(p, {"action": "scan"})                                    # the user's first action starts it, for that posting
    assert [a["key"] for a in asks(p, "start_application")] == ["url:b"]


def test_a_suggest_in_flight_never_reaches_the_next_document(page_for):
    p = harness(page_for, "auto")
    p.evaluate("() => { __cfg.gates = {fill_plan: new Promise((r) => { window.__open = r; })}; }")
    show(p, 0, form(THREE), wait=False)
    p.evaluate("__until(() => __log.asks.some(([t]) => t === 'fill_plan'))")
    p.evaluate("() => { __orch.onNavigated(7, 0, 'https://acme.example.test/apply/2'); __open(); }")
    p.evaluate("async () => { await __pending; }")
    assert entries(p) == {} and sent(p, "fill") == []


def test_another_site_relinks_the_tab(page_for):
    p = harness(page_for, "auto", replies={"start_application": [STARTED, {"job_id": 43}]})
    show(p, 0, form(THREE))
    p.evaluate("() => { __cfg.own = {key: 'url:b'}; __orch.onNavigated(7, 0, 'https://jobs.other.test/apply'); }")
    assert p.evaluate("__linking.job(7) ?? null") is None
    show(p, 0, form(THREE, url="https://jobs.other.test/apply"))
    assert p.evaluate("__orch.app(7).job.job_id") == 43


def test_a_linked_tab_keeps_its_job_while_its_page_has_no_form(page_for):
    p = harness(page_for, "auto")
    show(p, 0, form(THREE))
    p.evaluate("__orch.onNavigated(7, 0, 'https://acme.example.test/review')")
    app = p.evaluate("__orch.app(7)")
    assert app["formless"] is True and app["job"]["job_id"] == 42
    p.evaluate("__orch.remove(7)")
    assert p.evaluate("__orch.app(7)") is None


def test_view_counts_lists_and_questions(page_for):
    p = harness(page_for, "auto", questions=["Authorized?"], states={"0:3": "failed"})
    show(p, 0, form([fld("0:1", "First Name"), fld("0:2", "Authorized?", "radio", ["Yes", "No"]), fld("0:3", "Email")]))
    app = p.evaluate("__orch.app(7)")
    assert app["status"] == "done"
    assert app["counts"] == {"filled": 1, "amber": 0, "red": 2}
    assert app["questions"] == [{"id": "0:2", "frame": 0, "kind": "radio", "question": "Authorized?", "options": ["Yes", "No"]}]
    assert app["red"] == [{"id": "0:3", "frame": 0, "label": "Email", "why": "didn't stick"}]


ANSWER = {"field_id": "0:2", "field_kind": "radio", "question": "Authorized?", "answer": "Yes", "options": ["Yes", "No"]}


def answering(page_for, **cfg):
    p = harness(page_for, "auto", questions=["Authorized?"], **cfg)
    show(p, 0, form([fld("0:1", "First Name"), fld("0:2", "Authorized?", "radio", ["Yes", "No"])]))
    return p


def test_answer_saves_then_fills_the_field_in_its_frame(page_for):
    p = answering(page_for, replies={"answer": {"ok": True}})
    got = p.evaluate("(a) => __orch.answer(7, a)", ANSWER)
    assert got == {"saved": True, "filled": True}
    assert asks(p, "answer") == [{"job_id": 42, **ANSWER}]
    last = sent(p, "fill")[-1][1]
    assert last["explicit"] is True and last["doc"] == "d0" and last["items"] == [
        {"id": "0:2", "action": "fill", "value": "Yes", "source": "answers"}]
    app = p.evaluate("__orch.app(7)")
    assert app["questions"] == [] and app["counts"] == {"filled": 2, "amber": 0, "red": 0}


def test_answering_twice_at_once_answers_once(page_for):
    p = answering(page_for, replies={"answer": {"ok": True}})
    got = p.evaluate("(a) => Promise.all([__orch.answer(7, a), __orch.answer(7, a)])", ANSWER)
    assert got[1] == {"saved": False, "filled": False, "error": "already answering"}
    assert len(asks(p, "answer")) == 1


def test_answer_for_a_frame_that_changed_is_saved_but_not_filled(page_for):
    p = answering(page_for, replies={"answer": {"ok": True}})
    p.evaluate("__orch.onNavigated(7, 0, 'https://acme.example.test/apply')")
    got = p.evaluate("(a) => __orch.answer(7, a)", ANSWER)
    assert got == {"saved": True, "filled": False}
    assert len(sent(p, "fill")) == 1
    assert p.evaluate("__orch.app(7).notice") == "Saved — the form changed, so it wasn't filled"


def test_a_secret_question_is_refused_plainly_and_left_for_the_user(page_for):
    refusal = "this question asks for a password; it is never saved"
    p = answering(page_for, replies={"answer": {"error": refusal, "code": "bad_request"}})
    got = p.evaluate("(a) => __orch.answer(7, a)", ANSWER)
    assert got == {"saved": False, "filled": False, "error": refusal}
    app = p.evaluate("__orch.app(7)")
    assert app["notice"] == refusal[0].upper() + refusal[1:]
    assert app["questions"] == [] and app["red"][0]["why"] == "fill it in yourself; it is never saved"


def test_field_fix_goes_to_the_helper_with_the_tabs_job(page_for):
    p = harness(page_for, "auto", replies={"field_fix": {"actions": [{"do": "click", "selector": "#x"}]}})
    show(p, 0, form(THREE))
    req = {"field": THREE[0], "html": "<input>", "target": "Ann", "attempts": []}
    assert p.evaluate("(r) => __orch.fieldFix(7, r)", req) == [{"do": "click", "selector": "#x"}]
    assert asks(p, "field_fix")[0]["job_id"] == 42


# ---- choosing, skipping and editing before a fill

def test_skip_and_include(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "skip", "ids": ["0:1"]})
    assert entries(p)["0:1"]["skipped"] is True
    cmd(p, {"action": "fill_all"})
    assert filled_ids(p) == [["0:2", "0:3"]]
    cmd(p, {"action": "include", "ids": ["0:1"]})
    assert entries(p)["0:1"]["skipped"] is False
    cmd(p, {"action": "fill_all"})
    assert filled_ids(p)[1:] == [["0:1"]]


def test_select_all_by_ids(page_for):
    six = [fld(f"0:{i}", f"Q{i}") for i in range(6)]
    p = harness(page_for, "manual")
    show(p, 0, form(six))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "unselect", "ids": ["0:1", "0:3", "0:5"]})
    assert [e["selected"] for e in entries(p).values()] == [True, False, True, False, True, False]
    cmd(p, {"action": "fill_selected"})
    assert filled_ids(p) == [["0:0", "0:2", "0:4"]]
    cmd(p, {"action": "select", "ids": ["0:1", "0:3", "0:5"]})
    cmd(p, {"action": "fill_selected"})
    assert filled_ids(p)[1:] == [["0:1", "0:3", "0:5"]]


def test_edit_changes_what_fill_writes(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    source = entries(p)["0:2"]["suggestion"]["source"]
    cmd(p, {"action": "edit", "ids": ["0:2"], "value": "Edited"})
    e = entries(p)["0:2"]
    assert e["suggestion"]["value"] == "Edited" and e["suggestion"]["edited"] is True and e["suggestion"]["source"] == source
    cmd(p, {"action": "fill", "ids": ["0:2"]})
    (_, fill), = sent(p, "fill")
    assert fill["items"] == [{"id": "0:2", "action": "fill", "value": "Edited", "source": source, "edited": True}]
    assert asks(p, "fill_plan")[-1]["targets"] == ["0:1", "0:2", "0:3"]     # the edit asked nothing again


def test_form_view_shape(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE + [fld("0:4", "Gender", "select", ["Woman", "Man"])]))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "skip", "ids": ["0:3"]})
    v = p.evaluate("__orch.form(7)")
    assert set(v) >= {"found", "fields", "fresh", "scanned", "entries", "match"} and "run" not in v
    assert (v["found"], v["fields"], v["scanned"]) == (True, 4, True)
    assert v["match"]["key"] == "url:a"
    first = v["entries"][0]
    assert {k: first[k] for k in ("id", "label", "kind", "category", "status", "selected", "skipped", "owner", "value",
                                  "source")} == {"id": "0:1", "label": "First Name", "kind": "text", "category": "contact",
                                                 "status": "suggested", "selected": True, "skipped": False, "owner": "none",
                                                 "value": "v:First Name", "source": "profile"}
    assert [e["skipped"] for e in v["entries"]] == [False, False, True, False]
    assert v["entries"][3]["category"] == "eeo" and v["entries"][3]["options"] == ["Woman", "Man"]
    p.evaluate("() => { window.__fillGate = new Promise((r) => { window.__openFill = r; }); }")
    p.evaluate("() => { window.__filling = __orch.command(7, {action: 'fill_all'}); }")
    p.evaluate("__until(() => __orch.form(7).run)")
    assert p.evaluate("__orch.form(7).run") == {"id": p.evaluate("__orch.form(7).run.id"), "kind": "fill", "done": 0,
                                                "total": 3}
    p.evaluate("async () => { __openFill(); await __filling; }")
    assert "run" not in p.evaluate("__orch.form(7)") and p.evaluate("__orch.form(7).lastRun")


# ---- the activity log

def test_log_caps_at_100_newest_first(page_for):
    p = harness(page_for)
    r = p.evaluate("""() => { const a = new __jc.activity.Activity();
      for (let i = 0; i < 130; i++) a.add(7, 'line ' + i, 'why ' + i, 1000 + i);
      a.add(8, 'other tab', 'x', 5);
      const seven = a.list(7); a.remove(8);
      return [seven.length, seven[0], seven.at(-1), a.list(8)] }""")
    assert r == [100, {"text": "line 129", "why": "why 129", "at": 1129}, {"text": "line 30", "why": "why 30", "at": 1030}, []]


def test_every_write_is_attributed(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "fill_all"})
    logs = p.evaluate("__log.logs")
    for label in ("First Name", "Last Name", "Email"):
        assert [f'Filled "{label}"', "you clicked Fill all"] in logs
    q = harness(page_for, "auto")
    show(q, 0, form(THREE))
    logs = q.evaluate("__log.logs")
    for label in ("First Name", "Last Name", "Email"):
        assert [f'Filled "{label}"', "Auto mode"] in logs
    assert ["Filling 3 fields", "Auto mode"] in logs


# ---- rules: never fill, always ask, whole categories

def sig_of(p, f):
    return p.evaluate("(f) => __jc.sig.withSigs([f])[0].sig", f)


def rules(p, *rs, categories=None):
    p.evaluate("(s) => { window.__settings = __jc.settings.clean(s); }", {"rules": list(rs), "categories": categories or {}})


def test_never_rule_excludes_from_bulk_and_auto_but_not_explicit(page_for):
    p = harness(page_for, "auto")
    rules(p, {"sig": sig_of(p, THREE[1]), "label": "Last Name", "action": "never"})
    show(p, 0, form(THREE))
    p.evaluate("__until(() => __log.sent.some((s) => s[2].kind === 'fill'))")
    assert filled_ids(p) == [["0:1", "0:3"]]                       # Auto never writes it
    assert entries(p)["0:2"]["selected"] is False                  # and it starts unticked
    cmd(p, {"action": "select", "ids": ["0:2"]})
    cmd(p, {"action": "fill_selected"})
    cmd(p, {"action": "fill_all"})
    assert all("0:2" not in ids for ids in filled_ids(p))           # nor does a bulk fill, even ticked
    cmd(p, {"action": "fill", "ids": ["0:2"]})
    assert filled_ids(p)[-1] == ["0:2"]                            # the user's own fill of it does


def test_category_skip_starts_unticked(page_for):
    p = harness(page_for, "auto")
    gender = fld("0:4", "Gender", kind="select", options=["Woman", "Man", "Decline"])
    cat = p.evaluate("(f) => __jc.sig.categoryOf(f)", gender)
    rules(p, categories={cat: "skip"})
    show(p, 0, form(THREE + [gender]))
    p.evaluate("__until(() => __log.sent.some((s) => s[2].kind === 'fill'))")
    assert filled_ids(p) == [["0:1", "0:2", "0:3"]]
    e = entries(p)
    assert e["0:4"]["selected"] is False and all(e[i]["selected"] for i in ("0:1", "0:2", "0:3"))


def test_ask_rule_makes_a_question(page_for):
    p = harness(page_for, "manual")
    rules(p, {"sig": sig_of(p, THREE[2]), "label": "Email", "action": "ask"})
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    e = entries(p)
    assert e["0:3"]["status"] == "question" and e["0:3"]["suggestion"] == {"question": "Email"}
    assert e["0:1"]["status"] == "suggested"
    plan = asks(p, "fill_plan")[-1]
    assert "0:3" not in plan["targets"]                            # Claude is not asked for it
    cmd(p, {"action": "fill_all"})
    assert all("0:3" not in ids for ids in filled_ids(p))


def test_rule_survives_rerender_and_reload(page_for):
    p = harness(page_for, "manual")
    rules(p, {"sig": sig_of(p, THREE[1]), "label": "Last Name", "action": "never"})
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    rerendered = [fld("0:4", "First Name"), fld("0:5", "Last Name"), fld("0:6", "Email")]
    show(p, 0, form(rerendered))                                   # the same document draws its fields again
    cmd(p, {"action": "scan"})
    assert entries(p)["0:5"]["selected"] is False
    cmd(p, {"action": "fill_all"})
    assert filled_ids(p) == [["0:4", "0:6"]]
    again = [fld("0:7", "First Name"), fld("0:8", "Last Name"), fld("0:9", "Email")]
    show(p, 0, form(again, doc="d1"))                              # the next page load: new IDs, the same questions
    cmd(p, {"action": "scan"})
    assert entries(p)["0:8"]["selected"] is False
    cmd(p, {"action": "select", "ids": ["0:8"]})
    cmd(p, {"action": "fill_all"})
    assert filled_ids(p)[-1] == ["0:7", "0:9"]


# ---- instant values: quick_values before Claude

SAM = {"id": "0:1", "action": "fill", "value": "Sam", "source": "profile", "category": "contact"}


def test_quick_values_first_then_claude_for_the_rest(page_for):
    p = harness(page_for, "manual", replies={"quick_values": {"items": [SAM]}})
    show(p, 0, form(THREE))
    p.evaluate("() => { window.__cfg.gates = {fill_plan: new Promise((r) => { window.__open = r; })}; }")
    p.evaluate("() => { window.__pending = __orch.command(7, {action: 'scan'}); }")
    p.evaluate("__until(() => __log.asks.some(([t]) => t === 'fill_plan'))")
    (q,) = asks(p, "quick_values")
    assert q["job_id"] == 42 and [f["id"] for f in q["fields"]] == ["0:1", "0:2", "0:3"]
    e = entries(p)                                                   # suggested at once, while Claude is still at work
    assert e["0:1"]["status"] == "suggested" and e["0:1"]["suggestion"] == {"value": "Sam", "source": "profile"}
    assert e["0:2"]["status"] == "suggesting"
    assert asks(p, "fill_plan")[0]["targets"] == ["0:2", "0:3"]     # Claude is asked only for the rest
    p.evaluate("async () => { window.__open(); await window.__pending; }")
    assert {k: v["status"] for k, v in entries(p).items()} == {"0:1": "suggested", "0:2": "suggested", "0:3": "suggested"}
    assert entries(p)["0:1"]["suggestion"]["value"] == "Sam"


def test_single_field_click_is_instant_when_quick_answers(page_for):
    p = harness(page_for, "manual", behaviour={"suggest": "manual"}, replies={"quick_values": {"items": [SAM]}})
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "fill", "ids": ["0:1"]})
    assert [f["id"] for f in asks(p, "quick_values")[0]["fields"]] == ["0:1"]
    assert asks(p, "fill_plan") == []                                # no Claude call at all
    (_, fill), = sent(p, "fill")
    assert [(i["id"], i["value"]) for i in fill["items"]] == [("0:1", "Sam")]
    assert entries(p)["0:1"]["status"] == "filled"


def test_quick_values_failing_falls_back_to_claude(page_for):
    p = harness(page_for, "manual", replies={"quick_values": {"error": "unknown message type: quick_values", "code": "bad_request"}})
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    assert asks(p, "fill_plan")[0]["targets"] == ["0:1", "0:2", "0:3"]
    assert {e["status"] for e in entries(p).values()} == {"suggested"}


# ---- final review: what the ledger keeps belongs to one application

def test_the_next_application_in_the_tab_is_auto_filled_again(page_for):
    p = harness(page_for, "auto", replies={"start_application": [STARTED, {"job_id": 43, "title": "Data", "company": "Globex"}]})
    show(p, 0, form(THREE))
    assert filled_ids(p) == [["0:1", "0:2", "0:3"]]
    p.evaluate("() => { __cfg.own = {key: 'url:b'}; return __orch.relink(7); }")    # another posting in the same tab
    show(p, 0, form([fld("0:1", "First Name"), fld("0:2", "Last Name"), fld("0:3", "Email")], doc="d1"))
    p.evaluate("__until(() => __log.sent.filter((s) => s[2].kind === 'fill').length >= 2)")
    assert filled_ids(p)[1] == ["0:1", "0:2", "0:3"]
    assert p.evaluate("__orch.app(7).job.job_id") == 43


def test_a_field_taken_in_one_application_is_not_yours_in_the_next(page_for):
    p = harness(page_for, "manual", replies={"start_application": [STARTED, {"job_id": 43, "title": "Data", "company": "Globex"}]})
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    p.evaluate("__orch.onActivity(7, 0, {kind: 'activity', doc: 'd0', id: '0:3'})")
    cmd(p, {"action": "skip", "ids": ["0:2"]})
    assert entries(p)["0:3"]["owner"] == "user"
    p.evaluate("() => { __cfg.own = {key: 'url:b'}; return __orch.relink(7); }")
    show(p, 0, form(THREE, doc="d1"))
    cmd(p, {"action": "scan"})
    e = entries(p)
    assert (e["0:3"]["owner"], e["0:2"]["skipped"], e["0:2"]["selected"]) == ("none", False, True)
    cmd(p, {"action": "fill_all"})
    assert filled_ids(p)[-1] == ["0:1", "0:2", "0:3"]


def test_a_reload_of_the_same_application_keeps_its_flags(page_for):
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "skip", "ids": ["0:2"]})
    show(p, 0, form(THREE, doc="d1"))                               # the same job's form, reloaded
    cmd(p, {"action": "scan"})
    assert entries(p)["0:2"]["skipped"] is True


def test_a_click_into_a_field_pauses_but_does_not_take_it(page_for):
    p = harness(page_for, "auto")
    p.evaluate("() => { window.__fillGate = new Promise((r) => { window.__openFill = r; }); }")
    show(p, 0, form(THREE), wait=False)
    p.evaluate("__until(() => __log.sent.some(([, , c]) => c.kind === 'fill'))")
    p.evaluate("__orch.onActivity(7, 0, {kind: 'activity', doc: 'd0', id: '0:2', focus: true})")
    assert len(sent(p, "abort")) == 1
    p.evaluate("async () => { __openFill(); await __pending; }")
    assert entries(p)["0:2"]["owner"] != "user"


def test_a_next_step_in_manual_leaves_nothing_of_the_last_one(page_for):
    # Manual scans nothing by itself: the last step's fields must not stay in the list (and in Fill all's targets)
    p = harness(page_for, "manual")
    show(p, 0, form(THREE))
    cmd(p, {"action": "scan"})
    assert sorted(entries(p)) == ["0:1", "0:2", "0:3"]
    show(p, 0, form([fld("0:7", "Years of experience"), fld("0:8", "Salary expectations")]))
    assert entries(p) == {}
    cmd(p, {"action": "fill_all"})                           # nothing listed, nothing filled
    assert filled_ids(p) == []
    cmd(p, {"action": "scan"})
    cmd(p, {"action": "fill_all"})
    assert filled_ids(p) == [["0:7", "0:8"]]


def test_a_badge_fill_on_an_off_site_reads_and_asks_nothing(page_for):
    p = harness(page_for, "off")
    show(p, 0, form(THREE))
    before = kinds(p)
    cmd(p, {"action": "fill", "ids": ["0:2"], "frame": 0})
    assert kinds(p) == before and "scan" not in before and asks(p, "fill_plan") == []


def test_an_edit_of_a_field_left_alone_is_refused(page_for):
    items = [{"id": "0:1", "action": "fill", "value": "Sam", "source": "profile"},
             {"id": "0:2", "action": "leave", "source": "profile", "reason": "a secret"},
             {"id": "0:3", "action": "fill", "value": "x@y.z", "source": "profile"}]
    p = harness(page_for, "assist", replies={"fill_plan": {"items": items, "counts": {}}})
    show(p, 0, form(THREE))
    assert entries(p)["0:2"]["status"] == "left"
    cmd(p, {"action": "edit", "ids": ["0:2"], "value": "hunter2"})
    e = entries(p)["0:2"]
    assert e["status"] == "left" and (e.get("suggestion") or {}).get("value") is None


def test_claudes_category_brings_the_category_rule(page_for):
    # the label alone does not say it is an equal-opportunity question; Claude's plan does, and the user skips those
    odd = fld("0:4", "Which community do you belong to?", kind="select", options=["A", "B", "Prefer not to say"])
    items = [{"id": f["id"], "action": "fill", "value": "v", "source": "profile", "category": "contact"} for f in THREE]
    items.append({"id": "0:4", "action": "fill", "value": "Prefer not to say", "source": "answers", "category": "eeo"})
    p = harness(page_for, "auto", replies={"fill_plan": {"items": items, "counts": {}}})
    assert p.evaluate("(f) => __jc.sig.categoryOf(f)", odd) != "eeo"
    rules(p, categories={"eeo": "skip"})
    show(p, 0, form(THREE + [odd]))
    p.evaluate("__until(() => __log.sent.some((s) => s[2].kind === 'fill'))")
    assert filled_ids(p) == [["0:1", "0:2", "0:3"]]
    e = entries(p)["0:4"]
    assert e["category"] == "eeo" and e["selected"] is False
