"""Message dispatcher: handler registry and the Ctx handed to every handler."""
import asyncio
import logging
import sqlite3
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable

import jobflow

if TYPE_CHECKING:   # claude.py imports this module
    from jobflow.helper.claude import Runner

log = logging.getLogger("jobflow.helper")

CODES = ("bad_request", "usage_limit", "claude_error", "not_application_form", "cover_unsupported", "render_failed",
         "internal")


@dataclass
class Ctx:
    runner: "Runner"
    conn: sqlite3.Connection
    emit: Callable[[dict], None]
    home: Path
    # starts a program and does not wait for it (reveal opens Explorer); replaced in tests
    launch: Callable[[list[str]], Any] = field(default=subprocess.Popen)


class HelperError(Exception):
    """Raised by handlers to report a failure with a specific code (and extra reply fields)."""

    def __init__(self, message: str, code: str = "internal", **extra: Any):
        super().__init__(message)
        self.code = code
        self.extra = extra


Handler = Callable[[Ctx, dict], Awaitable[Any]]
_HANDLERS: dict[str, Handler] = {}


def handler(name: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        _HANDLERS[name] = fn
        return fn

    return register


async def dispatch(ctx: Ctx, msg: dict) -> dict:
    mid = msg.get("id")
    kind = msg.get("type")
    fn = _HANDLERS.get(kind) if isinstance(kind, str) else None
    if fn is None:
        return {"id": mid, "ok": False, "error": f"unknown message type: {kind}", "code": "bad_request"}
    try:
        return {"id": mid, "ok": True, "result": await fn(ctx, msg)}
    except HelperError as e:
        code = e.code if e.code in CODES else "internal"
        return {"id": mid, "ok": False, "error": str(e), "code": code, **e.extra}
    except Exception as e:
        log.exception("handler %s failed", kind)
        return {"id": mid, "ok": False, "error": str(e) or type(e).__name__, "code": "internal"}


_BACKGROUND: set[asyncio.Task] = set()   # strong refs so tasks are not garbage-collected


async def _prewarm(runner: Any) -> None:
    try:
        runner.prewarm()
    except Exception:
        log.exception("runner prewarm failed")


@handler("ping")
async def ping(ctx: Ctx, msg: dict) -> dict:
    if callable(getattr(ctx.runner, "prewarm", None)):
        task = asyncio.create_task(_prewarm(ctx.runner))
        _BACKGROUND.add(task)
        task.add_done_callback(_BACKGROUND.discard)
    return {"version": jobflow.__version__}
