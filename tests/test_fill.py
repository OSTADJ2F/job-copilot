import json
from pathlib import Path

import pytest
import yaml

from jobflow import config, db, fill
from jobflow.cli import main

FIX = Path(__file__).parent / "fixtures" / "forms"
FORM = (FIX / "test_form.html").read_text(encoding="utf-8")
THANKS = "<html><body><h1>Thank you for applying!</h1><p>Your application has been received.</p></body></html>"
URL = "https://apply.test/jobs/1"


FORM_FIELDS = [
    {"key": "first_name", "label": "First Name", "type": "text", "required": True, "selector": "#first_name"},
    {"key": "email", "label": "Email", "type": "text", "required": True, "selector": "#email"},
    {"key": "why", "label": "Why Acme?", "type": "textarea", "required": True, "selector": "#why"},
    {"key": "heard", "label": "How did you hear about us?", "type": "select", "selector": "#heard",
     "options": ["LinkedIn", "Company website"]},
    {"key": "spons", "label": "Will you require sponsorship?", "type": "radio", "selector": 'input[name="spons"]',
     "options": ["Yes", "No"]},
    {"key": "lang", "label": "Languages", "type": "checkbox", "selector": 'input[name="lang"]',
     "options": ["English", "Spanish"]},
    {"key": "relocate", "label": "Open to relocation?", "type": "combobox", "selector": "#relocate",
     "options": ["Yes", "No"]},
    {"key": "resume", "label": "Resume", "type": "file", "selector": "#resume"},
    {"key": "agree", "label": "I agree to the privacy policy", "type": "checkbox", "required": True,
     "selector": "#agree", "options": ["I agree to the privacy policy"]},
    {"key": "missing", "label": "Portfolio", "type": "text", "selector": "#portfolio"},
]


@pytest.fixture
def home(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBFLOW_HOME", str(tmp_path))
    main(["init"])
    d = tmp_path / "data"
    p = yaml.safe_load((d / "profile.yaml").read_text(encoding="utf-8"))
    p["identity"].update(first_name="Sam", last_name="Rivera", email="sam@example.test")
    p["links"]["portfolio"] = "https://x.test"
    p["availability"]["relocate"] = False
    (d / "profile.yaml").write_text(yaml.safe_dump(p), encoding="utf-8")
    (d / "resumes" / "resume.pdf").write_bytes(b"%PDF-1.4\n")
    conn = db.connect(d / "jobs.db")
    db.upsert_job(conn, db.Job(dedupe_key="acme|backend engineer|remote", company="Acme", title="Backend Engineer",
                               url=URL, apply_url=URL, location="Remote", status="approved"))
    from jobflow.commands import job_dir
    jd = job_dir(1, "Acme", "Backend Engineer")
    jd.mkdir(parents=True)
    (jd / "form.json").write_text(json.dumps(FORM_FIELDS), encoding="utf-8")
    answers = tmp_path / "answers_in.json"
    answers.write_text(json.dumps([
        {"q": "How did you hear about us?", "answer": "Company website", "scope": "company:acme"},
        {"q": "Will you require sponsorship?", "answer": "No", "scope": "job:1"},
        {"q": "Languages", "answer": "English"}]), encoding="utf-8")
    assert main(["answer", "add", "--from-json", str(answers), "--json"]) == 0
    drafts = tmp_path / "drafts.json"
    drafts.write_text(json.dumps({"why": "I like rockets."}), encoding="utf-8")
    assert main(["packet", "1", "--answers", str(drafts), "--json"]) == 0
    capsys.readouterr()
    yield tmp_path, conn
    conn.close()


@pytest.fixture
def context():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        ctx = b.new_context()

        def route(r):
            u = r.request.url
            if u.endswith("/thanks"):
                return r.fulfill(status=200, content_type="text/html", body=THANKS)
            if "/gone" in u:
                return r.fulfill(status=404, content_type="text/html", body="<h1>Job not found</h1>")
            return r.fulfill(status=200, content_type="text/html", body=FORM)
        ctx.route("https://apply.test/**", route)
        yield ctx
        b.close()


def submit(page):
    page.click("button[type=submit]")


def submitted(page):
    return json.loads(page.evaluate("sessionStorage.getItem('submitted')"))


def test_fill_puts_every_value_in_place_and_never_submits(home, context):
    _, conn = home
    seen = {}

    def on_ready(page):
        seen["before_submit_url"] = page.url
        submit(page)                      # the user's click, simulated
        page.wait_for_url("**/thanks")
        seen["data"] = submitted(page)
    res = fill.run_fill(conn, 1, context.new_page, on_ready=on_ready, timeout_s=10)
    assert seen["before_submit_url"] == URL
    d = seen["data"]
    assert (d["first_name"], d["email"], d["why"], d["heard"]) == ("Sam", "sam@example.test", "I like rockets.",
                                                                 "Company website")
    assert (d["spons"], d["lang"], d["relocate"], d["resume"]) == ("No", ["en"], "No", 1)
    assert d["agree"] is False                      # consent is left to the user
    assert res.status == "applied" and res.unfilled == ["I agree to the privacy policy", "Portfolio"]


def test_applied_job_is_logged_with_confirmation(home, context):
    tmp, conn = home
    fill.run_fill(conn, 1, context.new_page, on_ready=submit, timeout_s=10)
    job = db.get_job(conn, 1)
    app = db.get_application(conn, 1)
    assert job["status"] == "applied"
    assert (tmp / app["confirmation_path"]).exists()
    bank = config.load_answers(config.data_dir() / "answers.yaml")
    assert [(a.q, a.scope) for a in bank if a.source == "model-approved"] == [("why acme", "company:acme")]


def test_closing_the_tab_leaves_job_prepared(home, context):
    _, conn = home
    res = fill.run_fill(conn, 1, context.new_page, on_ready=lambda page: page.close(), timeout_s=10)
    assert res.status == "abandoned"
    assert db.get_job(conn, 1)["status"] == "prepared"
    app = db.get_application(conn, 1)
    assert app is None or app["applied_at"] is None


def test_page_text_thank_you_before_submit_is_not_confirmation(home, context):
    _, conn = home
    res = fill.run_fill(conn, 1, context.new_page, on_ready=None, timeout_s=2)
    assert res.status == "timeout" and db.get_job(conn, 1)["status"] == "prepared"


def test_posting_gone_marks_closed(home, context):
    _, conn = home
    db.update_job(conn, 1, apply_url="https://apply.test/gone/1")
    res = fill.run_fill(conn, 1, context.new_page, timeout_s=5)
    assert res.status == "closed" and db.get_job(conn, 1)["status"] == "closed"


def test_already_applied_twin_is_refused(home, context):
    _, conn = home
    db.upsert_job(conn, db.Job(dedupe_key="acme|backend engineer|new york", company="Acme Inc",
                               title="Sr. Backend Engineer", url="https://other.test/9", status="applied"))
    db.update_job(conn, 2, title="Backend Engineer")
    res = fill.run_fill(conn, 1, context.new_page, timeout_s=5)
    assert res.status == "duplicate" and "#2" in res.message


def test_no_packet_is_an_error(home, context):
    tmp, conn = home
    db.upsert_job(conn, db.Job(dedupe_key="x", company="Beta", title="Analyst", url="https://apply.test/2",
                               status="approved"))
    assert db.get_job(conn, 2)["status"] == "approved"
    res = fill.run_fill(conn, 2, context.new_page, timeout_s=5)
    assert res.status == "error" and "job-prepare" in res.message


def test_fill_command_queue_uses_browser_and_reports(home, context, monkeypatch, capsys):
    from jobflow import apply_cmds
    from contextlib import contextmanager

    @contextmanager
    def session():
        yield context
    monkeypatch.setattr(apply_cmds, "browser_session", session)
    capsys.readouterr()
    code = main(["fill", "--queue", "--timeout", "1", "--json"])
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and [(r["id"], r["status"]) for r in out["results"]] == [(1, "timeout")]


def _scan_to_packet(context, html, url, values):
    """Scan a recorded page the way `jf form` does, then build packet fields from `values` by label."""
    from jobflow.forms.scan import scan_page
    context.route(url, lambda r: r.fulfill(status=200, content_type="text/html", body=html))
    page = context.new_page()
    page.goto(url)
    fields = scan_page(page)
    page.close()
    rows = []
    for f in fields:
        v = next((val for lab, val in values.items() if f.label.startswith(lab)), None)
        rows.append(f.to_dict() | {"value": v, "kind": "factual", "source": "profile", "review": False})
    return {"fields": rows}


def test_lever_form_round_trip(context):
    from jobflow import fill
    html = (FIX / "lever_apply.html").read_text(encoding="utf-8")
    url = "https://jobs.lever.test/acme/1/apply"
    pk = _scan_to_packet(context, html, url, {"Full name": "Sam Rivera", "Email": "sam@example.test",
                                              "Will you now or in the future require sponsorship": "No",
                                              "Please tell us how you heard": "BuiltIn",
                                              "Language Skill(s)": ["English (ENG)"]})
    page = context.new_page()
    page.goto(url)
    left = fill.fill_packet(page, pk)
    assert all(not f["value"] for f in pk["fields"] if f["label"] in left)   # only blanks are left
    assert page.input_value('input[name="name"]') == "Sam Rivera"
    spons = next(f for f in pk["fields"] if f["label"].startswith("Will you now or in the future"))
    assert page.locator(spons["selector"] + ":checked").evaluate("e => e.value") == "No"
    heard = next(f for f in pk["fields"] if f["label"].startswith("Please tell us how you heard"))
    assert page.locator(heard["selector"]).evaluate("e => e.options[e.selectedIndex].text") == "BuiltIn"


def test_ashby_form_round_trip(context):
    from jobflow import fill
    html = (FIX / "ashby_apply.html").read_text(encoding="utf-8")
    url = "https://jobs.ashby.test/ramp/1/application"
    pk = _scan_to_packet(context, html, url, {"Legal Name": "Sam Rivera", "Email": "sam@example.test",
                                              "LinkedIn Profile": "https://linkedin.com/in/sam",
                                              "Do you have a minimum of 7 years": True})
    page = context.new_page()
    page.goto(url)
    left = fill.fill_packet(page, pk)
    assert all(not f["value"] for f in pk["fields"] if f["label"] in left)
    assert page.input_value("#_systemfield_name") == "Sam Rivera"
    yes = next(f for f in pk["fields"] if f["label"].startswith("Do you have a minimum of 7 years"))
    assert page.locator(yes["selector"]).is_checked()


def test_search_combobox_types_then_picks(context):
    from jobflow import fill
    html = """<label for="loc">Location</label><input id="loc" role="combobox" aria-controls="lb">
      <ul id="lb" role="listbox"></ul><script>
      const i = document.getElementById('loc'), lb = document.getElementById('lb');
      i.addEventListener('input', () => { lb.innerHTML = '';
        ['Chicago, IL, USA', 'Chico, CA, USA'].filter(c => c.toLowerCase().startsWith(i.value.toLowerCase()))
          .forEach(c => { const li = document.createElement('li'); li.setAttribute('role', 'option'); li.textContent = c;
            li.onclick = () => { i.value = c; lb.innerHTML = ''; }; lb.appendChild(li); }); });</script>"""
    context.route("https://search.test/", lambda r: r.fulfill(status=200, content_type="text/html", body=html))
    page = context.new_page()
    page.goto("https://search.test/")
    pk = {"fields": [{"key": "loc", "label": "Location", "type": "combobox", "options": [], "selector": "#loc",
                      "value": "Chicago, IL, USA", "kind": "factual", "review": False}]}
    assert fill.fill_packet(page, pk) == []
    assert page.input_value("#loc") == "Chicago, IL, USA"


def test_bad_selector_falls_back_to_label(context):
    from jobflow import fill
    context.route("https://sel.test/", lambda r: r.fulfill(status=200, content_type="text/html",
                                                           body='<label for="n">Nickname</label><input id="n">'))
    page = context.new_page()
    page.goto("https://sel.test/")
    pk = {"fields": [{"key": "n", "label": "Nickname", "type": "text", "options": [], "selector": "#bad[]",
                      "value": "Sam", "kind": "factual", "review": False}]}
    assert fill.fill_packet(page, pk) == []
    assert page.input_value("#n") == "Sam"


def test_greenhouse_jobs_open_greenhouse_hosted_form():
    from jobflow import fill
    job = {"ats": "greenhouse", "ats_job_id": "7532733", "source": "greenhouse:stripe",
           "url": "https://stripe.com/jobs/listing/x/7532733", "apply_url": "https://stripe.com/jobs/listing/x/7532733"}
    assert fill.apply_url_for(job) == "https://job-boards.greenhouse.io/embed/job_app?for=stripe&token=7532733"
    other = {"ats": "lever", "ats_job_id": "a", "source": "lever:x", "url": "https://jobs.lever.co/x/a",
             "apply_url": "https://jobs.lever.co/x/a/apply"}
    assert fill.apply_url_for(other) == "https://jobs.lever.co/x/a/apply"


def test_missing_selector_target_does_not_fill_a_lookalike_field(context):
    from jobflow import fill
    context.route("https://look.test/", lambda r: r.fulfill(status=200, content_type="text/html",
                                                            body='<label for="nl">Email</label><input id="nl">'))
    page = context.new_page()
    page.goto("https://look.test/")
    pk = {"fields": [{"key": "email", "label": "Email", "type": "text", "options": [], "selector": "#email",
                      "value": "sam@example.test", "kind": "factual", "review": False}]}
    assert fill.fill_packet(page, pk) == ["Email"]
    assert page.input_value("#nl") == ""


def test_value_cleared_by_page_counts_as_unfilled(context):
    from jobflow import fill
    html = '<label for="loc">Current location</label><input id="loc" onblur="this.value=\'\'">'
    context.route("https://clear.test/", lambda r: r.fulfill(status=200, content_type="text/html", body=html))
    page = context.new_page()
    page.goto("https://clear.test/")
    pk = {"fields": [{"key": "loc", "label": "Current location", "type": "text", "options": [], "selector": "#loc",
                      "value": "Chicago", "kind": "factual", "review": False}]}
    assert fill.fill_packet(page, pk) == ["Current location"]



# ---- Phase 3 review: refills, missing forms, false confirmations, tampering --------------------

def test_refill_of_applied_job_is_refused(home, context):
    _, conn = home
    fill.run_fill(conn, 1, context.new_page, on_ready=submit, timeout_s=10)
    res = fill.run_fill(conn, 1, context.new_page, timeout_s=5)
    assert res.status == "duplicate" and "applied" in res.message


def test_page_without_the_form_is_reported_quickly(home, context):
    _, conn = home
    context.route("https://apply.test/board", lambda r: r.fulfill(status=200, content_type="text/html",
                                                                  body="<h1>All open roles</h1>"))
    db.update_job(conn, 1, apply_url="https://apply.test/board")
    res = fill.run_fill(conn, 1, context.new_page, timeout_s=30)
    assert res.status == "no_form" and db.get_job(conn, 1)["status"] == "prepared"


def test_clicking_away_to_success_stories_is_not_applied(home, context):
    _, conn = home
    context.route("https://apply.test/careers/success-stories", lambda r: r.fulfill(
        status=200, content_type="text/html", body="<h1>Success stories</h1>"))
    res = fill.run_fill(conn, 1, context.new_page,
                        on_ready=lambda page: page.goto("https://apply.test/careers/success-stories"), timeout_s=3)
    assert res.status == "timeout" and db.get_job(conn, 1)["status"] == "prepared"


def test_agency_notice_does_not_close_a_live_job(home, context):
    _, conn = home
    body = FORM.replace("<h1>", "<p>We are no longer accepting agency submissions.</p><h1>")
    context.route("https://apply.test/agency", lambda r: r.fulfill(status=200, content_type="text/html", body=body))
    db.update_job(conn, 1, apply_url="https://apply.test/agency")
    res = fill.run_fill(conn, 1, context.new_page, timeout_s=2)
    assert res.status == "timeout" and db.get_job(conn, 1)["status"] == "prepared"


def test_packet_edited_by_hand_is_refused(home, context):
    tmp, conn = home
    from jobflow.commands import job_dir
    p = job_dir(1, "Acme", "Backend Engineer") / "packet.json"
    pk = json.loads(p.read_text(encoding="utf-8"))
    for f in pk["fields"]:
        if f["key"] == "spons":
            f["value"] = "Yes"
    p.write_text(json.dumps(pk), encoding="utf-8")
    res = fill.run_fill(conn, 1, context.new_page, timeout_s=5)
    assert res.status == "error" and "changed outside" in res.message
