import pytest


def f(n, kind="text", label="Q", **kw):
    return {"id": f"0:{n}", "frame": 0, "kind": kind, "label": label, "required": False, "value": None, **kw}


def test_sig_ordinal_and_combobox_options(page_for):
    p = page_for("plain_article.html")
    sigs = p.evaluate("(fs) => __jc.sig.withSigs(fs).map((x) => x.sig)",
                      [f(1, label="Job title", section="Work"), f(2, label="Job  Title", section="work"),
                       f(3, "combobox", "Country"), f(4, "combobox", "Country", options=["Canada"]),
                       f(5, "select", "Level", options=["A"]), f(6, "select", "Level", options=["B"])])
    assert sigs[0] != sigs[1]                     # same question twice: ordinal 0 and 1
    one = p.evaluate("(fs) => __jc.sig.withSigs(fs).map((x) => x.sig)", [f(3, "combobox", "Country")])
    two = p.evaluate("(fs) => __jc.sig.withSigs(fs).map((x) => x.sig)", [f(9, "combobox", "Country", options=["Canada"])])
    assert one == two                              # a combobox's options never change its sig
    assert sigs[4] != sigs[5]                      # a select's options do


@pytest.mark.parametrize("field, cat", [
    (f(1, label="I agree to the privacy policy", kind="checkbox"), "consent"), (f(1, "file", "Resume"), "document"),
    (f(1, "select", "Gender"), "eeo"), (f(1, label="Salary expectations"), "salary"),
    (f(1, "radio", "Do you require sponsorship?"), "work_auth"), (f(1, "email", "Email"), "contact"),
    (f(1, label="Degree"), "education"), (f(1, label="Employer"), "experience"),
    (f(1, "textarea", "Why us"), "question"), (f(1, label="Favourite colour"), "other")])
def test_category(page_for, field, cat):
    assert page_for("plain_article.html").evaluate("(f) => __jc.sig.categoryOf(f)", field) == cat
