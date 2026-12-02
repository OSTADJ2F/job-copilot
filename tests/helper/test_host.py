import io
import sys

import pytest

import jobflow
from jobflow.helper import app, host


def test_encode_read_round_trip():
    msg = {"id": 1, "type": "ping", "text": "é"}
    assert host.read_message(io.BytesIO(host.encode(msg))) == msg


def test_read_message_eof_returns_none():
    assert host.read_message(io.BytesIO(b"")) is None


def test_encode_rejects_over_1mb():
    with pytest.raises(ValueError):
        host.encode({"x": "a" * 1_000_001})


async def test_dispatch_unknown_type_is_bad_request(ctx):
    r = await app.dispatch(ctx, {"id": 7, "type": "nope"})
    assert r == {"id": 7, "ok": False, "error": "unknown message type: nope", "code": "bad_request"}


def test_claim_stdout_redirects_prints(capfd):
    saved = sys.stdout
    try:
        out = host.claim_stdout()
        print("stray")
        assert "stray" not in capfd.readouterr().out and hasattr(out, "write")
    finally:
        sys.stdout = saved


async def test_dispatch_handler_exception_is_internal_and_loop_survives(ctx):
    @app.handler("boom")
    async def boom(ctx, msg):
        raise RuntimeError("x")

    assert (await app.dispatch(ctx, {"id": 1, "type": "boom"}))["code"] == "internal"
    assert (await app.dispatch(ctx, {"id": 2, "type": "ping"}))["ok"] is True


def test_helper_process_answers_over_stdio(tmp_path):
    import os
    import subprocess

    env = {**os.environ, "JOBFLOW_HOME": str(tmp_path)}
    stdin = host.encode({"id": 1, "type": "ping"}) + host.encode({"id": 2, "type": "nope"})
    p = subprocess.run([sys.executable, "-m", "jobflow.helper"], input=stdin, capture_output=True,
                       env=env, timeout=30)
    out = io.BytesIO(p.stdout)
    replies = {}
    while (m := host.read_message(out)) is not None:
        replies[m["id"]] = m
    assert replies[1] == {"id": 1, "ok": True, "result": {"version": jobflow.__version__}}
    assert replies[2]["code"] == "bad_request"
    assert (tmp_path / "data" / "helper.log").exists()


async def test_ping_returns_version(ctx):
    r = await app.dispatch(ctx, {"id": 3, "type": "ping"})
    assert r == {"id": 3, "ok": True, "result": {"version": jobflow.__version__}}
