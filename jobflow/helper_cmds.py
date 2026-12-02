"""Commands for the browser extension's helper: helper-selftest."""
from __future__ import annotations

import asyncio
import time

from . import config
from .cli import CommandError, command

SELFTEST_SCHEMA = {"type": "object", "properties": {"ok": {"const": True}},
                   "required": ["ok"], "additionalProperties": False}


async def _selftest(runner) -> dict:
    start = time.perf_counter()
    runner.prewarm()
    await runner.settle()
    warm = time.perf_counter()
    try:
        await runner.run("selftest", "This is a connection check. Set ok to true.", SELFTEST_SCHEMA)
        done = time.perf_counter()
    finally:
        await runner.close()
    init = runner.last_init or {}
    tools = init.get("tools")
    key_source = init.get("apiKeySource")   # "none": the subscription login, no API key
    ok = tools == [] and key_source == "none"
    return {"ok": ok, "latency_ms": round((done - warm) * 1000), "tools": tools,
            "model": init.get("model"), "connect_ms": round((warm - start) * 1000),
            "api_key_source": key_source, "_exit": 0 if ok else 1}


@command("helper-selftest", "Run one tiny Claude task through the helper's runner (a live call)")
def cmd_helper_selftest(a) -> dict:
    from .helper import claude   # the Agent SDK loads only for this command
    try:
        return asyncio.run(_selftest(claude.SdkRunner(config.home(), warm=1)))
    except claude.UsageLimitError as e:
        raise CommandError(f"{e} (resets {e.reset_at or 'at an unknown time'})")
    except claude.ClaudeTaskError as e:
        raise CommandError(str(e))


@command("helper-install", "Register the helper with Chrome (native messaging host, current user)")
def cmd_helper_install(a) -> dict:
    import json
    from pathlib import Path

    import jobflow
    from .helper import install
    manifest = Path(jobflow.__file__).resolve().parents[1] / "extension" / "manifest.json"
    try:
        key = json.loads(manifest.read_text(encoding="utf-8"))["key"]
    except (OSError, KeyError, ValueError) as e:
        raise CommandError(f"cannot read the extension key from {manifest}: {e}")
    return install.install(config.home(), key)
