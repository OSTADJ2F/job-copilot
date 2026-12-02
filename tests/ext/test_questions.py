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
    assert msg == {"kind": "answer", "tabId": 5, "field_id": "0:1", "question": "Authorized?", "answer": "Yes",
                   "options": ["Yes", "No"]}
    msg = p.evaluate("(q) => __jc.questions.answerMessage(5, q, 'x')", q("text"))
    assert msg["options"] == []
