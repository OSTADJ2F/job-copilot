import asyncio

import jobflow
from jobflow.helper import app


class WarmRunner:
    def __init__(self):
        self.calls = 0

    def prewarm(self):
        self.calls += 1


class BrokenRunner:
    def prewarm(self):
        raise RuntimeError("boom")


async def test_ping_prewarms_runner_once(ctx):
    ctx.runner = WarmRunner()
    r = await app.dispatch(ctx, {"id": 1, "type": "ping"})
    await asyncio.sleep(0.05)
    assert r == {"id": 1, "ok": True, "result": {"version": jobflow.__version__}}
    assert ctx.runner.calls == 1


async def test_ping_with_fake_runner_still_works(ctx):
    r = await app.dispatch(ctx, {"id": 2, "type": "ping"})
    assert r["ok"] and r["result"]["version"] == jobflow.__version__


async def test_ping_survives_prewarm_failure(ctx, caplog):
    ctx.runner = BrokenRunner()
    r = await app.dispatch(ctx, {"id": 3, "type": "ping"})
    await asyncio.sleep(0.05)
    assert r["ok"]
    assert "prewarm failed" in caplog.text
