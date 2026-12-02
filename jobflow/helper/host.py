"""Chrome native messaging framing and the helper's main loop."""
import asyncio
import json
import logging
import os
import struct
import sys
import threading
from typing import BinaryIO, Callable

from jobflow import config, db
from jobflow.helper import app, claude
from jobflow.helper import tasks  # noqa: F401  (registers the handlers)

MAX_MESSAGE = 1_000_000


def encode(msg: dict) -> bytes:
    body = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_MESSAGE:
        raise ValueError(f"message is {len(body)} bytes; the limit is {MAX_MESSAGE}")
    return struct.pack("<I", len(body)) + body


def _read_exact(stream: BinaryIO, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf


def read_message(stream: BinaryIO) -> dict | None:
    """Next message, or None at EOF."""
    header = _read_exact(stream, 4)
    if len(header) < 4:
        return None
    (length,) = struct.unpack("<I", header)
    body = _read_exact(stream, length)
    if len(body) < length:
        return None
    return json.loads(body.decode("utf-8"))


def claim_stdout() -> BinaryIO:
    """Keep the real stdout buffer for framing; stray prints go to stderr."""
    out = sys.stdout.buffer
    sys.stdout = sys.stderr
    return out


def _binary_stdio() -> None:
    if sys.platform == "win32":
        import msvcrt

        # Explicit fds: sys.stdout may already point at stderr (see claim_stdout).
        msvcrt.setmode(0, os.O_BINARY)
        msvcrt.setmode(1, os.O_BINARY)


async def serve(stdin: BinaryIO, stdout: BinaryIO,
                make_ctx: Callable[[Callable[[dict], None]], app.Ctx]) -> None:
    """Read requests from stdin until EOF; each runs as its own task. Writes are serialized."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    write_lock = threading.Lock()

    def write(msg: dict) -> None:
        data = encode(msg)
        with write_lock:
            stdout.write(data)
            stdout.flush()

    def emit(event: dict) -> None:
        try:
            write(event)
        except Exception:
            app.log.exception("emit failed")

    def reader() -> None:
        try:
            while (msg := read_message(stdin)) is not None:
                loop.call_soon_threadsafe(queue.put_nowait, msg)
        except Exception:
            app.log.exception("reader failed")
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=reader, daemon=True).start()
    ctx = make_ctx(emit)
    tasks: set[asyncio.Task] = set()

    async def run(msg: dict) -> None:
        reply = await app.dispatch(ctx, msg)
        try:
            write(reply)
        except ValueError as e:  # reply too large for the channel
            write({"id": msg.get("id"), "ok": False, "error": str(e), "code": "internal"})

    while (msg := await queue.get()) is not None:
        task = asyncio.create_task(run(msg))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


def main() -> None:
    _binary_stdio()
    stdout = claim_stdout()
    data = config.data_dir()
    data.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=data / "helper.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    conn = db.connect(data / "jobs.db")
    runner = claude.SdkRunner(config.home())

    def make_ctx(emit: Callable[[dict], None]) -> app.Ctx:
        return app.Ctx(runner=runner, conn=conn, emit=emit, home=config.home())

    async def run() -> None:
        try:
            await serve(sys.stdin.buffer, stdout, make_ctx)
        finally:
            await runner.close()

    try:
        asyncio.run(run())
    finally:
        conn.close()
