import json

import pytest
import yaml
from docx import Document
from docx.enum.style import WD_STYLE_TYPE

from jobflow.cli import main
from jobflow.helper import claude
from jobflow.helper.claude import ClaudeTaskError, FakeRunner
from jobflow.resume.blocks import extract_blocks, file_sha256
from jobflow.resume.resume_map import MAP_SCHEMA, build_map, is_current, load_map, save_map
from tests.resume.conftest import make_resume_docx

BULLETS = ["p5.r0-0", "p6.r0-0", "p7.r0-0", "p9.r0-0", "p10.r0-0"]


def everything_editable(docx, role="bullet"):
    return {"blocks": [{"id": b.id, "editable": True, "role": role} for b in extract_blocks(docx)]}


def runner_for(reply, validate=True):
    return FakeRunner({"resume_map": [reply]}, validate=validate)


async def test_bold_and_year_blocks_forced_locked(docx):
    built = await build_map(runner_for(everything_editable(docx)), docx)
    blocks = built["blocks"]
    assert blocks["p0.r0-0"]["editable"] is False           # bold name
    assert blocks["p1.r0-2"]["editable"] is False           # contact line
    assert blocks["p2.r0-0"]["editable"] is False           # paragraph 2, whatever Claude says
    assert blocks["p3.r0-0"]["editable"] is False           # bold employer
    assert blocks["p4.r0-0"]["editable"] is False           # dates: a year
    assert blocks["p8.r0-0"]["editable"] is False           # bold project heading
    assert blocks["p11.r0-0"]["editable"] is False          # bold label
    assert [i for i, b in blocks.items() if b["editable"]] == BULLETS + ["p11.r1-1", "p12.r1-1"]
    assert blocks["p4.r0-0"]["role"] == "locked"
    assert blocks["p5.r0-0"]["text"].startswith("Built a payments API")


async def test_bold_from_a_character_style_is_locked(tmp_path):
    path = make_resume_docx(tmp_path / "r.docx")
    doc = Document(str(path))
    strong = doc.styles.add_style("Loud", WD_STYLE_TYPE.CHARACTER)
    strong.font.bold = True
    doc.add_paragraph().add_run("Led a team of four engineers.").style = strong
    doc.save(path)
    last = extract_blocks(path)[-1]
    assert "bold" not in last.fmt
    built = await build_map(runner_for(everything_editable(path)), path)
    assert built["blocks"][last.id]["editable"] is False


async def test_claude_cannot_make_a_locked_role_editable_and_gaps_are_locked(docx):
    reply = {"blocks": [{"id": "p5.r0-0", "editable": True, "role": "locked"},
                        {"id": "p6.r0-0", "editable": True, "role": "bullet"},
                        {"id": "p99.r0-0", "editable": True, "role": "bullet"},      # not a block: dropped
                        {"id": "p7.r0-0", "editable": True, "role": "headline"}]}    # unknown role
    built = await build_map(runner_for(reply, validate=False), docx)
    assert set(built["blocks"]) == {b.id for b in extract_blocks(docx)}
    editable = [i for i, b in built["blocks"].items() if b["editable"]]
    assert editable == ["p6.r0-0"]
    assert built["blocks"]["p9.r0-0"] == {"editable": False, "role": "locked", "text": "Wrote the ledger core in Go."}


async def test_prompt_wraps_blocks_as_data_and_schema_is_passed(docx):
    runner = runner_for(everything_editable(docx))
    await build_map(runner, docx)
    task, prompt, schema = runner.calls[0]
    assert task == "resume_map" and schema is MAP_SCHEMA
    assert '<data name="resume_blocks">' in prompt and '"id": "p5.r0-0"' in prompt


async def test_map_records_sha_and_is_current(docx, tmp_path):
    built = await build_map(runner_for(everything_editable(docx)), docx)
    assert load_map(tmp_path) is None
    save_map(tmp_path, built)
    assert load_map(tmp_path) == built
    assert not list((tmp_path / "data").glob(".*tmp"))
    assert is_current(load_map(tmp_path), docx)
    doc = Document(str(docx))
    doc.add_paragraph("One more line.")
    doc.save(docx)
    assert not is_current(load_map(tmp_path), docx)
    assert not is_current(None, docx)


class CloseableRunner(FakeRunner):
    closed = False

    async def close(self):
        self.closed = True


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    return tmp_path


@pytest.fixture
def resume(home):
    return make_resume_docx(home / "data" / "resumes" / "resume.docx")


@pytest.fixture
def fake(monkeypatch, resume):
    runners = []

    def make(_home, **kw):
        runners.append(CloseableRunner({"resume_map": [everything_editable(resume)]}, validate=True))
        return runners[-1]

    monkeypatch.setattr(claude, "SdkRunner", make)
    return runners


def run(capsys, *args):
    capsys.readouterr()
    code = main(["resume-map", *args, "--json"])
    return code, json.loads(capsys.readouterr().out)


def test_cli_builds_writes_and_lists_editable(home, resume, fake, capsys):
    code, out = run(capsys)
    assert code == 0
    assert [e["id"] for e in out["editable"]] == BULLETS + ["p11.r1-1", "p12.r1-1"]
    assert out["editable"][0] == {"id": "p5.r0-0", "role": "bullet",
                                  "text": "Built a payments API serving two million requests a day."}
    assert out["locked"] == 8
    assert fake[0].closed
    saved = yaml.safe_load((home / "data" / "resume-map.yaml").read_text(encoding="utf-8"))
    assert saved["sha256"] and saved["blocks"]["p5.r0-0"]["editable"] is True


def test_cli_truncates_text_to_120(home, resume, fake, capsys):
    doc = Document(str(resume))
    doc.add_paragraph("x" * 300)
    doc.save(resume)
    fake.clear()
    code, out = run(capsys)
    assert code == 0
    assert all(len(e["text"]) <= 120 for e in out["editable"])


def test_cli_set_overrides_entry(home, resume, fake, capsys):
    run(capsys)
    code, out = run(capsys, "--set", "p5.r0-0=locked")
    assert code == 0 and "p5.r0-0" not in [e["id"] for e in out["editable"]] and out["locked"] == 9
    assert fake and len(fake) == 1                      # no second Claude call
    code, out = run(capsys, "--set", "p5.r0-0=editable")
    assert code == 0 and "p5.r0-0" in [e["id"] for e in out["editable"]]
    assert load_map(home)["blocks"]["p5.r0-0"]["role"] == "bullet"


def test_cli_set_refuses_forced_lock_and_unknown_id(home, resume, fake, capsys):
    run(capsys)
    code, out = run(capsys, "--set", "p3.r0-0=editable")
    assert code != 0 and "bold" in out["error"]
    code, out = run(capsys, "--set", "p4.r0-0=editable")
    assert code != 0 and "year" in out["error"]
    code, out = run(capsys, "--set", "p2.r0-0=editable")
    assert code != 0 and "contact" in out["error"]
    assert load_map(home)["blocks"]["p3.r0-0"]["editable"] is False
    code, out = run(capsys, "--set", "p77.r0-0=editable")
    assert code != 0 and "unknown block id" in out["error"]
    code, out = run(capsys, "--set", "p5.r0-0=maybe")
    assert code != 0


def test_cli_set_and_show_need_a_current_map(home, resume, fake, capsys):
    code, out = run(capsys, "--set", "p5.r0-0=locked")
    assert code != 0 and "resume-map" in out["error"]
    code, out = run(capsys, "--show")
    assert code != 0
    run(capsys)
    code, out = run(capsys, "--show")
    assert code == 0 and len(out["editable"]) == 7 and len(fake) == 1
    doc = Document(str(resume))
    doc.add_paragraph("Changed.")
    doc.save(resume)
    code, out = run(capsys, "--show")
    assert code != 0                                    # the map is for an older file


def test_cli_missing_resume_names_the_path(home, capsys):
    code, out = run(capsys)
    assert code != 0 and "resumes" in out["error"] and "resume.docx" in out["error"]


def test_cli_uses_profile_default_resume(home, monkeypatch, capsys):
    mine = make_resume_docx(home / "data" / "resumes" / "mine.docx")
    profile = yaml.safe_load((home / "data" / "profile.yaml").read_text(encoding="utf-8"))
    profile["resumes"] = {"default": "resumes/mine.docx"}
    (home / "data" / "profile.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
    monkeypatch.setattr(claude, "SdkRunner",
                        lambda _h, **kw: CloseableRunner({"resume_map": [everything_editable(mine)]}))
    code, out = run(capsys)
    assert code == 0 and out["locked"] == 8
    assert load_map(home)["sha256"] == file_sha256(mine)


def test_cli_reports_a_claude_failure(home, resume, monkeypatch, capsys):
    monkeypatch.setattr(claude, "SdkRunner",
                        lambda _h, **kw: CloseableRunner({"resume_map": [ClaudeTaskError("nope")]}))
    code, out = run(capsys)
    assert code != 0 and "nope" in out["error"]
    assert load_map(home) is None
