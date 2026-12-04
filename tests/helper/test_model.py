"""The model handler: the side panel reads and sets the Claude model (Haiku or Sonnet) every task uses."""
import json

import pytest

from jobflow.helper import app, claude, tasks  # noqa: F401  (tasks registers the handlers)
from tests.helper.conftest import ctx  # noqa: F401  (fixture)


async def call(c, **msg):
    return await app.dispatch(c, {"id": 1, "type": "model", **msg})


async def test_the_model_is_sonnet_until_one_is_chosen(ctx):
    assert (await call(ctx, get=True))["result"] == {"model": "sonnet"}


async def test_choosing_a_model_keeps_it_and_tells_the_runner(ctx):
    seen = []
    ctx.runner.set_model = seen.append
    assert (await call(ctx, model="haiku"))["result"] == {"model": "haiku"}
    assert seen == ["haiku"]
    assert (await call(ctx, get=True))["result"] == {"model": "haiku"}
    saved = json.loads((ctx.home / "data" / claude.MODEL_SETTING).read_text(encoding="utf-8"))
    assert saved == {"model": "haiku"}
    assert claude.build_options(ctx.home).model == "haiku"   # the jobflow commands follow it too


@pytest.mark.parametrize("msg", [{"model": "opus"}, {"model": "claude-haiku-5-5"}, {"model": None}, {}])
async def test_only_haiku_or_sonnet_can_be_chosen(ctx, msg):
    r = await call(ctx, **msg)
    assert r["ok"] is False and r["code"] == "bad_request"
    assert not (ctx.home / "data" / claude.MODEL_SETTING).exists()
