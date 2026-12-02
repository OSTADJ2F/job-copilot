import json
import sqlite3

import pytest
import yaml

from jobflow import config, db
from jobflow.helper import store


@pytest.mark.parametrize("url,key", [
    ("https://www.linkedin.com/jobs/view/4012345678/?trk=x", "linkedin:4012345678"),
    ("https://www.linkedin.com/jobs/search/?currentJobId=4012345678&keywords=dev", "linkedin:4012345678"),
    ("https://ca.indeed.com/viewjob?jk=abc123&from=serp", "indeed:abc123"),
    ("https://ca.indeed.com/jobs?q=dev&vjk=def456", "indeed:def456"),
    ("https://www.glassdoor.ca/job-listing/x-JV_IC1.htm?jl=1009&src=GD", "glassdoor:1009"),
    ("https://boards.greenhouse.io/acme/jobs/123?gh_src=abc", "url:boards.greenhouse.io/acme/jobs/123"),
])
def test_digest_key(url, key):
    assert store.digest_key(url) == key


def test_migrate_is_idempotent_and_keeps_rows(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE jobs(id INTEGER PRIMARY KEY, dedupe_key TEXT UNIQUE NOT NULL, source TEXT, ats TEXT,
          ats_job_id TEXT, company TEXT NOT NULL, title TEXT NOT NULL, location TEXT, remote TEXT,
          salary_min INTEGER, salary_max INTEGER, url TEXT, apply_url TEXT, posted_at TEXT, first_seen TEXT,
          last_seen TEXT, jd_path TEXT, prescore INTEGER, score INTEGER, verdict TEXT, why TEXT, flags TEXT,
          status TEXT NOT NULL DEFAULT 'new', status_reason TEXT);
        CREATE TABLE applications(job_id INTEGER PRIMARY KEY, applied_at TEXT, resume_variant TEXT,
          packet_path TEXT, confirmation_path TEXT, follow_up_on TEXT, outcome TEXT);
        INSERT INTO jobs(dedupe_key, company, title) VALUES('k', 'Acme', 'Dev');
    """)
    old.commit()
    old.close()
    for _ in range(2):
        conn = db.connect(path)
        db.migrate(conn)
    cols = lambda t: {r["name"] for r in conn.execute(f"PRAGMA table_info({t})")}
    assert {"digest", "board_job_id"} <= cols("jobs")
    assert "cover_letter_path" in cols("applications")
    assert {"key", "url", "digest", "posting", "created"} == cols("digests")
    assert conn.execute("SELECT company FROM jobs WHERE dedupe_key='k'").fetchone()["company"] == "Acme"
    conn.close()


def test_saved_to_applying_to_applied(ctx):
    store.put_digest(ctx.conn, "linkedin:1", "https://x/1", {"title": "T", "company": "C"}, "post")
    jid = store.ensure_job(ctx.conn, "linkedin:1", "saved")
    row = db.get_job(ctx.conn, jid)
    assert (row["title"], row["company"]) == ("T", "C")
    db.set_status(ctx.conn, jid, "applying")
    db.set_status(ctx.conn, jid, "applied")
    assert db.get_job(ctx.conn, jid)["status"] == "applied"
    store.put_digest(ctx.conn, "linkedin:2", "https://x/2", {"title": "T", "company": "C"}, "post")
    j2 = store.ensure_job(ctx.conn, "linkedin:2", "applying")
    with pytest.raises(db.TransitionError):
        db.set_status(ctx.conn, j2, "interview")
    assert {"saved", "applying"} <= db.PRE_APPLY


def test_ensure_job_creates_once_and_moves_saved_to_applying(ctx):
    digest = {"title": "Backend Dev", "company": "Acme", "location": "Remote", "x": 1}
    store.put_digest(ctx.conn, "linkedin:99", "https://www.linkedin.com/jobs/view/99", digest, "Full posting")
    got = store.get_digest(ctx.conn, "linkedin:99")
    assert got == {"digest": digest, "posting": "Full posting", "url": "https://www.linkedin.com/jobs/view/99"}

    jid = store.ensure_job(ctx.conn, "linkedin:99", "saved")
    row = db.get_job(ctx.conn, jid)
    assert (row["status"], row["source"], row["dedupe_key"], row["board_job_id"]) == \
        ("saved", "extension", "linkedin:99", "99")
    assert (row["title"], row["company"], row["location"]) == ("Backend Dev", "Acme", "Remote")
    assert row["url"] == row["apply_url"] == "https://www.linkedin.com/jobs/view/99"
    assert json.loads(row["digest"]) == digest
    folder = store.job_folder(ctx.conn, jid)
    assert (folder / "jd.md").read_text(encoding="utf-8") == "Full posting"
    assert json.loads((folder / "digest.json").read_text(encoding="utf-8")) == digest

    assert store.ensure_job(ctx.conn, "linkedin:99", "saved") == jid
    assert store.ensure_job(ctx.conn, "linkedin:99", "applying") == jid
    assert db.get_job(ctx.conn, jid)["status"] == "applying"
    assert store.ensure_job(ctx.conn, "linkedin:99", "saved") == jid
    assert db.get_job(ctx.conn, jid)["status"] == "applying"
    assert ctx.conn.execute("SELECT count(*) c FROM jobs").fetchone()["c"] == 1


def _put(ctx, key="linkedin:7"):
    store.put_digest(ctx.conn, key, "https://x/7", {"title": "T", "company": "C"}, "body")
    return key


def test_ensure_job_repairs_partial_job(ctx):
    key = _put(ctx)
    jid, _ = db.upsert_job(ctx.conn, db.Job(dedupe_key=key, company="C", title="T", status="saved"))
    assert not db.get_job(ctx.conn, jid)["digest"]
    assert store.ensure_job(ctx.conn, key, "saved") == jid
    row = db.get_job(ctx.conn, jid)
    assert json.loads(row["digest"]) == {"title": "T", "company": "C"}
    assert row["board_job_id"] == "7" and row["jd_path"]
    folder = store.job_folder(ctx.conn, jid)
    assert (folder / "jd.md").read_text(encoding="utf-8") == "body"
    assert (folder / "digest.json").exists()


def test_ensure_job_applying_resumes_skipped(ctx):
    key = _put(ctx)
    jid = store.ensure_job(ctx.conn, key, "saved")
    db.set_status(ctx.conn, jid, "skipped", "not now")
    assert store.ensure_job(ctx.conn, key, "saved") == jid
    assert db.get_job(ctx.conn, jid)["status"] == "skipped"
    assert store.ensure_job(ctx.conn, key, "applying") == jid
    assert db.get_job(ctx.conn, jid)["status"] == "applying"
    assert [e["to_status"] for e in db.events_for(ctx.conn, jid)][-3:] == ["skipped", "saved", "applying"]


def test_ensure_job_applying_leaves_closed_unchanged(ctx):
    key = _put(ctx)
    jid = store.ensure_job(ctx.conn, key, "saved")
    db.set_status(ctx.conn, jid, "closed")
    assert store.ensure_job(ctx.conn, key, "applying") == jid
    assert db.get_job(ctx.conn, jid)["status"] == "closed"


def test_ensure_job_without_digest_raises_keyerror(ctx):
    with pytest.raises(KeyError):
        store.ensure_job(ctx.conn, "linkedin:404", "saved")


def test_ensure_job_unknown_fields_and_url_key(ctx):
    store.put_digest(ctx.conn, "url:a.com/j", "https://a.com/j", {}, "p")
    row = db.get_job(ctx.conn, store.ensure_job(ctx.conn, "url:a.com/j", "applying"))
    assert (row["title"], row["company"], row["board_job_id"], row["status"]) == \
        ("Unknown", "Unknown", None, "applying")


def test_inferred_answer_source_loads(tmp_path):
    p = tmp_path / "answers.yaml"
    p.write_text(yaml.safe_dump([{"q": "Years of Python?", "answer": "5", "kind": "factual",
                                      "source": "inferred"}]), encoding="utf-8")
    assert [a.source for a in config.load_answers(p)] == ["inferred"]
