import pytest

from jobflow import db
from jobflow.cli import main
from jobflow.helper.app import Ctx
from jobflow.helper.claude import FakeRunner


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
