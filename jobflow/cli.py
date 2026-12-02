"""`py -m jobflow <command>`: every repeatable step of the workflow."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import config

TEMPLATES = Path(__file__).parent / "templates"
DATA_FILES = ("profile.yaml", "preferences.yaml", "answers.yaml", "companies.yaml")


class CommandError(Exception):
    """Expected failure: printed as {"error": ...}, exit code 1."""


def emit(result, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str))
    elif isinstance(result, str):
        print(result)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))


def cmd_init(args) -> dict:
    d = config.data_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "resumes").mkdir(exist_ok=True)
    (config.home() / "applications").mkdir(exist_ok=True)
    created = []
    for name in DATA_FILES:
        if not (d / name).exists():
            shutil.copyfile(TEMPLATES / name, d / name)
            created.append(name)
    for hook in INIT_HOOKS:
        hook(created)
    return {"data_dir": str(d), "created": created}


# Later modules register extra setup here (e.g. creating the database).
INIT_HOOKS: list = []

COMMANDS: dict = {}


def command(name: str, help: str):
    """Register a subcommand. `setup(parser)` adds its arguments; the handler returns a result."""
    def deco(fn):
        COMMANDS[name] = (fn, help, getattr(fn, "_setup", None))
        return fn
    return deco


def args_for(setup):
    def deco(fn):
        fn._setup = setup
        return fn
    return deco


command("init", "Create data/ from templates")(cmd_init)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jobflow")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, (fn, help_, setup) in COMMANDS.items():
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--json", action="store_true", help="compact JSON output")
        if setup:
            setup(sp)
        sp.set_defaults(_fn=fn)
    return p


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):   # Windows pipes default to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    _load_commands()
    args = build_parser().parse_args(argv)
    try:
        result = args._fn(args)
        code = result.pop("_exit", 0) if isinstance(result, dict) else 0
        emit(result, args.json)
        return code
    except (CommandError, config.ConfigError) as e:
        emit({"error": str(e)}, True)
        return 1


def _load_commands() -> None:
    """Import modules that register commands. Kept lazy so `init` works with no DB."""
    import importlib
    for mod in ("jobflow.commands", "jobflow.apply_cmds", "jobflow.helper_cmds"):
        try:
            importlib.import_module(mod)
        except ModuleNotFoundError as e:
            if e.name != mod:
                raise


if __name__ == "__main__":
    sys.exit(main())
