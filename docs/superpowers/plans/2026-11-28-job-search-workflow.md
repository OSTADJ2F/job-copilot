# Job Search Workflow: Design and Build Plan

> **For agentic workers:** build this phase by phase with superpowers:executing-plans or superpowers:subagent-driven-development. Every task is built test-first. Checkboxes (`- [ ]`) track progress.

**Goal:** A Claude Code workspace that finds job postings, ranks them, pre-fills applications, and tracks everything, with a human spending about a minute per application.

**Architecture:** A small Python package (`jobflow`) does every repeatable step: fetching, deduping, filtering, storing, form filling, exporting. Claude Code skills are short fixed checklists that call it. The model is used only for judgment: scoring fit and drafting answers to questions it has not seen before.

**Tech stack:** Python 3.14 (installed), SQLite (stdlib), `httpx`, `PyYAML`, `playwright` driving installed Chrome, `pytest`. Claude Code project skills, one Haiku subagent, one scheduled task.

**Spec:** this document. Sections 1 to 8 are the design; section 9 is the build plan.

---

## 1. Intent

Applying to jobs is mostly repeated clerical work: checking the same boards, re-typing the same details, losing track of what was sent. The tool removes that work and leaves two decisions with you: which jobs are worth it, and whether a filled form is right before it is sent.

**Goals**

1. Reliable search: the same command gives a deduplicated, ranked shortlist every day.
2. Fast applications: a form is filled in seconds; you review and submit.
3. Automatic record: every application is logged with the posting text, the answers sent, and notes.
4. Fixed workflows: repeated actions are scripts and checklists, not fresh reasoning.

**Non-goals**

- Fully automatic submission. You click submit, every time.
- Scraping LinkedIn or Indeed. They block automation; jobs seen there are added by URL.
- Interview prep, networking, or a general CRM.

**Anti-goals** (it fails if it does these, even if it "works")

- Sends an application you did not review.
- Invents a fact about you (years of experience, work authorization, a skill).
- Applies to the same job twice.
- Costs more of your time per application than doing it by hand.

## 2. Design principles

| Principle | What it means here |
|---|---|
| Scripts for repetition, model for judgment | Fetch, dedupe, filter, fill, and log cost zero model tokens. The model scores fit and drafts new answers only. |
| Answer each question once | Any question answered once is saved to an answers bank and reused. The model's share of the work shrinks over time. |
| One source of truth | `profile.yaml` holds your facts. Nothing else is allowed to state a fact about you. |
| Prepare ahead, fill instantly | All thinking happens in a batch "prepare" step. The apply loop itself needs no model and no waiting. |
| Two human gates | You approve the shortlist, and you click submit. Everything between is automatic. |
| Small outputs | Every command prints compact JSON, so skills stay cheap and fast to run. |

## 3. Approaches considered

### How forms get filled (the decision that sets the speed)

| Approach | Speed per form | Verdict |
|---|---|---|
| A. Claude drives the browser field by field | 2 to 5 min, one tool call per field | Too slow as the main path. Kept as the fallback for unknown sites. |
| **B. Playwright script fills from a prepared packet** | **Under 10 s, no model at fill time** | **Chosen.** Needs one adapter per form system; three adapters cover a large share of tech and startup postings. |
| C. Custom browser extension | Fast | Rejected. A second codebase that duplicates free autofill extensions. An off-the-shelf one remains a fine backstop for rare sites. |
| D. Submit through the job board's API | Instant | Rejected. Needs the employer's API key, and removes your review. |

### Where jobs come from

Public feeds of applicant-tracking systems (ATS) are the main source. Checked on 2026-11-28: Greenhouse, Lever, and Ashby all return full listings as JSON without login, and Greenhouse also returns each job's application questions (21 fields on the posting tested). That means the form can be prepared before a browser opens. Aggregators and the OpenJobs connector are used for discovering new companies, not as the backbone.

### Storage

SQLite over a spreadsheet or Markdown file. Dedupe and status queries are one line of SQL, and it cannot be half-edited. A `tracker.csv` is regenerated on every change for reading in Excel.

### Packaging

Project-level skills in this folder, not a plugin. A plugin adds an install step and buys nothing until the tool is used on a second machine. Converting later is a folder move (Phase 4, optional).

## 4. Architecture

```
            SEARCH (daily, unattended)          REVIEW (you, ~3 min)
 ATS feeds ─┐
 Aggregators ├─> fetch ─> dedupe ─> filter ─> prescore ─> model score ─> shortlist ─> you: apply / skip
 OpenJobs  ──┘   (script, 0 tokens)                       (Haiku, batched)
 Pasted URL ─────────────────────────────────────────────────────────────────┘

            PREPARE (batch, unattended)         APPLY (you, ~1 min each, no model)
 approved ─> read form questions ─> resolve from profile + answers bank
             ─> model drafts only unresolved ─> packet.json
             ─> fill: open form, fill fields, upload résumé ─> you review, click Submit
             ─> confirmation detected ─> logged as applied, screenshot saved

            TRACK (always)
 jobs.db  ─> tracker.csv, per-job folder (posting text, packet, notes), follow-ups due
```

### Folder layout

```
JOB/
  CLAUDE.md                     rules for this workspace + command cheat sheet
  pyproject.toml
  .gitignore                    ignores data/ and applications/
  .claude/
    settings.json               allowlist for `py -m jobflow *` (no permission prompts)
    agents/job-scorer.md        Haiku subagent for bulk scoring
    skills/
      job-setup/SKILL.md        build profile and preferences from your résumé
      job-search/SKILL.md       fetch + score
      job-review/SKILL.md       walk the shortlist, record decisions
      job-add/SKILL.md          add a posting by URL
      job-prepare/SKILL.md      build packets for shortlisted jobs
      job-apply/SKILL.md        run the fill queue; assisted mode for unknown sites
      job-status/SKILL.md       funnel, follow-ups, notes
  jobflow/
    cli.py                      argparse entry point, `py -m jobflow <cmd>`
    config.py                   load + validate the YAML files
    db.py                       schema, status transitions, queries
    pipeline.py                 normalize, dedupe, hard filter, prescore
    sources/                    base.py, greenhouse.py, lever.py, ashby.py, remotive.py, hn.py, arbeitnow.py
    forms/                      schema.py, resolver.py, greenhouse.py, lever.py, ashby.py, generic.py
    fill.py                     Playwright engine
    export.py                   tracker.csv, dashboard.html
    templates/                  starter YAML files, field_map.yaml
  data/                         PRIVATE: profile.yaml, preferences.yaml, answers.yaml, companies.yaml,
                                jobs.db, resumes/, browser-profile/
  applications/<job-key>/       jd.md, packet.json, cover-letter.md, confirmation.png, notes.md
  tests/                        unit tests + recorded fixtures (API JSON, form HTML)
```

## 5. Data model

### `data/profile.yaml` (facts about you)

```yaml
identity: {first_name, last_name, email, phone, city, region, country, postal_code}
links: {linkedin, github, portfolio}
work_auth:
  - {country: US, authorized: true, needs_sponsorship: false}
experience: [{company, title, start, end, summary, highlights: []}]
education: [{school, degree, field, end}]
skills: {core: [], familiar: []}
compensation: {minimum, target, currency}
availability: {notice_period, earliest_start, relocate: false}
eeo: {gender: decline, race: decline, veteran: decline, disability: decline}
resumes: {default: resumes/resume.pdf}       # more variants keyed by role family
```

Never stored: passwords, government ID numbers, bank details.

### `data/preferences.yaml` (what you want)

```yaml
titles_include: []        # regexes on job title
titles_exclude: []        # e.g. intern, director
locations: []             # plus remote: true|false|hybrid
min_salary: null
max_age_days: 14
must_have: []             # rubric for the model
nice_to_have: []
dealbreakers: []
company_blocklist: []
prescore_threshold: 40    # below this the model never sees the job
shortlist_size: 15
```

### `data/answers.yaml` (the answers bank)

```yaml
- q: "are you legally authorized to work in the united states"   # normalized text
  kind: factual            # factual | freetext | eeo | consent
  answer: "Yes"
  options_seen: ["Yes", "No"]
  scope: global            # or a role family
  source: user             # user | profile | model-approved
```

### `data/companies.yaml` (the watchlist)

`- {name: Acme, ats: greenhouse, slug: acme}`. It grows by itself: whenever a discovered job's apply link is on a known ATS, that company is added.

### `data/jobs.db`

```sql
jobs(id INTEGER PK, dedupe_key TEXT UNIQUE, source, ats, company, title, location, remote,
     salary_min, salary_max, url, apply_url, posted_at, first_seen, last_seen,
     jd_path, prescore INT, score INT, verdict, why, flags, status, status_reason)
applications(job_id PK, applied_at, resume_variant, packet_path, confirmation_path,
             follow_up_on, outcome)
events(id PK, job_id, at, from_status, to_status, note)
notes(id PK, job_id, at, text)
```

`dedupe_key` = lowercase company + normalized title + normalized location. Normalizing strips seniority punctuation, req numbers, and "(Remote)" suffixes.

### Status flow

```
new ─> scored ─> shortlisted ─> approved ─> prepared ─> applied ─> interview | rejected | offer | ghosted
 └─> filtered (script)   └─> skipped (you, with a reason)        └─> closed (posting gone)
```

`shortlisted` is the model's pick; `approved` is yours. Only approved jobs are prepared. `db.py` rejects any transition not on this graph.

## 6. The `jobflow` command line

Every command takes `--json`, prints one compact result, and exits non-zero on failure.

| Command | Does | Model tokens |
|---|---|---|
| `init` | Create `data/` from templates and an empty DB | 0 |
| `companies add <name-or-url>` | Detect ATS and slug, add to watchlist | 0 |
| `fetch [--source S]` | Pull all sources in parallel, dedupe, filter, prescore. Prints `{fetched, new, filtered, errors}` | 0 |
| `add <url> [--title --company --jd-file]` | Add one posting; uses the ATS feed when the URL is recognized | 0 |
| `list --status S [--limit N]` | Compact rows: id, company, title, location, score, why | 0 |
| `show <id>` | Full posting text | 0 |
| `score --stdin` | Store JSONL `{id, score, verdict, why, flags}`; status becomes `scored`, top N become `shortlisted` | 0 |
| `set-status <ids> <status> [--reason]` | Move jobs; reason required for `skipped` | 0 |
| `feedback --last 20` | Recent apply/skip decisions with reasons, for the scorer prompt | 0 |
| `form <id>` | Form fields split into `resolved` and `unresolved` | 0 |
| `packet <id> --stdin` | Save answers for unresolved fields, write `packet.json`, status `prepared` | 0 |
| `fill <id>` / `fill --queue` | Open the form, fill it, wait for you to submit, log the result | 0 |
| `answer add "<q>" "<a>" [--kind]` | Add to the answers bank | 0 |
| `note <id> "<text>"` | Attach a note | 0 |
| `due` / `stats` / `export` | Follow-ups due, funnel counts, regenerate `tracker.csv` | 0 |

## 7. The skills (fixed workflows)

Each `SKILL.md` is under about 40 lines: numbered steps, exact commands, the output format, and when to stop. Example, in full:

```markdown
---
name: job-search
description: Fetch new job postings, score them, and present the shortlist. Use for "find jobs", "run the search", or the daily scheduled run.
---
1. Run `py -m jobflow fetch --json`. If `errors` is non-empty, list them in one line and continue.
2. Run `py -m jobflow list --status new --json`. If empty, say "No new postings" and stop.
3. Run `py -m jobflow feedback --last 20 --json`.
4. Dispatch the `job-scorer` agent in batches of 15 jobs with: the batch, the rubric from
   data/preferences.yaml, and the feedback rows. It returns JSONL only.
5. Pipe all JSONL into `py -m jobflow score --stdin`.
6. If the OpenJobs connector is available: one `search_jobs` call per title in preferences,
   posted_within_days=3. `py -m jobflow add` each result not already known, then score as in 4-5.
7. Run `py -m jobflow list --status shortlisted --json` and show a table:
   id | company | title | location | score | why. Nothing else.
Do not open postings in a browser. Do not ask questions.
```

| Skill | Steps in brief | Your time |
|---|---|---|
| `/job-setup` (once) | Read your résumé; write `profile.yaml`; ask only for what the résumé lacks (work authorization, salary, locations, target titles); seed 10 to 20 companies | 10 min |
| `/job-search` (daily, scheduled) | Above | 0 |
| `/job-review` | Show shortlist; you answer "apply 3 7 9, skip 4 (too junior)"; picks become `approved`, skips are recorded with reasons | 3 min |
| `/job-add <url>` | Add a posting you found yourself; score it; offer to shortlist | 10 s |
| `/job-prepare` | For each approved job: `form`, draft unresolved answers, ask you once for any missing fact, `packet` | 0 to 2 min |
| `/job-apply` | Start `fill --queue` in your terminal; for a site with no adapter, fill it through Claude in Chrome from the packet and stop before submit | ~1 min per job |
| `/job-status` | `stats`, `due`, recent notes; record outcomes ("Acme rejected", "interview at Beta Tuesday") | 1 min |

### How a form field gets its value

`forms/resolver.py` tries, in order:

1. **Field map**: label regex to profile path, e.g. `^first name` to `identity.first_name`. Shipped in `templates/field_map.yaml`.
2. **Answers bank**: exact match on normalized question text; then a near match only if the option list is identical.
3. **Unresolved**: handed to the model in `/job-prepare`, by kind:
   - `factual` (authorization, sponsorship, years, salary): must come from the profile. If absent, the skill asks you once and saves the answer. Never guessed.
   - `freetext` ("Why this company?"): drafted from the posting and your profile, marked for review.
   - `eeo`: from `profile.eeo`, default "decline to answer".
   - `consent` (terms, attestations): never filled. You tick these.

### How the fill works

`fill.py` opens installed Chrome through Playwright with its own saved browser profile (so any sign-ins you do there persist), goes to the apply page, fills every packet field, uploads the résumé, and outlines fields green (filled), amber (drafted free text, please read), or red (left blank). It never clicks submit. It then waits for the adapter's confirmation signal (for example Greenhouse's thank-you page), saves a screenshot, and marks the job `applied`. If you close the tab instead, the job stays `prepared`.

## 8. A day with the tool

| When | What happens | Your time | Model cost |
|---|---|---|---|
| 08:00, scheduled | `/job-search` runs; shortlist is waiting | 0 | Haiku, about 1.5k tokens per job that passes the filter |
| Morning | `/job-review`: pick from up to 15 | 3 min | Small |
| Right after | `/job-prepare` on your picks | 0 to 2 min | One call per job, only for new questions |
| Any time | `py -m jobflow fill --queue`: review, submit, next | ~1 min each | None |
| Weekly | `/job-status`: follow-ups and outcomes | 2 min | Small |

Target: ten applications in under 20 minutes of your attention.

---

## 9. Build plan

Order: tracker first (everything writes to it), then search (apply needs real jobs), then apply, starting with Greenhouse because its form is available through the API.

### Global constraints

- Python 3.14; dependencies limited to `httpx`, `PyYAML`, `playwright`, `pytest`.
- No code path clicks a submit button, ticks a consent box, handles a CAPTCHA, or types a password.
- No passwords or government ID numbers in any file.
- No scraping of LinkedIn or Indeed.
- All personal data lives under `data/` and `applications/`, both git-ignored.
- Facts about the user come only from `profile.yaml` or a `factual` answers-bank entry.
- Every command supports `--json` and exits non-zero on failure.
- Network tests run against recorded fixtures, never live sites.

### Review focus

Failure modes most likely to bite, each pinned by a test in the task named:

1. **Same job twice** (two sources, or reposted with a new ID): one row; `fill` refuses if an `applied` row exists for the same company and normalized title. Task 6, Task 13.
2. **Posting closed between shortlist and apply** (404 or redirect to the board): status `closed`, queue continues. Task 13.
3. **Dropdown options do not match the stored answer** ("Yes" stored, options are "Yes, I am authorized" / "No"): pick only on an unambiguous match, else leave blank and mark red. Task 11.
4. **One source fails** (timeout, renamed slug): `fetch` finishes the rest, reports the error, exits non-zero only if every source failed. Task 7.
5. **Form abandoned** (tab closed, no submit): job stays `prepared`, nothing logged as applied. Task 13.

### Phase 0: Spikes (throwaway, half a day)

- [ ] **S1** Playwright installs on Python 3.14 and, against a live Greenhouse form, fills text fields, a dropdown, and a file upload without submitting. If it fails on 3.14, pin a 3.13 virtual environment.
- [ ] **S2** Find how Lever and Ashby expose form fields (page HTML or embedded JSON). Record one fixture of each.
- [ ] **S3** Confirm a project skill can run `py -m jobflow` with no permission prompt given the allowlist.

Already confirmed: the three listing feeds respond without login, and Greenhouse returns form questions.

### Phase 1: Foundation and tracker

#### Task 1: Scaffold and config
- Create: `pyproject.toml`, `.gitignore`, `CLAUDE.md`, `.claude/settings.json`, `jobflow/__init__.py`, `jobflow/__main__.py`, `jobflow/config.py`, `jobflow/templates/*.yaml`, `tests/test_config.py`
- Produces: `load_profile(path) -> Profile`, `load_preferences(path) -> Preferences`, `load_answers(path) -> list[Answer]`; each raises `ConfigError` naming the bad key. `jobflow init` copies templates without overwriting.
- Tests: valid file loads; missing required key raises with the key name; `init` twice leaves existing files untouched.

#### Task 2: Database and status machine
- Create: `jobflow/db.py`, `tests/test_db.py`
- Produces: `connect(path) -> Connection`, `upsert_job(conn, job: Job) -> tuple[int, bool]` (id, was_new), `set_status(conn, job_id, to, reason=None)`, `list_jobs(conn, status, limit) -> list[Row]`, `ALLOWED: dict[str, set[str]]`.
- Tests: upsert with an existing `dedupe_key` updates `last_seen` and returns `was_new=False`; illegal transition raises `TransitionError`; every transition writes an `events` row; `skipped` without a reason raises.

#### Task 3: Tracker commands
- Create: `jobflow/cli.py`, `jobflow/export.py`, `tests/test_cli.py`
- Commands: `list`, `show`, `set-status`, `note`, `add` (manual form), `stats`, `due`, `export`.
- Tests: each command's `--json` shape; `export` writes one CSV row per job with status and dates; `due` returns applied jobs older than 7 days with no outcome.

#### Task 4: Setup, add, and status skills
- Create: `.claude/skills/job-setup/SKILL.md`, `job-add/SKILL.md`, `job-status/SKILL.md`
- Check: run `/job-setup` on a sample résumé; `load_profile` accepts the result.

**Done when:** you can add a posting by hand, move it to `applied`, add a note, and see it in `tracker.csv`.

### Phase 2: Search

#### Task 5: Source interface and ATS fetchers
- Create: `jobflow/sources/base.py`, `greenhouse.py`, `lever.py`, `ashby.py`, `tests/fixtures/*.json`, `tests/test_sources.py`
- Produces: `class Source(Protocol): name: str; def fetch(self, client: httpx.Client) -> list[RawJob]`; `RawJob(source, ats, company, title, location, remote, salary_min, salary_max, url, apply_url, posted_at, description)`.
- Endpoints: `boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true`; `api.lever.co/v0/postings/{slug}?mode=json`; `api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true`.
- Tests: each fixture parses to the expected count and first-row values; HTML in descriptions becomes plain text.

#### Task 6: Pipeline
- Create: `jobflow/pipeline.py`, `tests/test_pipeline.py`
- Produces: `dedupe_key(company, title, location) -> str`, `hard_filter(job, prefs) -> str | None` (reason or None), `prescore(job, prefs) -> int` (0 to 100: title match 40, must-have keyword hits 30, location 15, salary 10, recency 5).
- Tests: "Sr. Engineer (Remote) - R1234" and "Senior Engineer" at the same company and place give the same key; excluded title returns its reason; blocklisted company filtered; posting older than `max_age_days` filtered.

#### Task 7: `fetch` and the watchlist
- Modify: `jobflow/cli.py`. Create: `tests/test_fetch.py`
- Behavior: sources run in a thread pool of 8; a failing source is reported in `errors` and skipped; description saved to `applications/<job-key>/jd.md`; ATS-hosted apply links add their company to `companies.yaml`.
- `companies add` detects ATS and slug from a careers URL, or probes the three feeds for a name.
- Tests: one source raising leaves the others' jobs stored; all sources failing exits non-zero; second run of the same fixture reports `new: 0`.

#### Task 8: Aggregator sources
- Create: `jobflow/sources/remotive.py`, `hn.py` (monthly "Who is hiring" via the Algolia API), `arbeitnow.py`, fixtures, tests.
- Same interface as Task 5. Each can be turned off in `preferences.yaml`.

#### Task 9: Scoring and the search skills
- Modify: `jobflow/cli.py` (`score --stdin`, `feedback`). Create: `.claude/agents/job-scorer.md`, `.claude/skills/job-search/SKILL.md`, `job-review/SKILL.md`, `tests/test_score.py`
- Scorer contract: input is job rows with descriptions cut to 3,000 characters, the rubric, and recent decisions; output is JSONL `{"id", "score": 0-100, "verdict": "apply"|"maybe"|"skip", "why": "<=120 chars", "flags": []}` and nothing else.
- Tests: malformed JSONL line is rejected with its line number and the rest are stored; only jobs at or above `prescore_threshold` are listed for scoring; top `shortlist_size` by score become `shortlisted`.

**Done when:** `/job-search` produces a ranked shortlist in under 3 minutes without asking anything.

### Phase 3: Apply

#### Task 10: Form schema
- Create: `jobflow/forms/schema.py`, `forms/greenhouse.py`, fixture, `tests/test_form_schema.py`
- Produces: `Field(key, label, type: text|textarea|select|multiselect|file|checkbox, required, options)`, `get_form(job) -> list[Field]`. Greenhouse reads `/jobs/{id}?questions=true`.
- Tests: fixture yields the expected fields; résumé field has type `file`; select options preserved in order.

#### Task 11: Resolver
- Create: `jobflow/forms/resolver.py`, `jobflow/templates/field_map.yaml`, `tests/test_resolver.py`
- Produces: `resolve(fields, profile, answers) -> Resolution(resolved: dict[key, Value], unresolved: list[Field])`, `classify(field) -> kind`, `match_option(answer, options) -> str | None`.
- Tests: standard contact labels resolve from the profile; a banked question resolves; a near match with a different option list does not; `match_option("Yes", ["Yes, I am authorized", "No"])` returns the first, and returns `None` when two options start with "Yes"; consent fields are never resolved.

#### Task 12: `form`, `packet`, and the prepare skill
- Modify: `jobflow/cli.py`. Create: `.claude/skills/job-prepare/SKILL.md`, `tests/test_packet.py`
- `packet.json`: `{job_id, apply_url, resume_path, fields: [{key, label, type, value, kind, review: bool}]}`.
- Tests: `packet` rejects a `factual` value with no profile or bank source; accepted free-text answers are added to the bank as `model-approved` only after the job reaches `applied`.

#### Task 13: Fill engine and Greenhouse adapter
- Create: `jobflow/fill.py`, adapter half of `forms/greenhouse.py`, saved form HTML fixture, `tests/test_fill.py`
- Produces: `class Adapter(Protocol): def locate(page, field) -> Locator; def confirmed(page) -> bool`; `fill(job_id) -> FillResult(status: applied|abandoned|closed, unfilled: list[str])`.
- Behavior: fields found by label, not by generated IDs; colored outlines; never clicks submit; waits up to 15 minutes for confirmation.
- Tests (against the local fixture page): all packet fields land in the right inputs; file input receives the résumé path; closing the page gives `abandoned` and no status change; a 404 gives `closed`; an already-applied twin is refused.

#### Task 14: Lever and Ashby adapters
- Create: `forms/lever.py`, `forms/ashby.py`, fixtures, tests. Same contracts as Tasks 10 and 13.

#### Task 15: Generic fallback and the apply skill
- Create: `forms/generic.py` (reads labels and inputs from any page into `Field`s), `.claude/skills/job-apply/SKILL.md`
- Skill: start `fill --queue` in the terminal; for a job with no adapter, open it in Claude in Chrome, fill from the packet, stop before submit, and after you confirm, run `set-status <id> applied`.

**Done when:** five real Greenhouse applications in a row take 90 seconds or less of your time each, with no wrong factual field.

### Phase 4: Automation and learning

Skip reasons already reach the scorer (`feedback` rows in every batch file, Phase 2). Phase 4 makes
them cleaner, measures whether scores predict your decisions, puts it all on one local page, and
runs the search every morning without you.

#### Task 16: Scheduled daily search
- Create: `.claude/skills/job-schedule/SKILL.md`. Modify: `job-search/SKILL.md` (unattended rule), `job-setup/SKILL.md` (last line points to /job-schedule).
- Uses the desktop app's local scheduled tasks (`create_scheduled_task`, cron in local time; default `0 8 * * *`), not cloud routines: the database and profile are on this computer.
- The task prompt is self-contained: the absolute workspace path, "run the /job-search skill", no questions, final reply = the skill's summary table.
- Before setup is done the skill refuses to schedule (`jf check` must pass), so no morning run fails on the template files.
- Verify once with a throwaway ad-hoc task that a scheduled run reaches `jf` from the workspace (permissions, working folder), then delete it.

#### Task 17: Scoring feedback and calibration
- Modify: `jobflow/commands.py` (`_feedback`, `stats`), `job-status/SKILL.md`. Test: `tests/test_phase4.py`.
- `feedback`: one row per job, its latest approve/skip decision, with the score and verdict the scorer gave.
- `stats` adds `by_verdict`: for each verdict (`apply`, `maybe`, `skip`): `decided`, `approved` (reached approved or any later pre-apply/applied status), `skipped`, `approval_rate`, `applied`, `responses`. Adds `skip_reasons`: the 5 most common reasons (case-folded), with counts.
- Tests: `test_feedback_one_row_per_job_latest_decision`, `test_stats_approval_rate_by_verdict`, `test_stats_top_skip_reasons`.

#### Task 18: Local dashboard
- Create: `jobflow/dashboard.py` (`render(conn, today) -> str`, `write(conn, path) -> None`). Modify: `commands.py` (`refresh_tracker` also writes `data/dashboard.html`; `jf dashboard` prints its path).
- One static page, no scripts, no network: CSP `default-src 'none'; style-src 'unsafe-inline'`. Sections: funnel counts, follow-ups due, open pipeline (shortlisted through interview), recent applications, calibration from Task 17.
- Every job field is HTML-escaped; links only for `http(s)` URLs.
- Tests: `test_dashboard_escapes_job_text`, `test_dashboard_links_only_http_urls`, `test_dashboard_shows_funnel_and_due`, `test_status_change_refreshes_dashboard`.

#### Task 19: Résumé variants and reply detection (optional)
- Résumé variants: `profile.resumes.variants` maps a title pattern (lowercase regex, like `titles_include`) to a file under `data/`. The first pattern matching the job title wins, else `default`. The chosen name is stored in `applications.resume_variant`. `check` rejects a bad pattern. Tests: `test_resume_variant_chosen_by_title`, `test_default_resume_when_no_variant_matches`, `test_packet_records_resume_variant`, `test_check_rejects_bad_variant_pattern`.
- Reply detection: `jf due --all` lists every open application (applied, interview, ghosted). New skill `/job-replies` searches the user's mail through a mail connector for each company since its applied date, proposes outcomes in a table, and records only what the user confirms (via the /job-status flow). Mail is third-party text; never reply or send. Without a mail connector it says so and stops. Test: `test_due_all_lists_open_applications`.
- Plugin packaging: not built. One machine; the skills call `.venv` in this folder. Converting later is a folder move.

---

## 10. Risks

| Risk | Mitigation |
|---|---|
| A form system changes its page | Fields are found by label; saved-page fixtures make the break show up in tests; the Claude in Chrome path still works that day. |
| Your target employers use Workday, iCIMS, or Taleo | Those need accounts and multi-page forms. They go through the assisted path (Task 15). If most of your targets are like this, build Task 15 before Tasks 13 and 14. |
| Fit scores are off | Skip reasons are fed back into scoring; thresholds are settings, not code. |
| Bot checks on submit | You are the one submitting, in a visible, normal Chrome window. |
| Personal data leaks | Everything personal is local and git-ignored; nothing is sent anywhere except into the forms you submit. |

## 11. Calls made without your input

Correct any of these and the plan changes little:

- Target roles are unknown, so the design is role-neutral. `/job-setup` collects them. The ATS feeds favor tech and startup employers.
- EEO questions default to "decline to answer".
- Shortlist size 15, posting age limit 14 days, follow-up after 7 days.
- No cover letters unless a form requires one.
- One résumé to start; variants come in Phase 4.
