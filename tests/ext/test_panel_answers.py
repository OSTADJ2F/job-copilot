"""The Answers view (Task 31, spec §7.3): every saved answer with search, edit and delete (delete asks first), and the
questions with a rule, each with Remove."""
from tests.ext.test_panel_jobs import reply, sent


def a(q, answer, kind="factual", scope="global", source="user", options_seen=()):
    return {"q": q, "answer": answer, "kind": kind, "scope": scope, "source": source, "options_seen": list(options_seen)}


ROWS = [a("are you legally authorized to work in canada", "Yes", options_seen=["Yes", "No"]),
        a("why do you want to work here", "Because Acme builds payments.", kind="freetext", scope="company:acme"),
        a("languages you speak", ["English", "French"]),
        a("i agree to the privacy policy", True, kind="consent", source="model-approved"),
        a("<img src=x onerror=window.__pwned=1>", "<b>bold</b>")]


def answers(panel_page, rows=ROWS):
    p = panel_page("linked_manual")
    p.get_by_role("tab", name="Answers").click()
    reply(p, "answers_load", {"answers": rows})
    p.wait_for_selector("li.answer")
    return p


def shown(p):
    return p.locator("li.answer .answer-q").all_inner_texts()


def test_rows_show_answer_kind_scope_source_as_text(panel_page):
    p = answers(panel_page)
    assert len(shown(p)) == 5
    items = p.locator("li.answer")
    assert items.nth(1).locator(".answer-meta").inner_text() == "Written answer · only for acme · you"
    assert items.nth(2).locator(".answer-value").inner_text() == "English, French"
    assert items.nth(3).locator(".answer-value").inner_text() == "Yes"
    assert items.nth(3).locator(".answer-meta").inner_text() == "Consent · every company · approved by you"
    assert items.nth(4).locator(".answer-value").inner_text() == "<b>bold</b>"            # text, never HTML
    assert p.locator("li.answer img").count() == 0 and p.evaluate("window.__pwned || null") is None


def test_search_filters_by_question_and_answer(panel_page):
    p = answers(panel_page)
    box = p.get_by_role("textbox", name="Find an answer")
    box.fill("canada")
    assert shown(p) == ["are you legally authorized to work in canada"]
    box.fill("PAYMENTS")
    assert shown(p) == ["why do you want to work here"]
    box.fill("french")
    assert shown(p) == ["languages you speak"]
    box.fill("zzz")
    assert shown(p) == [] and p.get_by_text("No answer matches.").is_visible()


def test_edit_and_save(panel_page):
    p = answers(panel_page)
    item = p.locator("li.answer").nth(1)
    item.get_by_role("button", name="Edit").click()
    box = item.get_by_role("textbox", name="Answer")
    assert box.input_value() == "Because Acme builds payments."
    box.fill("  Payments at scale.  ")
    item.get_by_role("button", name="Save").click()
    (m,) = sent(p, "answer_update")
    assert {k: m[k] for k in ("q", "scope", "answer")} == {"q": "why do you want to work here", "scope": "company:acme",
                                                            "answer": "Payments at scale."}
    reply(p, "answer_update", a("why do you want to work here", "Payments at scale.", kind="freetext", scope="company:acme"))
    p.wait_for_function("document.querySelectorAll('li.answer .answer-value')[1].textContent === 'Payments at scale.'")
    # a list is edited one item per line; an empty answer cannot be saved
    item = p.locator("li.answer").nth(2)
    item.get_by_role("button", name="Edit").click()
    box = item.get_by_role("textbox", name="Answer")
    assert box.input_value() == "English\nFrench"
    box.fill("English\n\nSpanish\n")
    item.get_by_role("button", name="Save").click()
    assert sent(p, "answer_update")[1]["answer"] == ["English", "Spanish"]
    reply(p, "answer_update", error="no saved answer for that question", n=2)
    p.wait_for_selector("text=Couldn't save: no saved answer for that question")
    box.fill("   ")
    assert item.get_by_role("button", name="Save").is_disabled()
    item.get_by_role("button", name="Cancel").click()
    assert item.locator(".answer-value").inner_text() == "English, French"


def test_delete_asks_first(panel_page):
    p = answers(panel_page)
    item = p.locator("li.answer").nth(0)
    item.get_by_role("button", name="Delete").click()
    assert sent(p, "answer_delete") == []
    item.get_by_role("button", name="Keep it").click()                     # changed its mind
    assert sent(p, "answer_delete") == [] and len(shown(p)) == 5
    item.get_by_role("button", name="Delete").click()
    item.get_by_role("button", name="Delete for good").click()
    (m,) = sent(p, "answer_delete")
    assert {k: m[k] for k in ("q", "scope")} == {"q": "are you legally authorized to work in canada", "scope": "global"}
    reply(p, "answer_delete", {"deleted": True})
    p.wait_for_function("document.querySelectorAll('li.answer').length === 4")
    assert "are you legally authorized to work in canada" not in shown(p)


def test_load_failure_offers_retry(panel_page):
    p = panel_page("linked_manual")
    p.get_by_role("tab", name="Answers").click()
    reply(p, "answers_load", error="Helper not connected")
    p.get_by_role("button", name="Try again").click()
    reply(p, "answers_load", {"answers": []}, n=2)
    p.wait_for_selector("text=No saved answers yet.")


def test_rules_listed_with_remove(panel_page):
    p = answers(panel_page)
    rules = p.get_by_role("region", name="Questions with a rule").locator(".rules li")
    assert rules.all_inner_texts()[0].startswith("Gender — never fill on every site")
    assert rules.all_inner_texts()[1].startswith("Pronouns — never fill on jobs.acme.test")
    rules.nth(1).get_by_role("button", name="Remove").click()
    assert sent(p, "settings_patch") == [{"kind": "settings_patch", "patch": {"scope": "rule",
                                          "remove": {"sig": "s-Pronouns", "site": "jobs.acme.test"}}}]
