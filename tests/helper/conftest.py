from dataclasses import dataclass

import pytest
import yaml

from jobflow import commands, db
from jobflow.cli import main
from jobflow.helper.app import Ctx
from jobflow.helper.claude import FakeRunner
from tests.resume.conftest import make_resume_docx


@pytest.fixture
def events():
    return []


@pytest.fixture
def ctx(tmp_path, monkeypatch, events):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    conn = db.connect(tmp_path / "data" / "jobs.db")
    yield Ctx(runner=FakeRunner({}), conn=conn, emit=events.append, home=tmp_path)
    conn.close()


@dataclass
class JobCtx(Ctx):
    """A Ctx whose home holds one `applying` job, with this id."""
    job_id: int = 0


@pytest.fixture
def ctx_job(ctx):
    """An initialised home with a minimal profile, the master résumé, and one `applying` job with a jd.md."""
    data = ctx.home / "data"
    profile = yaml.safe_load((data / "profile.yaml").read_text(encoding="utf-8"))
    profile["identity"].update(first_name="Sam", last_name="Rivera", email="sam@example.test")
    (data / "profile.yaml").write_text(yaml.safe_dump(profile, sort_keys=False, allow_unicode=True),
                                       encoding="utf-8")
    make_resume_docx(data / "resumes" / "resume.docx")
    job_id, _ = db.upsert_job(ctx.conn, db.Job(
        dedupe_key="url:jobs.example.test/acme/1", company="Acme", title="Backend Developer",
        source="extension", location="Toronto, ON", url="https://jobs.example.test/acme/1",
        apply_url="https://jobs.example.test/acme/1", status="applying"))
    commands.save_description(ctx.conn, job_id,
                              "Acme is hiring a backend developer in Toronto. Python and PostgreSQL required.")
    return JobCtx(**vars(ctx), job_id=job_id)
