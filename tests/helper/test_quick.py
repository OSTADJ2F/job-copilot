"""quick_values: identity fields from the profile and exact saved answers, with no Claude call (Task 32)."""
import pytest
import yaml

from jobflow import config
from jobflow.helper import app, tasks  # noqa: F401  (tasks: registers every handler)


def f(fid, label, kind="text", options=None, value=""):
    out = {"id": fid, "frame": 0, "kind": kind, "label": label, "required": False, "value": value}
    if options:
        out["options"] = options
    return out


def bank(ctx, *answers):
    config.save_answers(ctx.home / "data" / "answers.yaml", list(answers))


def profile(ctx, **links):
    path = ctx.home / "data" / "profile.yaml"
    p = yaml.safe_load(path.read_text(encoding="utf-8"))
    p["identity"].update(phone="+1 416 555 0100", city="Toronto")
    p["links"].update(links)
    path.write_text(yaml.safe_dump(p, sort_keys=False, allow_unicode=True), encoding="utf-8")


async def quick(ctx, fields, job_id=None):
    r = await app.dispatch(ctx, {"id": 1, "type": "quick_values", "job_id": job_id or ctx.job_id, "fields": fields})
    assert r["ok"] is True, r
    return {i["id"]: i for i in r["result"]["items"]}


async def test_identity_fields(ctx_job):
    profile(ctx_job, linkedin="linkedin.com/in/sam", github="", portfolio="sam.dev")
    got = await quick(ctx_job, [f("1", "First Name *"), f("2", "Last name"), f("3", "Full name"), f("4", "Email address", "email"),
                                f("5", "Phone", "tel"), f("6", "City"), f("7", "LinkedIn Profile"), f("8", "GitHub"),
                                f("9", "Portfolio"), f("10", "Name", "select", ["Sam"]), f("11", "Tell us your name", "textarea"),
                                f("12", "Email", "email", value="other@example.test")])
    assert {k: v["value"] for k, v in got.items()} == {"1": "Sam", "2": "Rivera", "3": "Sam Rivera", "4": "sam@example.test",
                                                        "5": "+1 416 555 0100", "6": "Toronto", "7": "linkedin.com/in/sam",
                                                        "9": "sam.dev"}
    assert got["1"] == {"id": "1", "action": "fill", "value": "Sam", "source": "profile", "category": "contact"}
    # an empty profile value (GitHub), another kind (a select, a textarea) or a site's different value: not quick


async def test_exact_answer_match_respects_scope_and_options(ctx_job):
    bank(ctx_job, config.Answer(q="are you legally authorized to work in canada", answer="Yes"),
         config.Answer(q="willing to relocate", answer="No"),
         config.Answer(q="willing to relocate", answer="Yes", scope="company:acme"),
         config.Answer(q="notice period", answer="2 weeks", scope="company:globex"),
         config.Answer(q="years of python", answer="Five"),
         config.Answer(q="years of go", answer="3", scope=f"job:{ctx_job.job_id}"))
    got = await quick(ctx_job, [f("1", "Are you legally authorized to work in Canada?", "radio", ["Yes", "No"]),
                                f("2", "Willing to relocate?", "select", ["Yes", "No"]),
                                f("3", "Notice period"),
                                f("4", "Years of Python", "select", ["1-2", "3-5"]),
                                f("5", "Years of Go"),
                                f("6", "Are you legally authorized to work in Canada (US)?", "radio", ["Yes", "No"])])
    assert {k: (v["value"], v["source"]) for k, v in got.items()} == {"1": ("Yes", "answers"), "2": ("Yes", "answers"),
                                                                     "5": ("3", "answers")}
    # this company's answer wins over the global one; another company's never; an answer the options don't hold: Claude


async def test_inferred_answers_are_not_quick(ctx_job):
    bank(ctx_job, config.Answer(q="willing to relocate", answer="Yes", source="inferred"),
         config.Answer(q="salary expectations", answer="90000", source="model-approved"),
         config.Answer(q="why acme", answer="Payments.", kind="freetext", scope="company:acme"))
    got = await quick(ctx_job, [f("1", "Willing to relocate"), f("2", "Salary expectations"), f("3", "Why Acme")])
    assert list(got) == ["2"]


async def test_eeo_answer_is_quick(ctx_job):
    bank(ctx_job, config.Answer(q="gender", answer="Decline to state", kind="eeo"))
    got = await quick(ctx_job, [f("1", "Gender", "select", ["Woman", "Man", "Decline to state"])])
    assert got["1"]["value"] == "Decline to state" and got["1"]["source"] == "answers"


async def test_secret_and_consent_never(ctx_job):
    bank(ctx_job, config.Answer(q="i agree to the privacy policy", answer="Yes", kind="consent"),
         config.Answer(q="do you agree to the terms", answer="Yes"),
         config.Answer(q="social insurance number", answer="123"))
    got = await quick(ctx_job, [f("1", "I agree to the privacy policy", "checkbox"), f("2", "Do you agree to the terms?", "radio", ["Yes", "No"]),
                                f("3", "Social insurance number"), f("4", "Résumé", "file")])
    assert got == {}


async def test_no_claude_call(ctx_job):
    bank(ctx_job, config.Answer(q="willing to relocate", answer="No"))
    await quick(ctx_job, [f("1", "First name"), f("2", "Willing to relocate"), f("3", "Something else")])
    assert ctx_job.runner.calls == []


async def test_password_page_and_bad_input(ctx_job):
    assert await quick(ctx_job, [f("1", "First name"), f("2", "Password", "password")]) == {}
    for msg in [{"fields": []}, {"job_id": ctx_job.job_id, "fields": "x"}, {"job_id": 99999, "fields": [f("1", "First name")]}]:
        r = await app.dispatch(ctx_job, {"id": 1, "type": "quick_values", **msg})
        assert r["ok"] is False and r["code"] == "bad_request"
