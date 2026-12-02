"""Commands for the browser extension's helper: helper-selftest."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from . import config
from .cli import CommandError, args_for, command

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


def _resume_file() -> Path:
    """The résumé to map: profile `resumes.default` (relative to data/) when it is a .docx, else
    data/resumes/resume.docx. The template's default is a .pdf, which cannot be tailored."""
    default = "resumes/resume.docx"
    try:
        raw = config._read_yaml(config.data_dir() / "profile.yaml")
    except config.ConfigError:
        raw = None
    if isinstance(raw, dict):
        chosen = config.Profile(raw).get("resumes.default")
        if isinstance(chosen, str) and chosen.lower().endswith(".docx"):
            default = chosen
    return config.data_dir() / default


def _resume_map_args(p) -> None:
    p.add_argument("--set", dest="set_entry", metavar="ID=editable|locked",
                   help="change one entry by hand, without calling Claude")
    p.add_argument("--show", action="store_true", help="print the current map without calling Claude")
    p.add_argument("--rebuild", action="store_true",
                   help="ask Claude again even when the saved map is current (drops hand edits)")
    p.add_argument("--force-header", action="store_true",
                   help="with --set: unlock a header-like paragraph 2 (bold, year and paragraph 0-1 locks stay)")


def _listing(resume_map: dict) -> dict:
    blocks = resume_map["blocks"]
    editable = [{"id": i, "role": b["role"], "text": b["text"][:120]} for i, b in blocks.items() if b["editable"]]
    return {"editable": editable, "locked": len(blocks) - len(editable)}


async def _build_map(resume: Path) -> dict:
    from .helper import claude
    from .resume import resume_map
    runner = claude.SdkRunner(config.home())
    try:
        return await resume_map.build_map(runner, resume)
    finally:
        await runner.close()


@command("resume-map", "Classify the résumé's blocks once: which ones tailoring may edit (a live call)")
@args_for(_resume_map_args)
def cmd_resume_map(a) -> dict:
    import zipfile

    from docx.opc.exceptions import PackageNotFoundError

    from .helper import claude
    from .resume import resume_map
    resume = _resume_file()
    if not resume.exists():
        raise CommandError(f"résumé not found at {resume}")
    home = config.home()
    if a.set_entry and a.show:
        raise CommandError("--set and --show cannot be used together")
    if a.rebuild and (a.set_entry or a.show):
        raise CommandError("--rebuild cannot be used with --set or --show")
    if a.force_header and not a.set_entry:
        raise CommandError("--force-header only goes with --set")
    try:
        current = None if a.rebuild else resume_map.load_map(home)
    except resume_map.MapError as e:
        raise CommandError(str(e))
    if a.set_entry or a.show:
        if not resume_map.is_current(current, resume):
            raise CommandError("no current résumé map for this résumé; run jf resume-map first")
        if a.set_entry:
            block_id, _, value = a.set_entry.partition("=")
            if value not in ("editable", "locked"):
                raise CommandError("--set takes <id>=editable or <id>=locked")
            try:
                resume_map.set_editable(current, resume, block_id, value == "editable",
                                         force_header=a.force_header)
            except KeyError:
                raise CommandError(f"unknown block id: {block_id}")
            except ValueError as e:
                raise CommandError(str(e))
            resume_map.save_map(home, current)
        return _listing(current)
    if resume_map.is_current(current, resume):   # keep the user's hand edits; no Claude call
        return {**_listing(current), "reused": True}
    try:
        built = asyncio.run(_build_map(resume))
    except claude.UsageLimitError as e:
        raise CommandError(f"{e} (resets {e.reset_at or 'at an unknown time'})")
    except claude.ClaudeTaskError as e:
        raise CommandError(str(e))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, PackageNotFoundError) as e:
        raise CommandError(f"cannot read {resume}: {e}")
    resume_map.save_map(home, built)
    return {**_listing(built), "reused": False}
