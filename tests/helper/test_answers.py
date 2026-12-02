import pytest

from jobflow import config
from jobflow.helper import app
from jobflow.helper.app import HelperError
from jobflow.helper.tasks.answers import save_answer


def rows(home):
    return config.load_answers(home / "data" / "answers.yaml")


def test_answer_appends_new_entry(ctx):
    before = len(rows(ctx.home))
    save_answer(ctx.home, "Are you legally authorized to work in Canada?", "Yes", "factual", "user", ["Yes", "No"])
    got = rows(ctx.home)
    assert len(got) == before + 1
    assert got[-1] == config.Answer(q="are you legally authorized to work in canada", answer="Yes", kind="factual",
                                    options_seen=["Yes", "No"], scope="global", source="user")


def test_answer_updates_existing_entry(ctx):
    save_answer(ctx.home, "Are you legally authorized to work in Canada?", "Yes", "factual", "user", ["Yes", "No"])
    before = len(rows(ctx.home))
    save_answer(ctx.home, "are you legally authorized to work in canada", "No", "factual", "inferred", ["No", "Maybe"])
    got = rows(ctx.home)
    assert len(got) == before
    e = got[-1]
    assert e.answer == "No" and e.source == "inferred" and e.options_seen == ["Yes", "No", "Maybe"]


def test_answer_keeps_other_scopes(ctx):
    path = ctx.home / "data" / "answers.yaml"
    config.save_answers(path, [config.Answer(q="relocate", answer="No", scope="acme")])
    save_answer(ctx.home, "Relocate?", "Yes", "factual", "user", None)
    got = rows(ctx.home)
    assert [(a.q, a.scope, a.answer) for a in got] == [("relocate", "acme", "No"), ("relocate", "global", "Yes")]
    save_answer(ctx.home, "relocate", "Maybe", "factual", "user", None)
    assert [(a.scope, a.answer) for a in rows(ctx.home)] == [("acme", "No"), ("global", "Maybe")]


@pytest.mark.parametrize("answer", ["", "   ", None, [], [""]])
def test_empty_answer_is_bad_request(ctx, answer):
    with pytest.raises(HelperError) as e:
        save_answer(ctx.home, "Q?", answer, "factual", "user", None)
    assert e.value.code == "bad_request"


@pytest.mark.parametrize("kind, source", [("nope", "user"), ("factual", "nope")])
def test_bad_kind_or_source_is_bad_request(ctx, kind, source):
    with pytest.raises(HelperError) as e:
        save_answer(ctx.home, "Q?", "x", kind, source, None)
    assert e.value.code == "bad_request"


async def test_handler_saves_factual_user_answer(ctx_job):
    ctx = ctx_job
    r = await app.dispatch(ctx, {"id": 1, "type": "answer", "job_id": 1, "field_id": "0:3",
                                 "question": "Years of Python?", "answer": ["a", "b"], "options": ["a", "b", "c"]})
    assert r == {"id": 1, "ok": True, "result": {"ok": True}}
    e = rows(ctx.home)[-1]
    assert (e.q, e.answer, e.kind, e.source, e.options_seen) == ("years of python", ["a", "b"], "factual", "user",
                                                                 ["a", "b", "c"])


@pytest.mark.parametrize("question", ["What is your SIN?", "Passport number", "Bank account number",
                                      "Credit card number", "Create a password"])
async def test_panel_never_saves_a_secret_answer(ctx_job, question):
    before = (ctx_job.home / "data" / "answers.yaml").read_text(encoding="utf-8")
    r = await app.dispatch(ctx_job, {"id": 1, "type": "answer", "job_id": ctx_job.job_id, "field_id": "0:1",
                                     "field_kind": "text", "question": question, "answer": "123 456 789"})
    assert r["ok"] is False and r["code"] == "bad_request" and "never saved" in r["error"]
    assert (ctx_job.home / "data" / "answers.yaml").read_text(encoding="utf-8") == before
    with pytest.raises(HelperError) as e:
        save_answer(ctx_job.home, question, "123 456 789", "factual", "user", None)
    assert e.value.code == "bad_request"


async def test_panel_saves_a_date_of_birth(ctx_job):
    r = await app.dispatch(ctx_job, {"id": 1, "type": "answer", "job_id": ctx_job.job_id, "field_id": "0:1",
                                     "question": "Date of birth", "answer": "1990-01-01"})
    assert r["ok"] is True and rows(ctx_job.home)[-1].q == "date of birth"


@pytest.mark.parametrize("msg", [{"question": "", "answer": "x"}, {"question": "Q", "answer": ""},
                                 {"question": 5, "answer": "x"}, {"question": "Q", "answer": "x", "options": "yes"},
                                 {"question": "Q", "answer": {"a": 1}}])
async def test_handler_rejects_bad_input(ctx_job, msg):
    r = await app.dispatch(ctx_job, {"id": 1, "type": "answer", "job_id": 1, "field_id": "0:1", **msg})
    assert r["ok"] is False and r["code"] == "bad_request"


@pytest.mark.parametrize("kind", ["textarea", "contenteditable"])
async def test_free_text_is_saved_for_the_jobs_company_only(ctx_job, kind):
    ctx = ctx_job
    msg = {"type": "answer", "job_id": ctx.job_id, "field_id": "0:3", "field_kind": kind, "question": "Why us?",
           "answer": "Because rockets.", "options": []}
    assert (await app.dispatch(ctx, {"id": 1, **msg}))["ok"] is True
    e = rows(ctx.home)[-1]
    assert (e.q, e.kind, e.source, e.scope, e.answer) == ("why us", "freetext", "user", "company:acme", "Because rockets.")
    # the same question for another company is a separate entry; the same company updates its own
    ctx.conn.execute("UPDATE jobs SET company='Globex Inc' WHERE id=?", (ctx.job_id,))
    await app.dispatch(ctx, {"id": 2, **msg, "answer": "Globex rocks."})
    await app.dispatch(ctx, {"id": 3, **msg, "answer": "Still Globex."})
    assert [(a.scope, a.answer) for a in rows(ctx.home) if a.q == "why us"] == [
        ("company:acme", "Because rockets."), ("company:globex", "Still Globex.")]


async def test_free_text_needs_a_known_job(ctx_job):
    for job_id in (None, 9999, True):
        r = await app.dispatch(ctx_job, {"id": 1, "type": "answer", "job_id": job_id, "field_kind": "textarea",
                                         "question": "Why us?", "answer": "x"})
        assert r["ok"] is False and r["code"] == "bad_request"


async def test_other_kinds_stay_global_factual(ctx_job):
    await app.dispatch(ctx_job, {"id": 1, "type": "answer", "job_id": ctx_job.job_id, "field_kind": "text",
                                 "question": "Phone?", "answer": "555"})
    e = rows(ctx_job.home)[-1]
    assert (e.kind, e.scope) == ("factual", "global")


def test_saving_one_answer_keeps_every_other_entry_whole(ctx):
    path = ctx.home / "data" / "answers.yaml"
    import yaml
    data = [{"q": "relocate", "answer": False, "kind": "factual", "options_seen": ["Yes", "No"], "scope": "company:acme",
             "source": "profile", "note": "asked 2026-01"},
            {"q": "languages", "answer": ["en", "fr"], "kind": "factual", "options_seen": [], "scope": "global",
             "source": "user", "added_by": "me"},
            {"q": "pronouns", "answer": "he/him", "kind": "eeo", "options_seen": [], "scope": "global", "source": "user"}]
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    save_answer(ctx.home, "Phone?", "555", "factual", "user", None)
    save_answer(ctx.home, "Languages", ["en"], "factual", "user", None)
    got = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert got[0] == data[0] and got[2] == data[2]                         # untouched, same order and extra keys
    assert got[1] == data[1] | {"answer": ["en"]}                          # updated in place; its extra key stays
    assert [e["q"] for e in got] == ["relocate", "languages", "pronouns", "phone"]
