"""The plan cache (helper/tasks/plan_cache.py): a field planned once for a job is not sent to Claude again while the
profile, answers, posting and tailoring are unchanged."""
import json

from jobflow.helper import store
from jobflow.helper.claude import FakeRunner
from jobflow.helper.tasks import fill_plan as fp
from jobflow.helper.tasks import plan_cache


def field(n, kind="text", label="Question", **kw):
    return {"id": f"0:{n}", "frame": 0, "kind": kind, "label": label, "required": False, "value": None, **kw}


def fill(n, value, source="profile", **kw):
    return {"id": f"0:{n}", "action": "fill", "value": value, "source": source, **kw}


FIELDS = [field(1, label="First name"), field(2, "select", "Country", options=["Canada", "United States"]),
          field(3, label="Why us?")]
SIGS = {"0:1": "s-name", "0:2": "s-country", "0:3": "s-why"}
REPLY = {"items": [fill(1, "Sam"), fill(2, "Canada"), fill(3, "Because.", "drafted")]}


async def handle(ctx, fields=FIELDS, sigs=SIGS, **kw):
    return await fp.fill_plan_handler(ctx, {"job_id": ctx.job_id, "fields": fields, "sigs": sigs, **kw})


async def test_second_plan_makes_no_claude_call(ctx_job):
    ctx_job.runner = FakeRunner({"fill_plan": [REPLY]})
    first = await handle(ctx_job)
    assert first["cached"] == [] and [i["value"] for i in first["items"]] == ["Sam", "Canada", "Because."]
    again = [dict(f, id=f"0:{n + 10}") for n, f in enumerate(FIELDS, 1)]   # re-rendered: new IDs, the same sigs
    second = await handle(ctx_job, again, {f["id"]: SIGS[f"0:{n}"] for n, f in enumerate(again, 1)})
    assert len(ctx_job.runner.calls) == 1
    assert second["cached"] == ["0:11", "0:12", "0:13"]
    assert [(i["id"], i["value"]) for i in second["items"]] == [("0:11", "Sam"), ("0:12", "Canada"), ("0:13", "Because.")]
    assert second["counts"] == first["counts"]
    stored = json.loads((store.job_folder(ctx_job.conn, ctx_job.job_id) / "plan-cache.json").read_text(encoding="utf-8"))
    assert set(stored["items"]) == {"s-name", "s-country", "s-why"} and "id" not in stored["items"]["s-name"]


async def test_only_what_is_not_cached_goes_to_claude_with_the_rest_as_context(ctx_job):
    ctx_job.runner = FakeRunner({"fill_plan": [{"items": [fill(1, "Sam")]}, {"items": [fill(3, "Because.", "drafted")]}]})
    await handle(ctx_job, FIELDS[:1], {"0:1": "s-name"})
    r = await handle(ctx_job, [FIELDS[0], FIELDS[2]], {"0:1": "s-name", "0:3": "s-why"})
    assert r["cached"] == ["0:1"] and [i["id"] for i in r["items"]] == ["0:1", "0:3"]
    prompt = ctx_job.runner.calls[1][1]
    assert '"id": "0:1"' in prompt.split('<data name="context_fields">', 1)[1].split("</data>", 1)[0]


async def test_targets_and_cache_together(ctx_job):
    ctx_job.runner = FakeRunner({"fill_plan": [REPLY]})
    await handle(ctx_job)
    r = await handle(ctx_job, targets=["0:2"])
    assert r["cached"] == ["0:2"] and [i["id"] for i in r["items"]] == ["0:2"] and len(ctx_job.runner.calls) == 1


async def test_cache_invalidated_by_answers_change(ctx_job):
    ctx_job.runner = FakeRunner({"fill_plan": [REPLY, REPLY]})
    await handle(ctx_job)
    answers = ctx_job.home / "data" / "answers.yaml"
    answers.write_text(answers.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    r = await handle(ctx_job)
    assert len(ctx_job.runner.calls) == 2 and r["cached"] == []


async def test_cache_invalidated_by_tailoring(ctx_job):
    ctx_job.runner = FakeRunner({"fill_plan": [REPLY, REPLY]})
    await handle(ctx_job)
    (store.job_folder(ctx_job.conn, ctx_job.job_id) / "tailor.json").write_text('{"state": "ready"}', encoding="utf-8")
    await handle(ctx_job)
    assert len(ctx_job.runner.calls) == 2


async def test_cached_value_rechecked_against_options(ctx_job):
    ctx_job.runner = FakeRunner({"fill_plan": [REPLY, {"items": [fill(2, "CA")]}]})
    await handle(ctx_job)
    changed = [FIELDS[0], field(2, "select", "Country", options=["CA", "US"]), FIELDS[2]]
    r = await handle(ctx_job, changed)
    assert r["cached"] == ["0:1", "0:3"] and len(ctx_job.runner.calls) == 2
    assert [f["id"] for f in json.loads(ctx_job.runner.calls[1][1].split('<data name="fields">\n', 1)[1]
                                        .split("\n</data>", 1)[0])] == ["0:2"]
    assert next(i for i in r["items"] if i["id"] == "0:2")["value"] == "CA"


async def test_a_cached_value_too_long_for_the_field_now_is_planned_again(ctx_job):
    ctx_job.runner = FakeRunner({"fill_plan": [{"items": [fill(3, "Because Acme builds payments.", "drafted")]},
                                               {"items": [fill(3, "Payments.", "drafted")]}]})
    await handle(ctx_job, [FIELDS[2]], {"0:3": "s-why"})
    r = await handle(ctx_job, [dict(FIELDS[2], maxlength=10)], {"0:3": "s-why"})
    assert r["cached"] == [] and r["items"][0]["value"] == "Payments."


async def test_ask_user_is_never_cached(ctx_job):
    ask = {"items": [{"id": "0:1", "action": "ask_user", "question": "Your name?"}]}
    ctx_job.runner = FakeRunner({"fill_plan": [ask, ask]})
    await handle(ctx_job, FIELDS[:1], {"0:1": "s-name"})
    r = await handle(ctx_job, FIELDS[:1], {"0:1": "s-name"})
    assert len(ctx_job.runner.calls) == 2 and r["cached"] == []


async def test_corrupt_cache_file_is_ignored(ctx_job):
    ctx_job.runner = FakeRunner({"fill_plan": [REPLY, REPLY]})
    path = store.job_folder(ctx_job.conn, ctx_job.job_id) / "plan-cache.json"
    path.write_text("{not json", encoding="utf-8")
    r = await handle(ctx_job)
    assert r["cached"] == [] and json.loads(path.read_text(encoding="utf-8"))["items"]   # replaced with a good one
    path.write_text('{"inputs": 5, "items": []}', encoding="utf-8")
    assert (await handle(ctx_job))["cached"] == []


async def test_no_sigs_no_cache(ctx_job):
    ctx_job.runner = FakeRunner({"fill_plan": [REPLY, REPLY]})
    r = await fp.fill_plan_handler(ctx_job, {"job_id": ctx_job.job_id, "fields": FIELDS})
    await fp.fill_plan_handler(ctx_job, {"job_id": ctx_job.job_id, "fields": FIELDS})
    assert len(ctx_job.runner.calls) == 2 and r["cached"] == []


def test_load_and_store(tmp_path):
    plan_cache.store(tmp_path, "h1", {"s": {"action": "fill", "value": "x", "source": "profile", "category": "other"}})
    assert plan_cache.load(tmp_path, "h1") == {"s": {"action": "fill", "value": "x", "source": "profile", "category": "other"}}
    assert plan_cache.load(tmp_path, "h2") == {}
    assert plan_cache.load(tmp_path / "nowhere", "h1") == {}
    assert [p.name for p in tmp_path.iterdir()] == ["plan-cache.json"]                  # no temp file left
