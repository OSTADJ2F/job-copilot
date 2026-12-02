"""The panel's question controls: which control a field gets, what each submits, and drafts kept across re-renders."""
import pytest

SETUP = """(q) => {
  window.__got = [];
  const form = __jc.questions.questionForm(q, (a) => window.__got.push(a));
  document.body.replaceChildren(form);
  return form.outerHTML;
}"""


def q(kind="text", options=None, question="Why us?", id="0:1"):
    return {"id": id, "frame": 0, "kind": kind, "question": question, **({"options": options} if options else {})}


def mount(p, question):
    p.evaluate(SETUP, question)


def got(p):
    return p.evaluate("window.__got")


@pytest.mark.parametrize("kind, options, control", [
    ("text", None, "input"), ("email", None, "input"), ("textarea", None, "textarea"),
    ("radio", ["Yes", "No"], "buttons"), ("select", ["a", "b", "c", "d", "e"], "buttons"),
    ("select", ["a", "b", "c", "d", "e", "f"], "select"), ("combobox", ["Yes", "No"], "buttons"),
    ("combobox", list("abcdefg"), "select"), ("combobox", None, "input"),
    ("checkbox_group", ["a", "b"], "checks"), ("checkbox_group", list("abcdefgh"), "checks"),
    ("radio", None, "input"), ("textarea", ["a"], "textarea"),
])
def test_which_control_a_question_gets(page_for, kind, options, control):
    p = page_for("plain_article.html")
    assert p.evaluate("(q) => __jc.questions.controlFor(q)", q(kind, options)) == control


def test_option_buttons_submit_the_exact_option_text(page_for):
    p = page_for("plain_article.html")
    mount(p, q("radio", ["Yes", "No, I need <b>sponsorship</b>"]))
    assert p.locator("button").all_inner_texts() == ["Yes", "No, I need <b>sponsorship</b>"]   # text, never markup
    assert p.locator("b").count() == 0
    p.get_by_role("button", name="No, I need").click()
    assert got(p) == ["No, I need <b>sponsorship</b>"]


def test_select_with_many_options_submits_the_chosen_one(page_for):
    p = page_for("plain_article.html")
    mount(p, q("select", list("abcdefg")))
    save = p.get_by_role("button", name="Save")
    assert save.is_disabled()                                                # nothing chosen yet
    p.select_option("select", "e")
    save.click()
    assert got(p) == ["e"]


def test_checkbox_group_submits_a_list_in_option_order(page_for):
    p = page_for("plain_article.html")
    mount(p, q("checkbox_group", ["Python", "Go", "Rust"]))
    save = p.get_by_role("button", name="Save")
    assert save.is_disabled()
    p.get_by_label("Rust").check()
    p.get_by_label("Python").check()
    save.click()
    assert got(p) == [["Python", "Rust"]]


@pytest.mark.parametrize("kind, tag", [("text", "input"), ("textarea", "textarea")])
def test_free_text_submits_trimmed_text_and_never_empty(page_for, kind, tag):
    p = page_for("plain_article.html")
    mount(p, q(kind))
    assert p.locator(tag).count() == 1
    save = p.get_by_role("button", name="Save")
    assert save.is_disabled()
    p.fill(tag, "   ")
    assert save.is_disabled()
    p.fill(tag, "  Because <i>reasons</i>  ")
    save.click()
    assert got(p) == ["Because <i>reasons</i>"] and p.locator("i").count() == 0


def test_enter_submits_a_single_line_answer(page_for):
    p = page_for("plain_article.html")
    mount(p, q("text"))
    p.fill("input", "Toronto")
    p.press("input", "Enter")
    assert got(p) == ["Toronto"]


def test_a_draft_survives_the_panel_rendering_again(page_for):
    p = page_for("plain_article.html")
    mount(p, q("text"))
    p.fill("input", "half-typed")
    mount(p, q("text"))                                                      # the next push re-renders the list
    assert p.input_value("input") == "half-typed"
    mount(p, q("text", question="Another?", id="0:2"))                       # another question has its own
    assert p.input_value("input") == ""
    mount(p, q("checkbox_group", ["a", "b"], question="Pick", id="0:3"))
    p.get_by_label("b").check()
    mount(p, q("checkbox_group", ["a", "b"], question="Pick", id="0:3"))
    assert p.get_by_label("b").is_checked() and not p.get_by_label("a").is_checked()


def test_answer_message_shape(page_for):
    p = page_for("plain_article.html")
    msg = p.evaluate("(q) => __jc.questions.answerMessage(5, q, 'Yes')", q("radio", ["Yes", "No"], "Authorized?"))
    assert msg == {"kind": "answer", "tabId": 5, "field_id": "0:1", "field_kind": "radio", "question": "Authorized?",
                   "answer": "Yes", "options": ["Yes", "No"]}
    msg = p.evaluate("(q) => __jc.questions.answerMessage(5, q, 'x')", q("text"))
    assert msg["options"] == []


# ---- the list, as the panel renders it

LIST = """([a, say]) => {
  window.__sent = []; window.__scrolled = [];
  const section = __jc.questions.questionList(a, (q, ans) => window.__sent.push([q.id, ans]), (q) => window.__scrolled.push(q.id));
  document.body.replaceChildren(...(section ? [section] : []));
  return !!section;
}"""


def show(p, questions, answering=None):
    return p.evaluate(LIST, [{"questions": questions, "answering": answering or []}, None])


def test_list_renders_each_kind_and_option_count(page_for):
    p = page_for("plain_article.html")
    qs = [q("radio", ["Yes", "No"], "Authorized?", "0:1"), q("select", list("abcdefg"), "Country", "0:2"),
          q("checkbox_group", ["x", "y"], "Languages", "0:3"), q("textarea", None, "Why us?", "0:4"),
          q("text", None, "Phone?", "0:5")]
    assert show(p, qs) is True
    assert p.locator("li").count() == 5 and p.locator("h2").inner_text() == "Questions for you"
    assert p.locator("li").nth(0).locator("button.option").count() == 2
    assert p.locator("li").nth(1).locator("select").count() == 1 and p.locator("li").nth(1).locator("button.option").count() == 0
    assert p.locator("li").nth(2).locator("input[type=checkbox]").count() == 2
    assert p.locator("li").nth(3).locator("textarea").count() == 1
    assert p.locator("li").nth(4).locator("input[type=text]").count() == 1
    p.locator("li").nth(4).get_by_role("button", name="scroll to field").click()
    assert p.evaluate("window.__scrolled") == ["0:5"]
    assert show(p, []) is False and p.locator("section").count() == 0


def test_an_answer_locks_the_question_so_a_second_click_does_nothing(page_for):
    p = page_for("plain_article.html")
    show(p, [q("radio", ["Yes", "No"], "Authorized?", "0:1")])
    p.get_by_role("button", name="Yes").dblclick()
    assert p.evaluate("window.__sent") == [["0:1", "Yes"]]
    assert p.get_by_role("button", name="No").is_disabled()
    show(p, [q("text", None, "Phone?", "0:5")])
    p.fill("input[type=text]", "555")
    p.press("input[type=text]", "Enter")
    p.press("input[type=text]", "Enter")
    p.get_by_role("button", name="Save").click(force=True)
    assert p.evaluate("window.__sent") == [["0:5", "555"]]
    assert p.locator("input[type=text]").is_disabled()


def test_a_question_being_saved_renders_disabled_after_a_re_render(page_for):
    p = page_for("plain_article.html")
    show(p, [q("radio", ["Yes", "No"], "Authorized?", "0:1"), q("text", None, "Phone?", "0:5")], answering=["0:1"])
    assert p.locator("button.option").evaluate_all("(bs) => bs.map((b) => b.disabled)") == [True, True]
    assert p.locator("input[type=text]").is_enabled()


def test_focus_and_draft_survive_a_re_render_where_a_question_above_was_removed(page_for):
    p = page_for("plain_article.html")
    above, phone = q("text", None, "Name?", "0:1"), q("text", None, "Phone?", "0:5")
    pick = q("checkbox_group", ["a", "b"], "Pick", "0:7")
    show(p, [above, phone, pick])
    p.locator("li").nth(1).locator("input[type=text]").fill("555-12")
    focus = p.evaluate("""() => { const f = __jc.questions.focusOf(document.body, document.activeElement);
      window.__focus = f; return f; }""")
    assert focus == {"q": "0:5", "role": "text", "caret": 6}
    show(p, [phone, pick])                                                   # "Name?" was answered: the phone input moves up
    assert p.evaluate("(f) => __jc.questions.refocus(document.body, f)", focus) is True
    assert p.evaluate("document.activeElement.dataset.jcq") == "0:5"
    assert p.evaluate("[document.activeElement.value, document.activeElement.selectionStart]") == ["555-12", 6]
    # the focused question itself gone: nothing else takes its focus
    show(p, [pick])
    assert p.evaluate("(f) => __jc.questions.refocus(document.body, f)", focus) is False
    assert p.evaluate("document.activeElement === document.body")
    # a checkbox keeps its role too, and the draft of a question that left the list is dropped
    p.get_by_label("b").check()
    f = p.evaluate("__jc.questions.focusOf(document.body, document.activeElement)")
    assert f["role"] == "check:b"
    show(p, [above, pick])
    assert p.get_by_label("b").is_checked() and p.evaluate("(f) => __jc.questions.refocus(document.body, f)", f)
    assert p.evaluate("document.activeElement.dataset.jcr") == "check:b"
    show(p, [phone])
    assert p.input_value("input[type=text]") == ""                           # its draft left with it
