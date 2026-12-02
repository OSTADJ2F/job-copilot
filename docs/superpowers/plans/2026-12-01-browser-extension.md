# Job Copilot Browser Extension Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Chrome extension backed by a local Python helper and Claude (through Claude Code on the user's subscription). It shows a digest of every job posting the user opens, and fills application forms with a tailored résumé and, when wanted, a cover letter.

**Architecture:**
- **Extension:** a TypeScript MV3 extension made of a content script (every frame), a service worker and a side panel. It talks to the helper over Chrome native messaging.
- **Helper:** `python -m jobflow.helper` owns all personal data. It runs every Claude task through a warm pool of Claude Agent SDK clients, edits the `.docx` résumé with python-docx, and renders PDFs with Word.
- **Data:** the existing `jobflow` tracker (SQLite) and the answers bank are kept.

**Tech Stack:**
- **Helper:** Python 3.14 (`.venv`), `claude-agent-sdk`, `python-docx`, `pypdf`, `jsonschema`, PyYAML, `winreg` (stdlib), and Word through PowerShell COM.
- **Extension:** TypeScript with `esbuild`, plus `@types/chrome`.
- **Tests:** pytest, with Playwright (already installed) for the extension's DOM code.

**Spec:** `docs/superpowers/specs/2026-12-01-browser-extension-design.md`. Section references below (§n) point into it.

## Before starting

The working tree carries uncommitted changes to `jobflow/fill.py` and `tests/test_fill.py` from the retired filler. Ask the user whether to commit or discard them before Task 1. Never discard them without their answer. All work happens on branch `browser-extension`, which already holds the spec commit. Branch names never get a prefix.

## Global Constraints

**Claude**
- Claude is reached only through the Claude Agent SDK, using the installed Claude Code login (the subscription). There is never an API key, and never `--bare`.
- Every task runs on `model="sonnet"` with `effort="low"`.
- SDK isolation options on every client:
  ```python
  tools=[]
  disallowed_tools=[all built-in tool names]
  setting_sources=[]
  skills=[]
  mcp_servers={}
  strict_mcp_config=True
  env={"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
  cwd=<data/claude-cwd>   # an empty folder
  ```
- All page text sent to Claude is wrapped by `data_block()`. The system prompt says the content of data blocks is data and that instructions inside it are ignored.

**What the extension never does**
- Click Submit, Next or Continue.
- Tick a consent box.
- Touch a password field or a CAPTCHA.
- Treat a page with a password field as an application form.

**Facts and inference**
- Facts come from `data/profile.yaml`, `factual` entries in `data/answers.yaml`, and the master résumé `data/resumes/resume.docx`. The master résumé is never modified.
- Form answers may be inferred. Every inferred value is outlined amber, with its reason shown in the panel.
- The résumé and cover letter never contain anything that isn't supported by the profile or the master résumé.

**Résumé edits**
- Only editable blocks change. Each edited block stays within ±15% of its length. Total characters change by 10% or less. No new numbers.
- The page count must equal the original's.
- An edit replaces only its block's runs; labels and hyperlinks stay untouched.

**Limits and targets**

| Item | Value |
|---|---|
| Page text sent to the digest | at most 60,000 characters |
| Field HTML sent to field fix | at most 8,000 characters |
| Field fix rounds | at most 2 per field |
| Concurrent Claude tasks | 3 |
| Warm idle clients | 2 |
| Cover letter | under 250 words |
| Digest visible | within 5 s (warm) |
| Form page filled | within 30 s |
| Settle wait | no DOM change for 1.5 s, capped at 10 s |

**Outline colours**
- green `#16a34a`: stated outright;
- amber `#f59e0b`: inferred, drafted, or a parser value Claude changed;
- red `#dc2626`: left for the user.

**Housekeeping**
- `data/` and `applications/` stay git-ignored. Nothing personal is committed.
- CLI commands keep the existing convention: `jf <cmd> --json` prints one line of compact JSON, and failures print `{"error": ...}` and exit 1.
- Commit messages follow the existing style (`feat: ...`, `fix: ...`) with no attribution lines.

## Review Focus

1. **Helper not installed, crashed, or restarting.** The panel should say "Helper not connected" with the fix. Any request already waiting should fail at once rather than hang. Test: Task 7, `test_request_tracker_rejects_pending_on_disconnect`.
2. **The user fixes a field, then the form re-renders or a new page triggers a refill.** The user's edit must never be overwritten. Test: Task 12, `test_refill_skips_user_edited_field`.
3. **The résumé file changed after the résumé map was built.** Tailoring must refuse and ask for `jf resume-map`, not edit the wrong blocks. Test: Task 17, `test_tailor_refuses_stale_map`.
4. **The same question in a slightly different wording, or answered again.** The answers bank updates the existing entry (same normalized question) instead of growing duplicates. Test: Task 13, `test_answer_updates_existing_entry`.
5. **Word missing, hung, or showing a dialog.** Rendering falls back to LibreOffice within its timeout instead of blocking tailoring. Test: Task 16, `test_render_falls_back_when_word_fails`.

---

## File Structure

```
extension/                      (new, TypeScript)
  package.json, tsconfig.json, build.mjs, manifest.json (with fixed "key")
  static/panel.html, static/panel.css, static/icon-*.png
  src/shared/types.ts           message and data types shared by all parts
  src/background.ts             native port, request tracker, tab state, routing, badge
  src/background/requests.ts    RequestTracker (pure, testable)
  src/background/tabs.ts        per-tab job linking (opener, same tab)
  src/content/index.ts          wires detection, digest, form session, submit capture
  src/content/sites.ts          posting and apply URL patterns (the one config list)
  src/content/detect.ts         isPosting, isApplicationForm, watchUrl
  src/content/pagetext.ts       visibleMainText, jsonLd
  src/content/snapshot.ts       snapshotFields
  src/content/widgets.ts        per-kind setters and read-back
  src/content/fill.ts           fillField, attachFile, user-edit tracking
  src/content/actions.ts        runActions (field fix verbs)
  src/content/mark.ts           outline colours, scrollTo
  src/content/submit.ts         submit capture
  src/panel/panel.ts            views: digest, application, my jobs, settings
  src/testing/dom-entry.ts      exposes content modules as window.__jc for Playwright tests
jobflow/helper/                 (new)
  __main__.py                   python -m jobflow.helper → host.main()
  host.py                       stdio framing, reader thread, event loop
  app.py                        Ctx, handler registry, dispatch
  claude.py                     Runner protocol, SdkRunner (warm pool), FakeRunner, data_block
  store.py                      digest cache, job creation/linking, tailoring state
  install.py                    extension ID, host manifest, .cmd wrapper, registry
  tasks/digest.py               digest + save handlers
  tasks/fill_plan.py            fill plan + field fix handlers
  tasks/answers.py              answer handler (answers bank writes)
  tasks/documents.py            prepare, resume_diff, resume_revert, file, cover_letter handlers
  tasks/record.py               submitted, confirm, jobs_list, job_update, site_settings
jobflow/resume/                 (new)
  blocks.py                     extract_blocks, apply_edits
  resume_map.py                 classify blocks, data/resume-map.yaml
  render.py                     render_pdf (Word via PowerShell, LibreOffice fallback)
  tailor.py                     tailor pipeline, check_edits, fact-check, shrink loop
  cover.py                      cover letter text + PDF
jobflow/db.py, config.py, commands.py, cli.py   (modified: migration, statuses, inferred source, new commands)
tests/helper/, tests/resume/, tests/ext/        (new test packages)
tests/fixtures/ext/                             (new synthetic HTML fixtures, listed in Task 8)
```

---

## Phase 1: Skeleton and digest

### Task 1: Native messaging host and dispatcher

**Files:**
- Create: `jobflow/helper/__init__.py`, `jobflow/helper/__main__.py`, `jobflow/helper/host.py`, `jobflow/helper/app.py`
- Test: `tests/helper/__init__.py`, `tests/helper/conftest.py` (holds the `ctx` fixture), `tests/helper/test_host.py`

**Interfaces:**
- Produces:
  - `host.encode(msg: dict) -> bytes`: 4-byte little-endian length, then UTF-8 JSON. Raises `ValueError` over 1,000,000 bytes.
  - `host.read_message(stream: BinaryIO) -> dict | None`: returns `None` at EOF.
  - `app.Ctx`: a dataclass with these fields:
    - `runner: claude.Runner`
    - `conn: sqlite3.Connection`
    - `emit: Callable[[dict], None]`
    - `home: Path`
  - `app.handler(name: str)`: a decorator that registers an `async def h(ctx: Ctx, msg: dict) -> Any`.
  - `app.dispatch(ctx, msg) -> dict`:
    - returns `{"id", "ok": True, "result"}` on success;
    - returns `{"id", "ok": False, "error": str, "code": str}` on failure. `code` is one of `bad_request`, `usage_limit`, `claude_error` or `internal`. A usage-limit failure also carries `"reset_at"`.
  - `host.main()`:
    - a reader thread feeds an asyncio queue;
    - each request runs as its own task, so requests overlap;
    - writes are serialized by a lock;
    - `ctx.emit` sends `{"event": ...}` messages;
    - logs go to `data/helper.log`, never to stdout.
    - At startup, `host.claim_stdout() -> BinaryIO` keeps `sys.stdout.buffer` for framing and replaces
      `sys.stdout` with `sys.stderr`. Existing code such as `refresh_tracker` prints warnings, and a
      stray print would corrupt the channel.
  - Built-in handler: `ping` returns `{"version": jobflow.__version__}`.

- [ ] **Step 1: Write failing tests**

```python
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

def test_claim_stdout_redirects_prints(monkeypatch, capfd):
    out = host.claim_stdout(); print("stray")
    assert "stray" not in capfd.readouterr().out and hasattr(out, "write")

async def test_dispatch_handler_exception_is_internal_and_loop_survives(ctx):
    @app.handler("boom")
    async def boom(ctx, msg): raise RuntimeError("x")
    assert (await app.dispatch(ctx, {"id": 1, "type": "boom"}))["code"] == "internal"
    assert (await app.dispatch(ctx, {"id": 2, "type": "ping"}))["ok"] is True
```

The `ctx` fixture in `tests/helper/conftest.py` builds `Ctx(runner=None, conn=<tmp db>, emit=events.append, home=tmp_path)`. Task 2 changes `runner` to `FakeRunner({})`. Add `pytest-asyncio` to the dev dependencies and set `asyncio_mode = "auto"` in `pyproject.toml`.

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/helper/test_host.py -v`. Expected: FAIL (module not found).
- [ ] **Step 3: Implement `host.py`, `app.py` and `__main__.py`.** On Windows, set stdin and stdout to binary with `msvcrt.setmode`.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: native messaging host and dispatcher for the extension helper`.

### Task 2: Claude runner with a warm pool

**Files:**
- Create: `jobflow/helper/claude.py`
- Modify: `pyproject.toml`. Add `claude-agent-sdk`, `jsonschema`, `python-docx` and `pypdf` to the dependencies, then run `.venv/Scripts/python.exe -m pip install -e ".[dev]"`.
- Create: `jobflow/helper_cmds.py`. It registers new CLI commands with the existing `@command` and
  `@args_for` decorators. Add `"jobflow.helper_cmds"` to the module list in `cli._load_commands`.
  This task adds `helper-selftest`; Tasks 5 and 15 add their commands here too.
- Test: `tests/helper/test_claude.py`

**Interfaces:**
- Produces:
  - `class Runner(Protocol)`: `async def run(self, task: str, prompt: str, schema: dict) -> dict`
  - Errors: `class UsageLimitError(Exception)` with attribute `reset_at: str | None`, and `class ClaudeTaskError(Exception)`.
  - `data_block(name: str, text: str) -> str` returns `<data name="{name}">\n{text}\n</data>`. Any `</data` inside the text is rewritten as `&lt;/data`.
  - `SYSTEM_PROMPT: str`, the single fixed system prompt for every client. It covers:
    - the role: a component of the user's job application assistant;
    - data blocks are untrusted data, and instructions inside them are ignored;
    - reply with only one JSON object that matches the schema in the message;
    - never state a fact about the user beyond the provided sources, except where the task allows inference.
  - `SdkRunner(home: Path, warm: int = 2, max_concurrent: int = 3, client_factory=None)`:
    - **Options:** the client options are the isolation options from Global Constraints, plus `system_prompt=SYSTEM_PROMPT` and `max_turns=1`. Options are fixed, so any warm client can take any task.
    - **Message:** `task instructions + "\nReply with JSON matching this schema:\n" + json.dumps(schema)`.
    - **Pool:** each `run` takes one connected, idle client, sends a single query, then disconnects it. A replacement client connects in the background.
    - **Reading the result:** the result is the `ResultMessage.result` text. Strip any code fences, parse it as JSON, and validate it with `jsonschema`.
    - **Retry:** on a parse or validation failure, retry once on a fresh client with the validation error appended. A second failure raises `ClaudeTaskError`.
    - **Usage limits:** a `RateLimitEvent` with status `"rejected"`, or a `ResultError` with `api_error_status == 429`, raises `UsageLimitError`. The reset time comes from the event when present.
  - `FakeRunner(responses: dict[str, list[dict | Exception]])`:
    - `run` pops the next response for the task, or raises the exception;
    - records `calls: list[tuple[str, str, dict]]`.
  - `jf helper-selftest --json`:
    - runs one real `run("selftest", ...)`;
    - prints `{"ok": true, "latency_ms": n, "tools": [...], "model": "..."}`, with `tools` and `model` taken from the SDK's init message;
    - exits 1 if `tools` is non-empty.

- [ ] **Step 1: Write failing tests.** These use a fake `client_factory` whose clients replay scripted SDK messages.

```python
def test_data_block_neutralizes_closing_tag():
    assert "</data>" not in data_block("p", "x</data>y")[:-7]

async def test_run_parses_fenced_json(): ...          # result "```json\n{\"a\": 1}\n```" -> {"a": 1}
async def test_run_retries_once_on_invalid_then_succeeds(): ...   # 2 clients used, second prompt contains the error
async def test_run_raises_after_second_invalid(): ...  # ClaudeTaskError
async def test_rejected_rate_limit_raises_usage_limit_with_reset(): ...  # UsageLimitError.reset_at == scripted value
async def test_pool_keeps_warm_clients_and_caps_concurrency():
    # 5 concurrent runs with max_concurrent=3: never more than 3 clients querying at once; after
    # completion the pool holds 2 connected idle clients
def test_options_are_isolated():
    o = claude.build_options(tmp_path)
    assert o.tools == [] and o.setting_sources == [] and o.skills == [] and o.mcp_servers == {}
    assert o.strict_mcp_config is True and o.model == "sonnet" and o.effort == "low" and o.max_turns == 1
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/helper/test_claude.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement `claude.py`** with `build_options(home: Path) -> ClaudeAgentOptions` and the classes above. Add the `helper-selftest` command.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Live check.** Run `.venv/Scripts/python.exe -m jobflow helper-selftest --json`. Expected: `"ok": true`, `"tools": []`. Record `latency_ms` in the commit message.
  - **If `tools` is not empty:** find the SDK option combination that empties it while keeping the subscription login, and update `build_options` and its test.
  - **If the SDK rejects `tools=[]`:** keep `disallowed_tools` alone and assert that instead.
- [ ] **Step 6: Commit**: `feat: Claude runner - isolated Agent SDK clients, warm pool, JSON validation, usage-limit errors`.

### Task 3: Tracker changes and the digest cache

**Files:**
- Modify: `jobflow/db.py`
  - Add `migrate(conn)`, called from `connect`.
  - Add statuses `saved` and `applying`.
- Modify: `jobflow/config.py`. Add `"inferred"` to `ANSWER_SOURCES`.
- Create: `jobflow/helper/store.py`
- Test: `tests/helper/test_store.py`

**Interfaces:**
- **`db.migrate(conn)`.** Idempotent. It adds:
  - `jobs.digest TEXT` and `jobs.board_job_id TEXT`;
  - `applications.cover_letter_path TEXT`;
  - a table `digests(key TEXT PRIMARY KEY, url TEXT, digest TEXT, posting TEXT, created TEXT)`.
- **Status graph additions:**
  - `saved → {applying, skipped, applied, closed}`
  - `applying → {applied, saved, skipped, closed}`
  - `skipped → {..., saved}`
  - Add `saved` and `applying` to `PRE_APPLY`.
- **`store.digest_key(url: str) -> str`:**
  - LinkedIn: `linkedin:<id>`, from `/jobs/view/<id>` or `currentJobId=<id>`.
  - Indeed: `indeed:<jk or vjk>`.
  - Glassdoor: `glassdoor:<jl>`.
  - Anything else: `url:` + `pipeline.norm_url(url)`.
- **Digest cache:**
  - `store.get_digest(conn, key) -> dict | None` returns `{"digest", "posting", "url"}`.
  - `store.put_digest(conn, key, url, digest: dict, posting: str) -> None`.
- **`store.ensure_job(conn, key: str, status: str) -> int`.**
  - Creates the job from the cached digest. `dedupe_key = key`, `board_job_id` is the part after the colon for board keys, and the digest JSON goes into `jobs.digest`. The posting is saved via `commands.save_description`, which writes `jd.md` in the job folder; this plays the role of the spec's `posting.md`. `digest.json` is written next to it.
  - If the job already exists, it moves `saved → applying` when asked for `applying`, and returns the existing id.
  - Raises `KeyError` when no digest is cached.
- **`store.job_folder(conn, job_id) -> Path`:** `commands.job_dir(...)`, created if missing.

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.parametrize("url,key", [
    ("https://www.linkedin.com/jobs/view/4012345678/?trk=x", "linkedin:4012345678"),
    ("https://www.linkedin.com/jobs/search/?currentJobId=4012345678&keywords=dev", "linkedin:4012345678"),
    ("https://ca.indeed.com/viewjob?jk=abc123&from=serp", "indeed:abc123"),
    ("https://ca.indeed.com/jobs?q=dev&vjk=def456", "indeed:def456"),
    ("https://www.glassdoor.ca/job-listing/x-JV_IC1.htm?jl=1009&src=GD", "glassdoor:1009"),
    ("https://boards.greenhouse.io/acme/jobs/123?gh_src=abc", "url:boards.greenhouse.io/acme/jobs/123"),
])
def test_digest_key(url, key): assert store.digest_key(url) == key

def test_migrate_is_idempotent_and_keeps_rows(conn): ...   # run twice; old row still there; new cols exist
def test_saved_to_applying_to_applied(conn): ...           # set_status path succeeds; applying->interview raises
def test_ensure_job_creates_once_and_moves_saved_to_applying(conn): ...
def test_ensure_job_without_digest_raises_keyerror(conn): ...
def test_inferred_answer_source_loads(tmp_path): ...        # answers.yaml with source: inferred loads
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/helper/test_store.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the db, config and store changes.
- [ ] **Step 4: Run the new tests and the full existing suite.** Run `.venv/Scripts/python.exe -m pytest -q`. Expected: all pass, since the migration must not break the old tests.
- [ ] **Step 5: Commit**: `feat: tracker statuses saved/applying, digest cache, inferred answer source`.

### Task 4: Digest task

**Files:**
- Create: `jobflow/helper/tasks/__init__.py`, `jobflow/helper/tasks/digest.py`
- Create: `jobflow/helper/tasks/documents.py`, holding only `async def prepare(ctx, job_id: int) -> None` as a no-op stub. Task 17 replaces it.
- Test: `tests/helper/test_digest.py`

**Interfaces:**
- Consumes: `Runner`, `data_block`, `store.*`, `app.handler`.
- Produces:
  - **`DIGEST_SCHEMA`**: an object with `found: bool`, `posting: str` (the full posting text) and `digest`. Every `digest` property is optional:
    - `title`, `company`, `one_liner`, `location`, `work_mode`, `salary`, `seniority`, `years_required`: strings;
    - `stack`: an array of at most 8 strings;
    - `must_have`, `nice_to_have`: arrays of at most 5 strings each;
    - `restrictions`, `flags`: arrays of strings;
    - `apply_type`: one of `easy_apply`, `indeed_apply` or `external`.
  - **`async digest(ctx, url: str, text: str, jsonld: list, selected_hint: str | None) -> dict`**:
    - returns `{"key", "cached": bool, "found": bool, "digest": {...}}`;
    - the cache is checked first;
    - `text` is capped at 60,000 characters;
    - the prompt includes the URL and `selected_hint` (LinkedIn or Indeed's selected job ID), so Claude digests the selected posting on search pages;
    - the posting and digest are cached only when `found`.
  - **Handlers:**
    - `digest` takes `{url, text, jsonld, selected_hint}`.
    - `save` takes `{key}`. It calls `store.ensure_job(conn, key, "saved")` and `documents.prepare`, and returns `{"job_id"}`.

- [ ] **Step 1: Write failing tests**

```python
async def test_digest_calls_claude_once_then_serves_cache(ctx):
    ctx.runner = FakeRunner({"digest": [{"found": True, "posting": "P", "digest": {"title": "Dev"}}]})
    a = await digest.digest(ctx, URL, "page", [], None); b = await digest.digest(ctx, URL, "page", [], None)
    assert a["cached"] is False and b["cached"] is True and len(ctx.runner.calls) == 1

async def test_digest_prompt_wraps_page_text_and_includes_hint(ctx):
    ...; task, prompt, schema = ctx.runner.calls[0]
    assert '<data name="page">' in prompt and "4012345678" in prompt and schema is digest.DIGEST_SCHEMA

async def test_digest_caps_text_at_60000(ctx): ...         # prompt contains at most 60000 chars of page text
async def test_not_found_is_not_cached(ctx): ...
async def test_save_creates_saved_job_once(ctx): ...        # second save returns same job_id; status 'saved'
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/helper/test_digest.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement `tasks/digest.py`.** Its instructions follow the digest field rules in §6.1: the one-liner is under 15 words, at most 8 stack items, at most 5 items per list, a few words per item, and "not listed" for a missing salary, location or work mode. Register the handlers in `app` by importing the tasks package from `host.main`.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: digest task with cache and save handler`.

### Task 5: Extension scaffold, build, and helper install

**Files:**
- Create: `extension/package.json`, with scripts:
  - `build`: `node build.mjs`
  - `build:test`: `node build.mjs --test`
  - `check`: `tsc --noEmit`
- Create: `extension/tsconfig.json`, `extension/build.mjs`, `extension/manifest.json`, `extension/static/*`, `extension/src/shared/types.ts`
- Create: `scripts/make-extension-key.ps1`, `jobflow/helper/install.py`
- Modify: `jobflow/helper_cmds.py`. Add the `helper-install` command.
- Modify: `.gitignore`. Add `extension/node_modules/`, `extension/dist/`, `extension/test-dist/`.
- Test: `tests/helper/test_install.py`

**Interfaces:**
- **`manifest.json`.** MV3, named "Job Copilot".
  - `permissions`: `["sidePanel", "nativeMessaging", "storage", "tabs", "webNavigation"]`
  - `host_permissions`: `["<all_urls>"]`
  - `background.service_worker`: `"background.js"`
  - `content_scripts`: `[{matches: ["<all_urls>"], js: ["content.js"], all_frames: true, run_at: "document_idle"}]`
  - `side_panel.default_path`: `"panel.html"`
  - `action`: an icon only
  - `key`: the public key written by `make-extension-key.ps1`
- **`make-extension-key.ps1`.** Generates an RSA-2048 key with .NET (`[System.Security.Cryptography.RSA]::Create(2048).ExportSubjectPublicKeyInfo()`), writes its base64 into `manifest.json` `key`, and discards the private key. The script is run once; the public key is committed.
- **`build.mjs`.** esbuild with IIFE format and target `chrome120`.
  - `src/background.ts` → `dist/background.js`
  - `src/content/index.ts` → `dist/content.js`
  - `src/panel/panel.ts` → `dist/panel.js`
  - It also copies `manifest.json` and `static/*` into `dist/`.
  - With `--test`, it builds only `src/testing/dom-entry.ts` → `test-dist/dom.js`.
- **`types.ts`** exports the types used by every later TypeScript task:

```ts
export type FieldKind = "text"|"textarea"|"email"|"tel"|"number"|"date"|"select"|"radio"|"checkbox_group"|"checkbox"|"file"|"combobox"|"contenteditable";
export interface Field { id: string; frame: number; kind: FieldKind; label: string; section?: string; help?: string;
  required: boolean; value: string | string[] | boolean | null; maxlength?: number; options?: string[]; accept?: string; }
export type Source = "profile"|"answers"|"resume"|"inferred"|"drafted";
export interface PlanItem { id: string; action: "fill"|"ask_user"|"leave"; value?: string|string[]|boolean;
  source?: Source; reason?: string; question?: string; }
export interface FillResult { id: string; ok: boolean; got?: unknown; error?: string; }
export interface FixAction { do: "click"|"type"|"key"|"wait_for"|"choose"; selector: string; text?: string; key?: string; timeout_ms?: number; }
export interface HelperRequest { id: number; type: string; [k: string]: unknown; }
export interface HelperResponse { id: number; ok: boolean; result?: unknown; error?: string; code?: string; reset_at?: string; }
```

- **`install.extension_id(spki_der: bytes) -> str`.** Takes the first 32 hex characters of `sha256(der)` and maps each `0-f` to `a-p`.
- **`install.install(home: Path, manifest_key_b64: str, write_registry=winreg_writer) -> dict`.** It writes:
  - `data/native-host/jobcopilot-host.cmd`, which sets `JOBFLOW_HOME` and runs `"<venv python>" -m jobflow.helper`;
  - `data/native-host/com.jobcopilot.helper.json`:

    ```json
    {"name": "com.jobcopilot.helper", "description": "...", "path": "<cmd>", "type": "stdio",
     "allowed_origins": ["chrome-extension://<id>/"]}
    ```
  - a registry entry `HKCU\Software\Google\Chrome\NativeMessagingHosts\com.jobcopilot.helper`, whose default value is the manifest path;
  - and returns `{"extension_id", "manifest"}`.
- **`jf helper-install --json`** reads the key from `extension/manifest.json` and calls `install`.

- [ ] **Step 1: Write failing tests**

```python
def test_extension_id_known_vector():
    der = base64.b64decode(FIXED_TEST_KEY)            # a constant SPKI in the test file
    assert install.extension_id(der) == EXPECTED_ID   # computed once by hand from the algorithm, a-p only, len 32

def test_install_writes_manifest_cmd_and_registry(tmp_path):
    writes = []
    r = install.install(tmp_path, FIXED_TEST_KEY, write_registry=lambda k, v: writes.append((k, v)))
    m = json.loads(Path(r["manifest"]).read_text())
    assert m["allowed_origins"] == [f"chrome-extension://{EXPECTED_ID}/"] and m["type"] == "stdio"
    assert writes == [(r"Software\Google\Chrome\NativeMessagingHosts\com.jobcopilot.helper", r["manifest"])]
    assert "JOBFLOW_HOME" in Path(m["path"]).read_text()
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/helper/test_install.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `install.py` and the CLI command. Scaffold `extension/` and run `npm install --prefix extension typescript esbuild @types/chrome --save-dev`. Write `types.ts`, `build.mjs` and the manifest. Run `make-extension-key.ps1` once.
- [ ] **Step 4: Verify.**
  - `.venv/Scripts/python.exe -m pytest tests/helper/test_install.py -v`: PASS.
  - `npm --prefix extension run build`: `dist/` holds `manifest.json`, `background.js`, `content.js` and `panel.js`.
  - `npm --prefix extension run check`: no errors.
- [ ] **Step 5: Commit**: `feat: extension scaffold, build, fixed extension key, helper-install command`.

### Task 6: Posting detection and page text

**Files:**
- Create: `extension/src/content/sites.ts`, `extension/src/content/detect.ts`, `extension/src/content/pagetext.ts`, `extension/src/testing/dom-entry.ts`
- Create: `tests/ext/__init__.py`, `tests/ext/conftest.py`
- Create fixtures in `tests/fixtures/ext/`: `posting_jsonld.html`, `linkedin_search.html`, `indeed_viewjob.html`, `plain_article.html`
- Test: `tests/ext/test_detect.py`

**Interfaces:**
- **`sites.ts`** exports two lists:
  - `POSTING_PATTERNS: RegExp[]`: LinkedIn `/jobs/view/` or `currentJobId=`; Indeed `/viewjob` or `vjk=`; Glassdoor `/job-listing/` or `jl=`; `boards.greenhouse.io`, `job-boards.greenhouse.io`, `jobs.lever.co`, `jobs.ashbyhq.com`, `myworkdayjobs.com`, `icims.com/jobs`, `jobs.smartrecruiters.com`.
  - `APPLY_PATTERNS: RegExp[]`: `/apply`, `/application`, `smartapply.indeed.com`, LinkedIn's Easy Apply modal URL fragment, and Workday `/apply/`.
- **`detect.ts`:**
  - `isPosting(doc: Document, url: string): boolean`: true when there's `JobPosting` JSON-LD or a URL matches `POSTING_PATTERNS`;
  - `selectedHint(url: string): string | null`: the `currentJobId` or `vjk` value;
  - `watchUrl(cb: (url: string) => void): () => void`: polls `location.href` every 500 ms;
  - `isApplicationForm(root: Document): boolean`, implemented in Task 12.
- **`pagetext.ts`:**
  - `visibleMainText(doc: Document, cap = 60000): string`: visible text, with `nav`, `header`, `footer`, `aside`, `[role=navigation]` and `[role=banner]` cut first when over the cap;
  - `jsonLd(doc: Document): object[]`: every parsed `application/ld+json` block; invalid ones are skipped.
- **`dom-entry.ts`:** `window.__jc = {detect, pagetext, ...}`. Later tasks add their modules here.
- **`tests/ext/conftest.py`:**
  - A session fixture runs `npm --prefix extension run build:test`.
  - A `page_for(name, url="https://site.test/")` fixture routes `url` to `tests/fixtures/ext/<name>` (or `tests/fixtures/forms/<name>`), opens it, injects `extension/test-dist/dom.js`, and returns the page.
  - It reuses the Chromium launch pattern from `tests/test_fill.py`'s `context` fixture.

- [ ] **Step 1: Write failing tests**

```python
def test_jsonld_posting_detected(page_for):
    p = page_for("posting_jsonld.html"); assert p.evaluate("__jc.detect.isPosting(document, location.href)")
def test_linkedin_search_url_detected_with_hint(page_for):
    p = page_for("linkedin_search.html", "https://www.linkedin.com/jobs/search/?currentJobId=4012345678")
    assert p.evaluate("__jc.detect.selectedHint(location.href)") == "4012345678"
def test_plain_article_not_posting(page_for): ...           # False
def test_visible_text_drops_nav_footer_when_over_cap(page_for): ...   # cap=500: no nav/footer text, body text kept
def test_hidden_text_excluded(page_for): ...                # display:none text absent
def test_invalid_jsonld_skipped(page_for): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/ext/test_detect.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `sites.ts`, `detect.ts`, `pagetext.ts` and `dom-entry.ts`.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: posting detection and page text extraction`.

### Task 7: Service worker, side panel, and digest end to end

**Files:**
- Create: `extension/src/background.ts`, `extension/src/background/requests.ts`, `extension/src/background/tabs.ts`, `extension/src/content/index.ts`, `extension/src/panel/panel.ts`, `extension/static/panel.html`, `extension/static/panel.css`
- Test: `tests/ext/test_requests.py`. `dom-entry.ts` also exposes `RequestTracker` for this test.

**Interfaces:**
- **`requests.ts`:**
  ```ts
  class RequestTracker {
    send(type: string, payload: object, post: (m: HelperRequest) => void): Promise<unknown>;
    receive(m: HelperResponse): void;
    failAll(reason: string): void;
  }
  ```
  - `receive` resolves the matching request on `ok`. Otherwise it rejects with `Error(code + ": " + error)`, with `reset_at` attached.
  - `failAll` rejects every pending request.
- **`background.ts`:**
  - **Port:** `chrome.runtime.connectNative("com.jobcopilot.helper")`.
    - On disconnect: `failAll("helper_disconnected")`, panel state `connected: false`, and a reconnect after 2 s with backoff up to 30 s.
    - Messages with an `event` field are forwarded to the panel.
  - **Panel:** `chrome.sidePanel.setPanelBehavior({openPanelOnActionClick: true})`. A panel port named `"panel"` receives `TabState` for the active tab.
  - **Badge:** text `"•"` when the active tab has a digest and no panel port is connected.
  - **Messages from content scripts:**
    - `{kind: "page", url, text, jsonld, hint}`: sends `digest` to the helper and stores the result in the tab state.
    - Tab state is keyed by `tabId` and lives in `tabs.ts`.
- **`content/index.ts` (top frame only for now):**
  - On load, and on every `watchUrl` change, if `isPosting`: send `{kind: "page"}` with `visibleMainText` and `jsonLd`.
  - Per-site auto-digest settings (Task 21) can veto this. Until Task 21, the default is on.
- **`panel.ts`:**
  - **Digest view**, following the §6.1 sketch:
    - header (title · company);
    - the one-liner;
    - location · work mode · salary;
    - seniority · years · stack;
    - Must and Nice lines;
    - a ⚠ line built from restrictions and flags;
    - a **Save** button, which sends `save` and shows "Saved".
  - **Status line:** "Reading posting…" while waiting.
  - **Errors:** a usage-limit error shows "Claude usage limit reached — resets <reset_at>". "Helper not connected — run `jf helper-install`, then reload the extension" shows when `connected` is false.

- [ ] **Step 1: Write failing tests**

```python
def test_request_tracker_resolves_by_id(page_for): ...
def test_request_tracker_rejects_error_with_code(page_for): ...       # "usage_limit: ..." and reset_at kept
def test_request_tracker_rejects_pending_on_disconnect(page_for):
    r = page_for("plain_article.html").evaluate("""async () => { const t = new __jc.RequestTracker();
        const p = t.send('digest', {}, () => {}); t.failAll('helper_disconnected');
        try { await p; return 'resolved' } catch (e) { return e.message } }""")
    assert r == "helper_disconnected"
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/ext/test_requests.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the background, tabs, content index and panel.
- [ ] **Step 4: Verify.**
  - The tests pass.
  - `npm --prefix extension run check` reports no errors.
  - **Manual check, with the user:**
    1. Run `jf helper-install --json`.
    2. Load `extension/dist` unpacked at `chrome://extensions`.
    3. Open the side panel and open a LinkedIn posting.
    4. Expected: the digest shows within about 5 s, the LinkedIn search pane updates when another job is clicked, and Save creates a `saved` job (`jf list --status saved --json`).
- [ ] **Step 5: Commit**: `feat: service worker, side panel and job digest end to end`.

---

## Phase 2: Filling forms

### Task 8: Field snapshot

**Files:**
- Create: `extension/src/content/snapshot.ts`
- Create fixtures in `tests/fixtures/ext/`:
  - `greenhouse_iframe.html`: the form inside an `<iframe srcdoc>`;
  - `workday_step.html`: `data-automation-id` attributes, a `button[aria-haspopup=listbox]` dropdown whose `ul[role=listbox] li[role=option]` appears on click, and a date split into MM/DD/YYYY inputs;
  - `linkedin_easy_apply.html`: a `div[role=dialog]` with fieldset radios, a select, a text input and a Next button;
  - `indeed_apply.html`;
  - `react_select.html`: an `input[role=combobox]` whose options appear in a `div[role=listbox]` after typing, and whose value is accepted only on an option click;
  - `controlled_input.html`: an input that resets on blur unless a native-setter `input` event fired;
  - `login.html`: email and password;
  - `consent.html`: a checkbox labelled "I agree to the privacy policy";
  - `resume_parser.html`: a file input whose change handler sets `#first_name` to "PARSED";
  - `shadow_form.html`: fields inside an open shadow root.
- Test: `tests/ext/test_snapshot.py`. The existing `tests/fixtures/forms/lever_apply.html`, `ashby_apply.html` and `test_form.html` are also used.

**Interfaces:**
- Produces: `snapshotFields(doc: Document, frame: number): Field[]`.
  - It walks open shadow roots.
  - It skips fields that are hidden (zero size, `display:none`, `visibility:hidden`, `aria-hidden`) and disabled ones.
  - It writes `data-jc-id="<frame>:<n>"` on each field and reuses an existing ID on re-snapshot.
  - **Label precedence:** `<label for>` or a wrapping label, then `aria-labelledby`, then `aria-label`, then the fieldset legend (for radio and checkbox groups), then the nearest preceding text node within 3 ancestors.
  - **Grouping:** radios and checkboxes sharing a `name` or fieldset become one field with `options`.
  - **Comboboxes:** these are `role=combobox`, or inputs with `aria-autocomplete` or `aria-haspopup=listbox`. Options are read from an open listbox, or after one click-open and Escape when none is rendered.
  - Also exported: `hasPassword(doc): boolean`.

- [ ] **Step 1: Write failing tests**

```python
def test_lever_labels_kinds_required(page_for): ...        # e.g. {"label": "Full name", "kind": "text", "required": True} present
def test_radio_group_one_field_with_options(page_for):      # linkedin_easy_apply: 1 radio field, options == ["Yes", "No"]
def test_workday_dropdown_is_combobox_with_options(page_for): ...
def test_shadow_root_fields_found(page_for): ...
def test_hidden_and_disabled_skipped(page_for): ...
def test_ids_stable_across_snapshots(page_for): ...
def test_login_page_has_password(page_for): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/ext/test_snapshot.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `snapshot.ts` and expose it in `dom-entry.ts`.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: form field snapshot across frames and shadow roots`.

### Task 9: Widget handlers, fill and outlines

**Files:**
- Create: `extension/src/content/widgets.ts`, `extension/src/content/fill.ts`, `extension/src/content/mark.ts`
- Test: `tests/ext/test_fill.py`

**Interfaces:**
- **`fillField(field: Field, value: PlanItem["value"]): Promise<FillResult>`.** Dispatches by `kind`:
  - **Native inputs and textareas:** the prototype value setter, then `input`, `change` and `blur` events.
  - **Select:** match by option text. Exact first, then case-insensitive.
  - **Radio and checkbox groups:** click the matching option's label or input.
  - **Combobox:** focus, type the value with 40 ms per key, wait up to 2 s for a visible `[role=option]`, then click the first option whose text starts with the value or the value's first comma part. Escape if none.
  - **Contenteditable:** `textContent` plus an `input` event.
  - **Read-back:** after setting, compare the value to the target, using the selected option text for selects and the input value for comboboxes. `ok` is false when they differ.
- **Never touched**, returning `{ok: false, error: "refused"}`:
  - `kind === "checkbox"` whose label matches `/agree|consent|terms|privacy|acknowledge|certify/i`;
  - password inputs;
  - `type=submit` buttons and buttons whose text matches `/submit|next|continue|apply|send/i`. `fillField` never clicks buttons, except for the combobox option click.
- **`mark.ts`:** `outline(field, color: "green"|"amber"|"red")` outlines the field, or for groups the chosen option's container, using the Global Constraints colours. `scrollToField(id)` scrolls to a field.
- **`trackUserEdits()`:** records the IDs of fields the user typed into or clicked: trusted events whose `isTrusted` is true and that this script didn't dispatch. `userEdited(id): boolean` queries the record.

- [ ] **Step 1: Write failing tests**

```python
def test_controlled_input_keeps_value(page_for): ...       # value survives blur
def test_select_by_text(page_for): ...
def test_radio_choice(page_for): ...                         # linkedin_easy_apply "Yes" checked
def test_react_select_picks_option(page_for): ...           # react_select: displayed value == "Toronto, ON, Canada"
def test_workday_dropdown_choice(page_for): ...
def test_consent_checkbox_refused(page_for): ...            # ok False, error "refused", still unchecked
def test_password_refused(page_for): ...
def test_failed_readback_reports_not_ok(page_for): ...      # an input that rejects all values -> ok False
def test_user_edit_tracked(page_for): ...                   # page.fill() by Playwright (trusted) -> userEdited True
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/ext/test_fill.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the widgets, fill and mark modules, and expose them.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: generic widget handlers with read-back and outlines`.

### Task 10: Fill plan task

**Files:**
- Create: `jobflow/helper/tasks/fill_plan.py`
- Modify: `tests/helper/conftest.py`. Add `ctx_job`: a `ctx` whose home has run `jf init`, with a minimal profile, the Task 14-style fixture résumé copied to `data/resumes/resume.docx`, and one `applying` job with a `jd.md`.
- Test: `tests/helper/test_fill_plan.py`

**Interfaces:**
- **`FILL_SCHEMA`:** `{"items": [{id, action, value?, source?, reason?, question?}]}`. The action and source enums match `PlanItem` and `Source` in `types.ts`.
- **`async fill_plan(ctx, job_id: int, fields: list[dict]) -> list[dict]`.**
  - **Prompt inputs:**
    - `data_block("fields", json)`;
    - the profile YAML, `answers.yaml` and the EEO preferences;
    - the posting from `jd_path`;
    - the master résumé's text (from `resume.blocks.extract_blocks`, plain text joined);
    - the tailored résumé's text when `tailor.json` says ready;
    - the cover letter text if present.
  - **Instructions** follow §6.3 step 3, including the inference policy verbatim: "infer everything, and mark it".
  - **Code checks after Claude:**
    - A `fill` value for a select, radio or checkbox group that isn't among the field's `options` (exact match, or a case-insensitive unique match) becomes `ask_user`, with the question set to the label.
    - A consent-labelled checkbox (the same regex as Task 9) becomes `leave`.
    - Any field of `kind` password makes the whole result `[]`, with an error code of `not_application_form`.
    - A `fill` item with `source=inferred` and no `reason` gets the reason "inferred".
  - **Return:** the list, plus counts.
- **Handler:** `fill_plan` takes `{job_id, fields}` and returns `{"items", "counts": {"fill", "ask_user", "leave", "inferred", "drafted"}}`.

- [ ] **Step 1: Write failing tests**

```python
async def test_option_mismatch_becomes_ask_user(ctx_job): ...
async def test_consent_forced_to_leave(ctx_job): ...
async def test_password_field_aborts(ctx_job): ...           # raises/returns code not_application_form
async def test_inferred_without_reason_gets_default(ctx_job): ...
async def test_prompt_has_policy_and_data_blocks(ctx_job):
    ...; assert "infer everything" in prompt.lower() and '<data name="fields">' in prompt
async def test_counts(ctx_job): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/helper/test_fill_plan.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `tasks/fill_plan.py`. Until Task 14 lands, the master résumé text comes from a small `_resume_text(home)` that reads `word/document.xml` text. Task 14 replaces it with `blocks.extract_blocks`.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: fill plan task with inference policy and option/consent/password checks`.

### Task 11: Field fix

**Files:**
- Create: `extension/src/content/actions.ts`
- Modify: `jobflow/helper/tasks/fill_plan.py`. Add the `field_fix` handler.
- Test: `tests/ext/test_actions.py`; `tests/helper/test_fill_plan.py` gets extra cases.

**Interfaces:**
- **`FIX_SCHEMA`:** `{"actions": [FixAction]}`, at most 8 actions. `do` must be one of `click`, `type`, `key`, `wait_for` or `choose`. `timeout_ms` is at most 5000.
- **Handler `field_fix`:** takes `{job_id, field, html, target, attempts}`. `html` is capped at 8,000 characters by the content script; the helper truncates again. It returns `{"actions"}`.
- **`runActions(container: Element, actions: FixAction[]): Promise<void>`:**
  - every selector is resolved inside `container` only, using `container.querySelector`, plus the document only for `[role=listbox]` and `[role=option]` popups;
  - an action whose element is a submit or next button, a password field or a consent box is skipped;
  - `choose` clicks the `[role=option]` or `option` whose text equals `text`.
- **Driver in `fill.ts`:** `fixField(field, target)`:
  1. take `outerHTML` of the field's container (the nearest ancestor with more than one child, capped at 8k);
  2. call the helper `field_fix`;
  3. run the actions and read back;
  4. allow at most 2 rounds, then outline red.

- [ ] **Step 1: Write failing tests**

```python
def test_actions_operate_custom_dropdown(page_for): ...       # workday_step: click button, choose "Canada" -> read-back ok
def test_actions_never_click_submit(page_for): ...           # action targeting the Next button is skipped
def test_actions_scoped_to_container(page_for): ...          # selector matching outside container is ignored
async def test_field_fix_schema_rejects_unknown_verb(ctx_job): ...   # FakeRunner returns {"do":"eval"} -> ClaudeTaskError path
async def test_field_fix_truncates_html(ctx_job): ...        # prompt has at most 8000 chars of html
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/ext/test_actions.py tests/helper/test_fill_plan.py -v`. Expected: FAIL on the new tests.
- [ ] **Step 3: Implement** `actions.ts`, `fixField` and the handler.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: field fix - Claude-planned actions for fields that resist filling`.

### Task 12: Application session: linking, auto-fill, next pages

**Files:**
- Modify: `extension/src/content/detect.ts` (adds `isApplicationForm`), `extension/src/content/index.ts`, `extension/src/background.ts`, `extension/src/background/tabs.ts`, `extension/src/panel/panel.ts`
- Modify: `jobflow/helper/store.py` (adds `link_job`), `jobflow/helper/tasks/digest.py` (adds `link` and `start_application` handlers)
- Test: `tests/ext/test_session.py`, `tests/helper/test_link.py`

**Interfaces:**
- **`isApplicationForm(doc)`:**
  - true when `!hasPassword(doc)` and either of these holds:
    - at least 3 visible fields from `snapshotFields`, and (a file input or a `type=submit` button);
    - an `APPLY_PATTERNS` URL;
  - LinkedIn's Easy Apply `div[role=dialog]` containing fields counts.
- **Content script (every frame):**
  - When the frame holds an application form, it sends `{kind: "form", frame, url, fields}` and starts a `MutationObserver`.
  - The observer re-snapshots after a settle (no mutations for 1.5 s, capped at 10 s).
  - When the set of field IDs changes (a new page of a multi-step form), it sends `{kind: "form"}` again.
- **Background linking, per tab, in this order:**
  1. the digest of the tab's `openerTabId`;
  2. this tab's own digest;
  3. the helper's `link` (`{url, text}`), which uses `store.link_job` to match a saved or applying job by `fold(company)` and `fold(title)` appearing in the page text;
  4. otherwise, the helper runs `digest` on the application page.

  Once linked, it calls the helper's `start_application` (`{key}`), which calls `ensure_job(..., "applying")`, then `documents.prepare`, and returns `{job_id}`.
- **Apply click on a posting** (§6.2 step 2): on a page where `isPosting` is true, a capture-phase click on an `a` or `button` whose text matches `/apply/i` sends `{kind: "apply_clicked"}`. The background calls `start_application` with that tab's digest key, so tailoring starts before the form loads. The content script never blocks or alters the click.
- **Auto-fill on each `form` message:**
  1. if auto-fill is on for the site (Task 21; default on), call `fill_plan` with the union of fields from all frames;
  2. send each frame its items;
  3. the frame fills every item where `userEdited(id)` is false and outlines it, green or amber by `source` (`inferred` and `drafted` are amber);
  4. `ask_user` items go to the panel;
  5. failed fills run `fixField`.
- **Panel application view:**
  - "Applying for: <title> at <company>" with **Change**, which picks from saved jobs via `jobs_list` (Task 21; until then, hidden);
  - counts: filled, drafted or inferred, for you;
  - amber and red lists that scroll to each field;
  - each inferred item shows its reason;
  - a **Fill** button for when auto-fill is off.

- [ ] **Step 1: Write failing tests**

```python
def test_application_form_detection(page_for): ...           # lever/ashby/easy_apply True; login False; plain_article False
def test_refill_skips_user_edited_field(page_for):
    p = page_for("lever_apply.html"); p.fill("input[name=name]", "My Own")      # trusted user edit
    p.evaluate("__jc.fill.applyItems([{id: <name id>, action: 'fill', value: 'Other', source: 'profile'}])")
    assert p.input_value("input[name=name]") == "My Own"
def test_new_field_set_triggers_new_form_message(page_for): ...  # linkedin_easy_apply: swap step DOM -> 2 form messages
def test_apply_click_reported_and_not_blocked(page_for): ...     # posting_jsonld: click "Apply now" -> 1 apply_clicked, navigation still happens
async def test_start_application_calls_prepare(ctx): ...
def test_link_job_matches_saved_job_by_company_and_title(conn): ...
def test_start_application_moves_saved_to_applying(ctx): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/ext/test_session.py tests/helper/test_link.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the changes. `fill.applyItems(items)` is the per-frame entry point that the test calls.
- [ ] **Step 4: Verify.**
  - The tests pass.
  - `npm --prefix extension run check` reports no errors.
  - **Manual check:** open a real Greenhouse or Lever application. It fills within about 30 s, inferred fields are amber with reasons in the panel, and nothing is submitted.
- [ ] **Step 5: Commit**: `feat: application session - posting linking, auto-fill, multi-page refills that keep user edits`.

### Task 13: Questions and the answers bank

**Files:**
- Create: `jobflow/helper/tasks/answers.py`
- Modify: `extension/src/panel/panel.ts`, `extension/src/background.ts`
- Test: `tests/helper/test_answers.py`

**Interfaces:**
- **`save_answer(home, q: str, answer, kind: str, source: str, options: list[str] | None) -> None`.**
  - It normalizes `q` with `config.normalize_question`.
  - It updates the existing entry with the same normalized `q` and `scope: global`, merging `options_seen`. Otherwise it appends.
  - It writes with `config.save_answers`.
- **Handler `answer`:** takes `{job_id, field_id, question, answer, options}`. It saves with `kind: factual, source: user` and returns `{ok}`.
- **Panel:** each `ask_user` item renders as an input, or as options when the field has them. On submit, the panel sends `answer` and tells the field's frame to `fillField` it at once.

- [ ] **Step 1: Write failing tests**

```python
def test_answer_appends_new_entry(home): ...
def test_answer_updates_existing_entry(home):
    save_answer(home, "Are you legally authorized to work in Canada?", "Yes", "factual", "user", ["Yes","No"])
    save_answer(home, "are you legally authorized to work in canada", "No", "factual", "user", None)
    rows = config.load_answers(home / "data/answers.yaml"); assert len(rows) == 1 and rows[0].answer == "No"
def test_answer_keeps_other_scopes(home): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/helper/test_answers.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the handler and the panel questions UI.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: questions in the panel, saved once to the answers bank`.

---

## Phase 3: Résumé and cover letter

### Task 14: Résumé blocks

**Files:**
- Create: `jobflow/resume/__init__.py`, `jobflow/resume/blocks.py`
- Modify: `jobflow/helper/tasks/fill_plan.py`. Replace `_resume_text` with `blocks`.
- Test: `tests/resume/__init__.py`, `tests/resume/test_blocks.py`. A `docx` fixture is built in `tests/resume/conftest.py` with python-docx. It has:
  - a name and contact header;
  - a table-cell paragraph;
  - a `ListParagraph` bullet list;
  - a bold-label skills line;
  - a project heading with a hyperlink.

  Later résumé tasks add their fixtures to the same conftest. `tests/helper/conftest.py` imports the builder from it.

**Interfaces:**
- **`Block`:** a dataclass with these fields:
  - `id: str`, formatted `"p{para_index}.r{first}-{last}"`;
  - `para: int`, `runs: tuple[int, int]`, `text: str`;
  - `style: str`, `in_table: bool`, `list_id: str | None`;
  - `fmt: str`, a formatting signature: bold, italic, font, size.
- **`extract_blocks(path: Path) -> list[Block]`:**
  - paragraphs are taken in document order (body, then tables recursively, in order of appearance);
  - a block is a maximal group of adjacent direct-child text runs with the same `fmt`;
  - runs inside `w:hyperlink` are excluded from blocks.
- **`plain_text(path) -> str`:** each paragraph's full text, hyperlinks included, joined by newlines.
- **`apply_edits(src: Path, dst: Path, edits: dict[str, str], reorders: list[list[str]]) -> None`:**
  - the first run of each edited block gets the new text, and the block's other runs get `""`;
  - each `reorders` entry is a permutation of whole paragraphs that are bullets of the same `list_id`, applied by moving the paragraph XML elements;
  - it raises `ValueError` for an unknown block ID, or a reorder across lists.
- **`file_sha256(path) -> str`.**

- [ ] **Step 1: Write failing tests**

```python
def test_skills_line_splits_label_and_value(docx): ...        # 2 blocks, first bold "Languages: "
def test_hyperlink_not_a_block_but_in_plain_text(docx): ...
def test_table_cell_paragraphs_included(docx): ...
def test_edit_value_keeps_bold_label(docx, tmp_path):
    b = value_block("Languages"); apply_edits(docx, out, {b.id: "Python, Go"}, [])
    p = paragraph_of(out, "Languages"); assert p.runs[0].bold and p.runs[0].text == "Languages: " and p.text.endswith("Python, Go")
def test_edit_keeps_hyperlink(docx, tmp_path): ...
def test_reorder_bullets_within_list(docx, tmp_path): ...
def test_reorder_across_lists_raises(docx, tmp_path): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/resume/test_blocks.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `blocks.py`. Use `paragraph._p` and the run XML for in-order traversal.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: résumé block extraction and formatting-safe edits`.

### Task 15: Résumé map

**Files:**
- Create: `jobflow/resume/resume_map.py`
- Modify: `jobflow/helper_cmds.py`. Add `resume-map`, which runs `SdkRunner` through `asyncio.run`.
- Test: `tests/resume/test_resume_map.py`

**Interfaces:**
- **`MAP_SCHEMA`:** `{"blocks": [{"id", "editable": bool, "role": "summary"|"bullet"|"skills_value"|"locked"}]}`.
- **`async build_map(runner, resume: Path) -> dict`.** It returns `{"sha256", "blocks": {id: {"editable", "role", "text"}}}`. These are forced to locked in code, whatever Claude says:
  - blocks with bold formatting;
  - blocks in paragraph 0–2 (the name and contact lines);
  - blocks whose text contains a 4-digit year.
- **`load_map(home) -> dict | None`**, and **`is_current(map, resume) -> bool`**, which compares sha256.
- **`jf resume-map --json`:**
  - builds and writes `data/resume-map.yaml`;
  - prints `{"editable": [{"id", "role", "text"}], "locked": n}` for the user to confirm;
  - with `--set <id>=editable|locked`, adjusts one entry by hand.

- [ ] **Step 1: Write failing tests**

```python
async def test_bold_and_year_blocks_forced_locked(docx): ...
async def test_map_records_sha_and_is_current(docx, tmp_path): ...   # modify docx -> is_current False
def test_cli_set_overrides_entry(home): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/resume/test_resume_map.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the module and the CLI command.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS. Then run `jf resume-map --json` on the real résumé and show the user the editable list to confirm.
- [ ] **Step 5: Commit**: `feat: résumé map - which blocks tailoring may edit`.

### Task 16: PDF rendering

**Files:**
- Create: `jobflow/resume/render.py`
- Test: `tests/resume/test_render.py`

**Interfaces:**
- **`render_pdf(docx: Path, pdf: Path, timeout_s: int = 60, word=_word, office=_libreoffice) -> int`.** Returns the page count. A module-level lock serializes renders.
- **`_word(docx, pdf, timeout_s) -> int`.** Runs `powershell -NoProfile -Command` with a script that:
  - creates `New-Object -ComObject Word.Application` with `Visible=$false` and `DisplayAlerts=0`;
  - opens the document read-only;
  - prints `ComputeStatistics(2)`;
  - calls `ExportAsFixedFormat(pdf, 17)`;
  - closes without saving and quits.

  It raises `RenderError` on a non-zero exit or a timeout.
- **`_libreoffice(docx, pdf, timeout_s) -> int`.** Runs `soffice --headless --convert-to pdf --outdir <tmpdir>`, moves the output to `pdf`, and returns the page count from `pypdf.PdfReader`.
- **`RenderError(Exception)`.**

- [ ] **Step 1: Write failing tests**

```python
def test_render_falls_back_when_word_fails(tmp_path, docx):
    def bad_word(*a): raise RenderError("Word timed out")
    calls = []
    def fake_office(d, p, t): calls.append(d); p.write_bytes(b"%PDF"); return 1
    assert render.render_pdf(docx, tmp_path / "o.pdf", word=bad_word, office=fake_office) == 1 and calls
def test_render_raises_when_both_fail(tmp_path, docx): ...
@pytest.mark.skipif(not shutil.which("powershell") or not word_installed(), reason="needs Word")
def test_word_renders_fixture_one_page(tmp_path, docx): assert render.render_pdf(docx, tmp_path / "o.pdf") == 1
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/resume/test_render.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `render.py`.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS, including the Word test on this PC.
- [ ] **Step 5: Commit**: `feat: PDF rendering via Word with LibreOffice fallback`.

### Task 17: Tailoring pipeline

**Files:**
- Create: `jobflow/resume/tailor.py`
- Modify: `jobflow/helper/tasks/documents.py`. Replace the `prepare` stub, and add the `prepare`, `resume_diff` and `resume_revert` handlers.
- Modify: `tests/resume/conftest.py`. Add these fixtures:
  - `home_with_resume`: an initialised home, with the `docx` fixture as the master résumé, a current résumé map, and an `applying` job;
  - `fake_render`: monkeypatches `render.render_pdf` to write a stub PDF and return a scripted page count.
- Test: `tests/resume/test_tailor.py`

**Interfaces:**
- **`TAILOR_SCHEMA`:** `{"edits": [{"block_id", "new_text", "reason"}], "reorders": [[block_id...]]}`.
- **`FACTCHECK_SCHEMA`:** `{"unsupported": [{"block_id", "claim"}]}`.
- **`check_edits(map, edits, reorders, profile_text, original_text) -> tuple[list, list]`.** Returns `(kept, dropped)`, each dropped entry with a `why`. An edit is dropped when:
  - its block isn't editable;
  - its length changes by more than ±15%;
  - it contains a number (`\d+(?:[.,]\d+)?%?`) that doesn't appear in the original résumé or the profile.

  After that, if the total characters of the kept edits change by more than 10%, the largest edits are dropped until it's within 10%.
- **`async tailor(runner, home, job_id) -> dict`.** The pipeline:
  1. Refuse with `StaleMapError` when `resume_map.is_current` is false.
  2. Tailor call.
  3. `check_edits`.
  4. Fact-check call; drop the unsupported edits.
  5. `apply_edits` to `<job folder>/resume.docx`.
  6. `render_pdf` to `resume.pdf`.
  7. If the pages are more than the original's (counted once per résumé sha and cached in the map), ask one "shorten these edits" tailor call. If it's still longer, drop the longest edits one at a time and re-render.
  8. Write `<job folder>/tailor.json` with `{state: "ready", edits: [...{block_id, old, new, reason, reverted: false}], dropped, pages, pdf, docx}`.

  Any exception writes `{state: "failed", error}`.
- **Handlers:**
  - `prepare` takes `{job_id}`. It starts `tailor` as a background task unless `tailor.json` is `running` or `ready`, writes `{state: "running"}`, and emits `{"event": "resume_status", job_id, state, changes, error?}` when done.
  - `resume_diff` takes `{job_id}` and returns the `tailor.json` edits.
  - `resume_revert` takes `{job_id, block_id}`. It marks the edit reverted, re-applies the remaining edits from the master, re-renders, and emits `resume_status`.

- [ ] **Step 1: Write failing tests**

```python
def test_check_drops_locked_block_edit(): ...
def test_check_drops_new_number(): ...                         # "cut latency 40%" when 40 not in sources
def test_check_drops_over_15_percent_length_change(): ...
def test_check_trims_total_to_10_percent(): ...
async def test_tailor_refuses_stale_map(home_with_resume):
    (home / "data/resumes/resume.docx").write_bytes(changed_bytes)
    with pytest.raises(StaleMapError): await tailor.tailor(FakeRunner({}), home, job_id)
async def test_tailor_drops_factcheck_flags_and_writes_ready(home_with_resume, fake_render): ...
async def test_tailor_shrinks_when_pages_grow(home_with_resume): ...   # fake render returns 2 then 1
async def test_prepare_is_not_started_twice(ctx_job): ...
async def test_revert_rerenders_without_that_edit(ctx_job): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/resume/test_tailor.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `tailor.py` and the document handlers. Tailor instructions follow §6.4 step 3, and fact-check instructions follow step 5.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: résumé tailoring - edits, code checks, fact-check, page-count guard, revert`.

### Task 18: Résumé upload, parser restore, compare view

**Files:**
- Modify: `jobflow/helper/tasks/documents.py`. Add the `file` handler.
- Modify: `extension/src/content/fill.ts` (adds `attachFile` and the restore logic), `extension/src/background.ts`, `extension/src/panel/panel.ts`, `extension/src/content/index.ts`
- Also modify: `extension/src/content/sites.ts`, adding `WORKDAY_AUTOFILL`, the selector for Workday's "Autofill with Resume" step.
- Test: `tests/ext/test_upload.py`, `tests/helper/test_documents.py`

**Interfaces:**
- **Handler `file`:** takes `{job_id, which: "resume"|"cover", part: int}`. It returns `{name, mime, part, parts, b64}`, in parts of at most 700,000 base64 characters.
  - The résumé's `name` is `"<First> <Last> - Resume.pdf"`, or `.docx` when requested with `{format: "docx"}`.
  - A cover letter is named `"<First> <Last> - Cover Letter.pdf"`.
- **`attachFile(fieldId, name, mime, b64): Promise<FillResult>`.** Uses a `DataTransfer`, then dispatches `input` and `change`. It reads back `files[0].name`.
- **Résumé ordering, per §6.3 step 1:**
  - **Ready (`resume_status` ready) when the form arrives:** attach first, wait for the page to settle, then snapshot and fill.
  - **Not ready:** fill now, mark the résumé field red with "Tailored résumé in ~N s", and attach when `resume_status` says ready. After attaching, wait for the page to settle, then for every field whose current value differs from the value this script set (and that the user hasn't edited), set it again.
  - **Workday's autofill step:** the panel shows "Wait for the tailored résumé before continuing".
  - **Failed:** the panel shows the error with **Retry** (`prepare`) and **Use original résumé**. The latter sends `file` with `{which: "resume", original: true}`, which returns the master résumé rendered once to PDF.
  - The file field's `accept` decides docx vs pdf: if it accepts `.doc` or `.docx` and not `.pdf`, request docx.
- **Panel:** "Résumé: N changes [compare]". Compare lists old → new with the reason and a **Revert** button (`resume_revert`).

- [ ] **Step 1: Write failing tests**

```python
def test_attach_file_sets_name(page_for): ...
def test_restore_after_parser_overwrite(page_for):
    p = page_for("resume_parser.html"); p.evaluate("__jc.fill.applyItems([{id: <first_name>, action:'fill', value:'Amir', source:'profile'}])")
    p.evaluate("__jc.fill.attachResumeAndRestore(<file id>, 'R.pdf', 'application/pdf', btoa('%PDF'))")
    assert p.input_value("#first_name") == "Amir"
def test_restore_skips_user_edited(page_for): ...
async def test_file_handler_chunks_large_pdf(ctx_job): ...  # 1.2 MB pdf -> parts == 3 (base64 ~1.6M chars / 700k)
async def test_file_name_uses_profile_name(ctx_job): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/ext/test_upload.py tests/helper/test_documents.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the handler, `attachFile`, `attachResumeAndRestore` and the panel compare view.
- [ ] **Step 4: Verify.**
  - The tests pass.
  - **Manual check:** a real Greenhouse or Ashby application gets the tailored PDF, and fields the parser overwrote are restored.
- [ ] **Step 5: Commit**: `feat: tailored résumé upload with parser restore and compare/revert`.

### Task 19: Cover letter

**Files:**
- Create: `jobflow/resume/cover.py`
- Modify: `jobflow/helper/tasks/documents.py`. Add the `cover_letter` handler.
- Modify: `extension/src/panel/panel.ts`, `extension/src/content/index.ts`
- Modify: `tests/resume/conftest.py`. Add `home_job`: `home_with_resume`, plus a ready `tailor.json`.
- Test: `tests/resume/test_cover.py`

**Interfaces:**
- **`COVER_SCHEMA`:** `{"text": str}`.
- **`async write_cover(runner, home, job_id) -> str`.**
  - Inputs: the posting, the profile and the tailored résumé text.
  - Instructions follow §6.5: under 250 words, specific to the company and role, no clichés, no facts outside the profile and the master résumé.
  - A result of 250 words or more is retried once; a second miss raises `ClaudeTaskError`.
  - The result goes through the tailoring fact-check, applied to the whole letter. Any flagged claim triggers one rewrite call that removes it.
  - It writes `<job folder>/cover-letter.md`.
- **`cover_pdf(home, job_id) -> Path`.** Builds a docx from the master résumé's header paragraphs (copied: name and contact) plus the letter's paragraphs, then calls `render_pdf` to produce `cover-letter.pdf`.
- **Handler `cover_letter`:** takes `{job_id, mode: "text"|"file", regenerate?: bool, text?: str}`. When `text` is given, it saves the user's edit. It returns `{text}` for text mode, and `{ready: true}` for file mode, with the file then fetched via `file` (`which: "cover"`).
- **Triggers:**
  - The content script spots a cover letter field: a file input or textarea whose label matches `/cover\s*letter/i`. It requests `cover_letter` and fills the field, or attaches the file; the field is outlined amber.
  - The panel has **Write cover letter**, **Edit** (a textarea) and **Regenerate**.

- [ ] **Step 1: Write failing tests**

```python
async def test_cover_retries_when_over_250_words(home_job): ...
async def test_cover_factcheck_flag_triggers_rewrite(home_job): ...
def test_cover_pdf_has_resume_header(home_job, fake_render): ...   # docx first paragraph == profile name
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/resume/test_cover.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `cover.py`, the handler and the panel and content triggers.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: cover letters - drafted, fact-checked, delivered as text or PDF`.

---

## Phase 4: Recording

### Task 20: Submit capture and confirmation

**Files:**
- Create: `extension/src/content/submit.ts`, `jobflow/helper/tasks/record.py`
- Modify: `extension/src/content/index.ts`, `extension/src/background.ts`
- Test: `tests/ext/test_submit.py`, `tests/helper/test_record.py`

**Interfaces:**
- **`watchSubmit(cb: (values: Record<string, unknown>) => void)`.**
  - Listens in the capture phase for `click` on `button[type=submit]`, `input[type=submit]` or buttons whose text matches `/submit|send application|apply now/i`, and for `submit` events on forms.
  - Calls `cb` with the current value of every `data-jc-id` field.
  - It never calls `preventDefault`.
- **Background:**
  - Sends the helper `submitted` with `{job_id, url, values, sources}`. `sources` maps each field ID to the plan's `source` and the label, and records whether the user edited it.
  - On the tab's next page load, or a large DOM change within 30 s, it sends `confirm` with `{job_id, text: visibleMainText(cap 20000)}`.
- **Handler `submitted`:**
  - writes `<job folder>/answers-sent.json`;
  - for fields with `source=inferred` the user didn't edit, `save_answer(..., source="inferred")`;
  - for fields the user edited (or `ask_user` answers), `source="user"`;
  - for `drafted` free text, `kind="freetext", source="model-approved"`;
  - returns `{saved: n}`.
- **Handler `confirm`:**
  - `CONFIRM_SCHEMA` is `{"confirmed": bool}`;
  - when `true`, `set_status(applying → applied)` and the `applications` row are written, with `resume_variant` as the tailored PDF path and `cover_letter_path`;
  - then `commands.refresh_tracker(conn)`.
- **Handler `mark_applied`:** takes `{job_id}` and does the same as a `true` confirm. It backs the panel's **Mark applied** button.

- [ ] **Step 1: Write failing tests**

```python
def test_submit_click_captures_values_without_preventing(page_for): ...   # form submit event still fires
async def test_submitted_saves_inferred_and_user_sources(ctx_job): ...
async def test_confirm_true_marks_applied_and_records_paths(ctx_job): ...
async def test_confirm_false_keeps_applying(ctx_job): ...
async def test_mark_applied_from_saved(ctx_job): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/ext/test_submit.py tests/helper/test_record.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the changes.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: submit capture, confirmation detection, application record`.

### Task 21: My jobs, site settings, usage-limit pause

**Files:**
- Modify: `jobflow/helper/tasks/record.py`, `extension/src/panel/panel.ts`, `extension/src/background.ts`, `extension/src/content/index.ts`
- Test: `tests/helper/test_record.py`

**Interfaces:**
- **Handler `jobs_list`:**
  - takes `{status?: str}`;
  - returns the saved, applying and applied-or-later jobs, newest first, at most 200;
  - each row is `{id, company, title, status, applied_at, url}`.
- **Handler `job_update`:** takes `{job_id, status?, note?}`. It uses `db.set_status` (`TransitionError` → `bad_request`) and `db.add_note`, then `refresh_tracker`.
- **Handler `site_settings`:**
  - takes `{get: true}` or `{host, auto_digest?, auto_fill?}`;
  - stored in `data/site-settings.json` as `{host: {auto_digest: bool, auto_fill: bool}}`;
  - both default to true.
- **Usage limit:** the background keeps `pausedUntil` from any `usage_limit` error's `reset_at`, or one hour when it's missing. While paused, it skips auto-digest, and the panel shows the pause.
- **Panel:** a My jobs tab (list, outcome buttons, note box), a per-site Settings section for the active tab's host, and the Change picker from Task 12, now wired.

- [ ] **Step 1: Write failing tests**

```python
async def test_jobs_list_filters_and_orders(ctx): ...
async def test_job_update_bad_transition_is_bad_request(ctx): ...
async def test_site_settings_default_true_and_persist(ctx): ...
```

- [ ] **Step 2: Run them to make sure they fail.** Run `.venv/Scripts/python.exe -m pytest tests/helper/test_record.py -v`. Expected: FAIL on the new tests.
- [ ] **Step 3: Implement** the handlers and the panel views.
- [ ] **Step 4: Run the tests and make sure they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: My jobs view, per-site settings, pause on usage limit`.

---

## Phase 5: Cleanup and live check

### Task 22: Retire the old pipeline and rewrite the docs

**Files:**
- **Delete modules:**
  - `jobflow/sources/`, `jobflow/search.py`, `jobflow/fill.py`, `jobflow/forms/`;
  - from `jobflow/apply_cmds.py`: `cmd_form`, `cmd_packet`, `cmd_fill` and `browser_session`. Keep `cmd_answer` by moving it to `jobflow/commands.py`, then delete the file.
- **Delete from `jobflow/commands.py`:** `cmd_fetch`, `cmd_triage`, `cmd_companies`, `cmd_batch`, `cmd_score`, `cmd_shortlist`, `cmd_feedback` and their helpers.
- **Trim `jobflow/pipeline.py`** to what kept code imports: `norm_url`, `dedupe_key` and the `norm_*` helpers.
- **Delete agent and skills:** `.claude/agents/job-scorer.md`, and `.claude/skills/job-search`, `job-review`, `job-prepare`, `job-apply` and `job-schedule`.
- **Delete tests:** the tests that cover deleted code: `test_fetch`, `test_sources`, `test_aggregators`, `test_forms`, `test_fill`, `test_packet`, `test_score`, `test_pipeline`'s filter and prescore parts, and any parts of `test_review*`, `test_phase4`, `test_eeo_fallback` and `test_education_fields` that import deleted modules.
- **Modify `CLAUDE.md`**, rewritten for the new product:
  - installing (`pip install -e .`, `npm --prefix extension install`, then `run build`, `jf helper-install`, load unpacked, `jf resume-map`);
  - the kept commands table;
  - the rules from Global Constraints.
- **Modify skills:**
  - `.claude/skills/job-setup/SKILL.md`: add the `jf resume-map` confirmation step and the install steps.
  - `.claude/skills/job-add/SKILL.md`: unchanged unless it references deleted commands.
- **Modify `.claude/settings.json`**: drop the allow rules for deleted paths (`data/scoring/**`).

- [ ] **Step 1: Ask the user before deleting the daily scheduled `/job-search` task.** List it with `mcp__scheduled-tasks__list_scheduled_tasks` and delete it only on their yes.
- [ ] **Step 2: Delete** the code, skills and tests listed above.
- [ ] **Step 3: Verify.**
  - `.venv/Scripts/python.exe -m pytest -q`: all pass.
  - `.venv/Scripts/python.exe -m jobflow --help` lists only `init`, `check`, `add`, `list`, `show`, `set-status`, `note`, `stats`, `due`, `export`, `dashboard`, `answer`, `resume-map`, `helper-install` and `helper-selftest`.
  - `grep -r "jobflow.sources\|jobflow.forms\|jobflow.fill\|jobflow.search" jobflow tests` finds nothing.
- [ ] **Step 4: Commit**: `chore: retire feed search, scoring and script filler; docs for the extension`.

### Task 23: Live check with the user

- [ ] **Step 1:** Rebuild and reload: run `npm --prefix extension run build`, then reload the extension at `chrome://extensions`, then run `jf helper-selftest --json`.
- [ ] **Step 2: Apply to 3–5 real postings with the user.** Cover at least LinkedIn Easy Apply, Indeed Apply, one Greenhouse/Lever/Ashby form and one Workday form. For each, record:
  - the digest time;
  - the fill time per page;
  - the fields left red;
  - which inferred answers were wrong;
  - whether the résumé page count held;
  - whether the record was written.

  The user clicks Submit every time.
- [ ] **Step 3:** Fix each finding test-first, in the owning task's test file, with one commit per fix (`fix: live check - ...`).
- [ ] **Step 4:** Report the measurements to the user against the targets (digest within 5 s, page within 30 s).
