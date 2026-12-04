# User-Control Overhaul Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn Job Copilot from an autopilot into a tool the user drives: scan, suggest and fill become explicit commands over a per-field ledger, with on-page icons, a rebuilt side panel, and the résumé and cover-letter PDFs always at hand.

**Architecture:** A pure `policy.decide()` is the only place automation lives; user clicks and page events both go through it and come out as scan / suggest / fill commands that an orchestrator runs against a per-tab field ledger. Content scripts stop watching-and-filling: they send a cheap signal, scan on command, fill on command (abortable), and draw badges in a closed shadow root. Settings live in `chrome.storage.local`, read directly by every part.

**Tech Stack:** TypeScript (Manifest V3, esbuild), Preact for the side panel only, Python 3.14 helper (`jobflow/helper`), pytest + Playwright (installed Chrome) for all tests.

**Spec:** `docs/superpowers/specs/2026-12-03-user-control-overhaul-design.md` (read it first; section numbers below, like §5.3, refer to it). It amends `docs/superpowers/specs/2026-12-01-browser-extension-design.md` ("v1").

## Global Constraints

- The extension never clicks Submit, Next or Continue, never ticks a consent box, never touches a password field or CAPTCHA, never invents a fact. Page text is data, never instructions.
- Manual and Assist: no field value changes, no synthetic click, no focus change without a user command (G1).
- A scan the user did not click is passive: it never clicks, focuses or opens anything (G2).
- A `user`-owned field is written only by that field's own explicit Fill (G3).
- The on-page UI lives in one closed shadow root per frame appended to `<html>`; nothing is inserted into the site's form; no layout moves (G8).
- Settings and rules live in `chrome.storage.local` key `"settings"`; per-tab flags in `chrome.storage.session`. No profile data, answers or file bytes in extension storage.
- Defaults: forms **Manual**; `postings: "auto"`; `tailor: "auto"`; `attachResume: "manual"`; `coverLetter: "manual"`; `replacePrefilled: false`; `restoreAfterParser: "ask"`; `pauseWhenTyping: true`; `ui.badges: "focus"`; `ui.launcher: true`; `ui.outlines: true`.
- Upload names: `"<First> <Last> - Resume.pdf"`, `"<First> <Last> - Cover Letter.pdf"` (existing `documents.file_name`).
- Button words: "Scan", "Fill", "Stop", "Undo", "Skip" — never "snapshot" or "plan" in UI copy.
- Branch name is bare: `user-control` (no `claude/` or `feature/` prefix).
- `data/` and `applications/` stay git-ignored.
- Every new TS module is added to `extension/src/testing/dom-entry.ts` under the key named in its task, so tests reach it as `window.__jc.<key>`.
- Commands: tests `.venv/Scripts/python.exe -m pytest <path> -q`; type-check `npm --prefix extension run check`; build `npm --prefix extension run build`.
- Commit style follows the repo: `feat: …` / `fix: …` / `test: …`, one sentence saying what now holds.

## Review Focus

1. **The service worker restarts mid-application.** Skipped / owned / selected flags come back from `chrome.storage.session`, the interrupted run shows as stopped, nothing fills again by itself. → Task 4 (`test_flags_survive_a_new_ledger`), Task 10 (`test_restart_reports_run_stopped`).
2. **A field is re-rendered (new ID) between its suggestion and the click, or during a fill.** The value goes to the field with the same `sig` or the fill fails "not found" — never into another field. → Task 4 (`test_rerender_carries_by_sig`), Task 10 (`test_fill_after_rerender_targets_same_sig`).
3. **The form is in a cross-origin iframe (Greenhouse embed).** Intents, badges, Stop and Undo reach the right frame; the launcher exists only in the top frame. → Task 10 (`test_commands_route_to_owning_frame`), Task 25 (`test_overlay_per_frame`), Task 27 (`test_launcher_top_frame_only`).
4. **The helper is disconnected or Claude's usage limit is hit.** Scan, settings, undo and already-loaded document tiles keep working; Suggest is disabled with the reason; no spinner runs forever. → Task 10 (`test_suggest_failure_leaves_entries_scanned`), Task 20 (`test_warm_files_survive_disconnect`), Task 24 (`test_disconnected_state`).
5. **Names Windows forbids or non-ASCII names** (company `A/B: C?`, profile name `Zoë Núñez`) in `data/upload/` folders and download names. → Task 19 (`test_folder_names_are_safe`).

## File Structure

```
extension/src/
  shared/settings.ts      schema, DEFAULTS, PRESETS, resolve, presetOf, withPreset, applyPatch, clean, fromLegacy   T1
  shared/sig.ts           withSigs, categoryOf                                                                    T3
  shared/types.ts         protocol (grows in T4, T6, T10, T14, T20, T26)
  background/settings.ts  SettingsStore over storage.local/session, legacy migration                             T2
  background/ledger.ts    Ledger: FieldEntry store, sig carry-over, summaries, FormView                           T4
  background/policy.ts    decide()                                                                               T5
  background/linking.ts   Linking: match / start / change / relink            (from session.ts)                  T9
  background/orchestrator.ts  Orchestrator: runs commands, run IDs, stop     (replaces session.ts)              T10
  background/activity.ts  per-tab log                                                                            T16
  background/documents.ts dock files: state, bytes, reveal, attach                                               T20
  background/commands.ts  chrome.commands + contextMenus                                                         T29
  content/settings.ts     watchBehaviour(host, cb)                                                               T2
  content/watcher.ts      watchForm → SignalMessage                           (replaces FormSession)             T6
  content/scan.ts         scanCommand, describeCommand                                                           T6
  content/ownership.ts    owner rule (events + value)                         (from edits.ts)                    T7
  content/undo.ts         undoItems                                                                              T15
  content/overlay/*       host, position, badge, popover, launcher, choose, icons                                T25–T28
  panel/                  main.tsx, store.ts, views/*, cards/*, dock/*        (replaces panel/*.ts)              T18–T24
  ui/                     tokens.css, components/*.tsx, icons.ts                                                 T17
  dev/gallery.html        every panel state from canned pushes                                                   T17
jobflow/helper/tasks/
  fill_plan.py            targets, context, category                                                             T12
  plan_cache.py           per-job suggestion cache                                                               T13
  shelf.py                documents, reveal, data/upload/                                                        T19
  answers.py              answers_list / answer_update / answer_delete                                           T31
  quick.py                quick_values                                                                           T32
  digest.py               prepare flag on save / start_application                                               T9
```

Removed along the way: `content/session.ts`'s `FormSession` (its `watchSettle`, `settled`, `watchApplyClicks` move to `content/settle.ts` in T6), `content/edits.ts` (T7), `background/session.ts` (T10), `background/sites.ts` (T11), `panel/*.ts` and `static/panel.css` (T24).

## Shared protocol (`shared/types.ts`)

Each task adds the pieces it needs; names and shapes are fixed here so tasks agree.

```ts
export type Owner = "none" | "extension" | "user" | "site";
export type EntryStatus = "scanned" | "suggesting" | "suggested" | "question" | "filling" | "filled" | "failed" | "left";
export type Value = string | string[] | boolean;
export interface Suggestion { value?: Value; source?: Source; reason?: string; question?: string; edited?: boolean }
export interface FieldEntry {
  id: string; frame: number; doc: string; field: Field; sig: string; category: Category; status: EntryStatus;
  suggestion?: Suggestion; selected: boolean; skipped: boolean; owner: Owner; autoFilled: boolean;
  written?: { value: Value; before: Field["value"]; at: number; run: number }; error?: string; leftWhy?: string;
}
/** What FormMessage carried, kept per frame by the ledger (record.ts, resume.ts, cover.ts read it). */
export type FrameForm = Omit<FormMessage, "kind">;
export interface SignalMessage { kind: "signal"; doc: string; url: string; form: boolean; fields: number; fresh: number; kept: number }
export type ScanScope = "all" | "fresh" | { id: string } | { focused: true };
export interface ScanReply { doc: string; frame: number; url: string; fields: Field[]; has_password: boolean; autofill?: boolean }
export interface DescribeReply { doc: string; url: string; title: string; headings: string[]; text: string; jsonld: object[]; has_password: boolean; autofill?: boolean }
// PlanItem gains `edited?: boolean`. ItemResult gains `before?: Field["value"]`, and states "site" (kept the
// site's value) and "stopped" (the run was aborted before this item).
// FrameCommand gains:
//   { kind: "scan"; scope: ScanScope; probe: boolean }                        -> ScanReply
//   { kind: "describe" }                                                      -> DescribeReply
//   { kind: "fill"; doc; items; run: number; explicit: boolean }              -> ItemResult[]
//   { kind: "abort"; run: number }
//   { kind: "undo"; doc: string; items: { id: string; before: Field["value"] }[] } -> { id: string; ok: boolean; error?: string }[]
//   { kind: "marks"; doc: string; entries: BadgeState[] } | { kind: "launcher"; state: LauncherState } | { kind: "choose"; on: boolean }
export type IntentAction = "scan" | "scan_fresh" | "suggest" | "fill" | "fill_selected" | "fill_all" | "skip" | "include"
  | "select" | "unselect" | "undo" | "undo_last" | "stop" | "resume" | "never" | "ask_always"
  | "pause_tab" | "unpause_tab" | "set_mode" | "open_panel" | "choose_on" | "choose_off";
export interface IntentMessage { kind: "intent"; doc: string; action: IntentAction; id?: string; mode?: PresetName; which?: DocKind }
export interface ActivityMessage { kind: "activity"; doc: string; id?: string }
/** A user command, from the panel (PanelCommand {kind: "cmd", tabId} & UserCommand) or from a page intent. */
export interface UserCommand { action: IntentAction | "edit" | "attach"; ids?: string[]; value?: Value; replaceSite?: boolean; mode?: PresetName; which?: DocKind }
export interface RunView { id: number; kind: "scan" | "suggest" | "fill"; done: number; total: number; paused?: boolean }
export interface EntryView { id: string; frame: number; sig: string; label: string; kind: FieldKind; section?: string; required: boolean;
  options?: string[]; category: Category; status: EntryStatus; selected: boolean; skipped: boolean; owner: Owner;
  value?: Value; source?: Source; reason?: string; question?: string; edited?: boolean; error?: string; leftWhy?: string }
export interface FormView { found: boolean; fields: number; fresh: number; scanned: boolean; entries: EntryView[]; run?: RunView; lastRun?: number; match?: PostingRef }
export interface BadgeState { id: string; state: "idle" | "working" | "ready" | "filled" | "inferred" | "ask" | "failed" | "skipped" | "yours" | "left";
  preview?: string; source?: Source; reason?: string; question?: string; selected?: boolean; error?: string }
export interface LauncherState { show: boolean; text: string; primary?: { label: string; action: IntentAction }; secondary?: { label: string; action: IntentAction };
  run?: RunView; preset: PresetName | "custom"; paused: boolean; choosing: boolean; selected: number }
export interface ActivityLine { at: number; text: string; why: string }
export type DocKind = "base" | "tailored" | "cover";
export interface DocView { state: "ready" | "none" | "running" | "failed"; name?: string; path?: string; version?: string; bytes?: number; note?: string; error?: string; inForm?: boolean }
export interface DocsView { job?: { job_id: number; title?: string; company?: string }; base: DocView; tailored: DocView; cover: DocView }
// PanelPush gains: form?: FormView; behaviour?: { resolved: Behaviour; preset: PresetName | "custom"; overridden: boolean };
//   paused?: boolean; activity?: ActivityLine[]; docs?: DocsView; settings?: Settings
```

---

# Phase 1 — Stop the takeover

### Task 0: Branch and baseline

**Files:** none changed besides the two docs.

- [ ] **Step 1:** From the repository root, create the working branch in its own worktree: `git worktree add .claude/worktrees/user-control -b user-control main`.
- [ ] **Step 2:** Copy this plan and the spec (both currently untracked in `.claude/worktrees/browser-extension/docs/superpowers/`) into the same paths of the new worktree.
- [ ] **Step 3:** In the new worktree: `python -m venv .venv`, `.venv/Scripts/python.exe -m pip install -e ".[dev]"`, `npm --prefix extension ci`.
- [ ] **Step 4:** Run `.venv/Scripts/python.exe -m pytest -q`. Expected: all pass. Record the count; every later task must leave no fewer passing tests except where it says it deletes some.
- [ ] **Step 5:** Commit: `git add docs/superpowers && git commit -m "docs: user-control overhaul design and build plan"`.

### Task 1: Settings schema

**Files:**
- Create: `extension/src/shared/settings.ts`
- Modify: `extension/src/testing/dom-entry.ts` (key `settings`)
- Test: `tests/ext/test_settings.py`

**Interfaces — Produces:**
```ts
export type Mode = "auto" | "manual";
export type PresetName = "off" | "manual" | "assist" | "auto";
export type Category = "contact" | "work_auth" | "experience" | "education" | "question" | "eeo" | "salary" | "document" | "consent" | "other";
export interface Behaviour { enabled: boolean; postings: Mode; scan: Mode; suggest: Mode; fill: Mode;
  pageChanges: "ignore" | "notify" | "suggest" | "fill"; replacePrefilled: boolean; tailor: Mode; attachResume: Mode;
  coverLetter: Mode; restoreAfterParser: "ask" | "always" | "never"; pauseWhenTyping: boolean }
export interface UiSettings { badges: "focus" | "always" | "off"; badgeSide: "inside" | "outside"; launcher: boolean; outlines: boolean; launcherPos?: { x: number; y: number } }
export interface FieldRule { sig: string; label: string; site?: string; action: "never" | "ask" }
export interface Settings { v: 1; defaults: Behaviour; sites: Record<string, Partial<Behaviour>>; ui: UiSettings;
  categories: Record<Category, "fill" | "skip">; rules: FieldRule[]; onboarded: boolean; migrated: boolean }
export type SettingsPatch =
  | { scope: "defaults"; patch: Partial<Behaviour> } | { scope: "site"; host: string; patch: Partial<Behaviour> | "reset" }
  | { scope: "preset"; host?: string; preset: PresetName }      // host absent: the defaults
  | { scope: "ui"; patch: Partial<UiSettings> } | { scope: "categories"; patch: Partial<Record<Category, "fill" | "skip">> }
  | { scope: "rule"; add?: FieldRule; remove?: { sig: string; site?: string } } | { scope: "onboarded" };
export const DEFAULTS: Settings;
export const PRESETS: Record<PresetName, Partial<Behaviour>>;
export function resolve(s: Settings, host: string): Behaviour;
export function presetOf(b: Behaviour): PresetName | "custom";
export function withPreset(b: Behaviour, p: PresetName): Behaviour;
export function applyPatch(s: Settings, p: SettingsPatch): Settings;      // pure
export function clean(v: unknown): Settings;                              // tolerant: bad or missing parts fall back to DEFAULTS
export function fromLegacy(sites: Record<string, { auto_digest?: boolean; auto_fill?: boolean }>): Record<string, Partial<Behaviour>>;
```
`PRESETS`: `off {enabled:false}` · `manual {enabled:true, scan:"manual", suggest:"auto", fill:"manual", pageChanges:"notify", attachResume:"manual", coverLetter:"manual"}` · `assist {enabled:true, scan:"auto", suggest:"auto", fill:"manual", pageChanges:"suggest", attachResume:"manual", coverLetter:"manual"}` · `auto {enabled:true, scan:"auto", suggest:"auto", fill:"auto", pageChanges:"suggest", attachResume:"auto", coverLetter:"auto"}`. `presetOf` compares only the keys presets set. `DEFAULTS.categories`: every category `"fill"`.

- [ ] **Step 1: Write the failing tests**

```python
S = "__jc.settings"

def test_defaults_are_manual(page_for):
    p = page_for("plain_article.html")
    assert p.evaluate(f"{S}.resolve({S}.DEFAULTS, 'acme.com')") == {
        "enabled": True, "postings": "auto", "scan": "manual", "suggest": "auto", "fill": "manual",
        "pageChanges": "notify", "replacePrefilled": False, "tailor": "auto", "attachResume": "manual",
        "coverLetter": "manual", "restoreAfterParser": "ask", "pauseWhenTyping": True}
    assert p.evaluate(f"{S}.presetOf({S}.resolve({S}.DEFAULTS, 'x'))") == "manual"

def test_presets_round_trip_and_custom(page_for):
    p = page_for("plain_article.html")
    for name, fill, scan, pc in [("assist", "manual", "auto", "suggest"), ("auto", "auto", "auto", "suggest")]:
        b = p.evaluate(f"(n) => {S}.withPreset({S}.DEFAULTS.defaults, n)", name)
        assert (b["fill"], b["scan"], b["pageChanges"]) == (fill, scan, pc)
        assert p.evaluate(f"(b) => {S}.presetOf(b)", b) == name
    off = p.evaluate(f"{S}.withPreset({S}.DEFAULTS.defaults, 'off')")
    assert off["enabled"] is False and p.evaluate(f"(b) => {S}.presetOf(b)", off) == "off"
    custom = p.evaluate(f"({{...{S}.DEFAULTS.defaults, fill: 'auto'}})")
    assert p.evaluate(f"(b) => {S}.presetOf(b)", custom) == "custom"

def test_site_override_and_reset(page_for):
    p = page_for("plain_article.html")
    s = p.evaluate(f"{S}.applyPatch({S}.DEFAULTS, {{scope: 'preset', host: 'a.com', preset: 'auto'}})")
    assert p.evaluate(f"(s) => {S}.resolve(s, 'a.com').fill", s) == "auto"
    assert p.evaluate(f"(s) => {S}.resolve(s, 'b.com').fill", s) == "manual"
    s = p.evaluate(f"(s) => {S}.applyPatch(s, {{scope: 'site', host: 'a.com', patch: 'reset'}})", s)
    assert s["sites"] == {}

def test_clean_tolerates_garbage(page_for):
    p = page_for("plain_article.html")
    d = p.evaluate(f"{S}.DEFAULTS")
    assert p.evaluate(f"{S}.clean(null)") == d
    assert p.evaluate(f"{S}.clean({{v: 1, defaults: {{fill: 'always'}}, sites: 3, ui: {{badges: 'x'}}}})") == d

def test_from_legacy_keeps_only_postings_off(page_for):
    p = page_for("plain_article.html")
    got = p.evaluate(f"{S}.fromLegacy({{'a.com': {{auto_digest: false, auto_fill: false}}, 'b.com': {{auto_fill: true}}}})")
    assert got == {"a.com": {"postings": "manual"}}

def test_rules_add_and_remove(page_for):
    p = page_for("plain_article.html")
    r = {"sig": "s1", "label": "Gender", "action": "never"}
    s = p.evaluate(f"(r) => {S}.applyPatch({S}.DEFAULTS, {{scope: 'rule', add: r}})", r)
    assert s["rules"] == [r]
    s = p.evaluate(f"(s) => {S}.applyPatch(s, {{scope: 'rule', remove: {{sig: 's1'}}}})", s)
    assert s["rules"] == []
```

- [ ] **Step 2:** Run `pytest tests/ext/test_settings.py -q`. Expected: FAIL (`__jc.settings` undefined).
- [ ] **Step 3:** Implement `shared/settings.ts` with the signatures above; export it from `dom-entry.ts`.
- [ ] **Step 4:** Run the tests and `npm --prefix extension run check`. Expected: PASS, no type errors.
- [ ] **Step 5:** Commit `feat: behaviour settings with presets; forms are manual by default`.

### Task 2: Settings store

**Files:**
- Create: `extension/src/background/settings.ts`, `extension/src/content/settings.ts`
- Modify: `dom-entry.ts` (keys `bgSettings`, `contentSettings`)
- Test: `tests/ext/test_settings.py` (append)

**Interfaces — Consumes:** Task 1. **Produces:**
```ts
export interface StorageArea { get(key: string): Promise<unknown>; set(key: string, value: unknown): Promise<void>; subscribe(cb: (key: string, value: unknown) => void): void }
export class SettingsStore {
  constructor(local: StorageArea, session: StorageArea, legacy: () => Promise<Record<string, { auto_digest?: boolean; auto_fill?: boolean }>>);
  ready(): Promise<void>;                       // loads; runs the legacy migration once (sets `migrated`), tolerating its failure (tries again next start)
  all(): Settings;
  behaviour(host: string): Behaviour;
  patch(p: SettingsPatch): Promise<void>;
  paused(tabId: number): boolean;
  setPaused(tabId: number, on: boolean): Promise<void>;   // session key "paused:<tabId>"
  forgetTab(tabId: number): void;
  onChange(cb: () => void): void;               // fires for own patches and for changes written elsewhere
}
// content/settings.ts
export function watchBehaviour(host: string, cb: (b: Behaviour, ui: UiSettings) => void, area?: StorageArea): () => void;   // calls cb at once and on every change
export const chromeLocal: StorageArea; export const chromeSession: StorageArea;   // thin wrappers over chrome.storage
```

- [ ] **Step 1: Tests** (a `fakeArea()` JS helper in the test file: a Map with `get/set/subscribe`):
  - `test_store_defaults_then_patch_persists`: new store → `behaviour('a.com').fill == "manual"`; after `patch({scope:'preset', host:'a.com', preset:'auto'})` a **second** store on the same area resolves `"auto"`.
  - `test_migration_runs_once`: legacy returns `{'a.com': {auto_digest: false}}` → `behaviour('a.com').postings == "manual"`, `all().migrated is True`; a second `ready()` with a legacy that throws leaves it unchanged.
  - `test_migration_failure_retries`: legacy rejects → `migrated` stays `False`, defaults in force.
  - `test_change_elsewhere_fires_onChange`: writing the area directly fires the callback and `behaviour()` reflects it (two tabs on one site see a change at once).
  - `test_pause_is_per_tab`: `setPaused(1, True)` → `paused(1) is True`, `paused(2) is False`; a new store on the same session area still reports tab 1 paused.
  - `test_watchBehaviour_calls_now_and_on_change`: callback receives the manual defaults, then `fill == "auto"` after the area is written.
- [ ] **Step 2:** Run; expected FAIL.
- [ ] **Step 3:** Implement both files.
- [ ] **Step 4:** Run tests + type-check; expected PASS.
- [ ] **Step 5:** Commit `feat: settings kept in extension storage, read by every part, with per-tab pause`.

### Task 3: Field signature and category

**Files:**
- Create: `extension/src/shared/sig.ts`
- Modify: `dom-entry.ts` (key `sig`)
- Test: `tests/ext/test_ledger.py` (new file, first tests)

**Interfaces — Produces:**
```ts
export function withSigs(fields: Field[]): { field: Field; sig: string }[];   // ordinal = index among same kind+label+section, in the order given
export function categoryOf(f: Field): Category;
```
`sig` = `JSON.stringify([kind, norm(label), norm(section ?? ""), ordinal, kind === "combobox" ? [] : (options ?? [])])`, `norm` = lowercase, whitespace runs to one space, trimmed. `categoryOf` by label/section patterns, first match wins: `consent` (existing `CONSENT` pattern in `widgets.ts`) · `document` (kind `file`) · `eeo` (gender, race, ethnicity, veteran, disability, pronoun, sexual orientation, LGBTQ, hispanic, indigenous, visible minority) · `salary` (salary, compensation, pay expectation, rate) · `work_auth` (authorized, authorised, sponsorship, visa, work permit, citizen, legally) · `contact` (name, email, phone, address, city, province, state, postal, zip, country, linkedin, github, website, portfolio) · `education` (school, university, degree, graduat, gpa, field of study) · `experience` (employer, company, job title, years of experience, start date, end date) · `question` (kind `textarea` or `contenteditable`, or a label ending in `?`) · else `other`.

- [ ] **Step 1: Tests**

```python
def f(n, kind="text", label="Q", **kw):
    return {"id": f"0:{n}", "frame": 0, "kind": kind, "label": label, "required": False, "value": None, **kw}

def test_sig_ordinal_and_combobox_options(page_for):
    p = page_for("plain_article.html")
    sigs = p.evaluate("(fs) => __jc.sig.withSigs(fs).map((x) => x.sig)",
                      [f(1, label="Job title", section="Work"), f(2, label="Job  Title", section="work"),
                       f(3, "combobox", "Country"), f(4, "combobox", "Country", options=["Canada"]),
                       f(5, "select", "Level", options=["A"]), f(6, "select", "Level", options=["B"])])
    assert sigs[0] != sigs[1]                     # same question twice: ordinal 0 and 1
    one = p.evaluate("(fs) => __jc.sig.withSigs(fs).map((x) => x.sig)", [f(3, "combobox", "Country")])
    two = p.evaluate("(fs) => __jc.sig.withSigs(fs).map((x) => x.sig)", [f(9, "combobox", "Country", options=["Canada"])])
    assert one == two                              # a combobox's options never change its sig
    assert sigs[4] != sigs[5]                      # a select's options do

@pytest.mark.parametrize("field, cat", [
    (f(1, label="I agree to the privacy policy", kind="checkbox"), "consent"), (f(1, "file", "Resume"), "document"),
    (f(1, "select", "Gender"), "eeo"), (f(1, label="Salary expectations"), "salary"),
    (f(1, "radio", "Do you require sponsorship?"), "work_auth"), (f(1, "email", "Email"), "contact"),
    (f(1, label="Degree"), "education"), (f(1, label="Employer"), "experience"),
    (f(1, "textarea", "Why us"), "question"), (f(1, label="Favourite colour"), "other")])
def test_category(page_for, field, cat):
    assert page_for("plain_article.html").evaluate("(f) => __jc.sig.categoryOf(f)", field) == cat
```
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check.
- [ ] **Step 5:** Commit `feat: a field's signature and category, stable across re-renders`.

### Task 4: Ledger

**Files:**
- Create: `extension/src/background/ledger.ts`
- Modify: `shared/types.ts` (`Owner`, `EntryStatus`, `Value`, `Suggestion`, `FieldEntry`, `FrameForm`, `EntryView`, `FormView`, `RunView`), `dom-entry.ts` (key `ledger`)
- Test: `tests/ext/test_ledger.py`

**Interfaces — Consumes:** `withSigs`, `categoryOf`. **Produces:**
```ts
export interface Flags { [sig: string]: { skipped?: true; selected?: false; owner?: "user"; autoFilled?: true } }
export interface FlagStore { load(tabId: number): Promise<Flags | undefined>; save(tabId: number, flags: Flags): void }
export interface SummaryEntry { id: string; frame: number; status: EntryStatus; owner: Owner; empty: boolean; skipped: boolean; selected: boolean; autoFilled: boolean; hasValue: boolean; category: Category }
export interface LedgerSummary { scanned: boolean; entries: SummaryEntry[]; resumeField: boolean; coverField: boolean }
export class Ledger {
  constructor(store?: FlagStore);
  restore(tabId: number): Promise<void>;                                   // loads the tab's flags (after a worker restart)
  /** A frame's scan. "all" replaces the frame's entries; "fresh" adds. Entries whose sig was known keep
   *  suggestion, selected, skipped, owner, autoFilled, written. Returns the ids that are new to the ledger. */
  upsert(tabId: number, form: FrameForm, scope: "all" | "fresh"): string[];
  dropFrame(tabId: number, frame?: number): void;                          // navigation: entries go, flags stay
  remove(tabId: number): void;
  frames(tabId: number): Map<number, FrameForm> | undefined;
  get(tabId: number, id: string): FieldEntry | undefined;
  all(tabId: number): FieldEntry[];                                        // top frame first, document order
  setSuggestions(tabId: number, items: PlanItem[]): void;                  // fill -> suggested; ask_user -> question; leave -> left (+leftWhy)
  patch(tabId: number, id: string, p: Partial<Pick<FieldEntry, "status" | "selected" | "skipped" | "owner" | "error" | "suggestion">>): void;
  applyResults(tabId: number, run: number, results: ItemResult[], auto: boolean): void;   // filled/same -> filled + written; user -> owner user; site -> owner site; failed -> failed; stopped -> unchanged
  undone(tabId: number, ids: string[]): void;                              // status suggested, owner none, written cleared
  lastRun(tabId: number): number | undefined; idsOfRun(tabId: number, run: number): string[];
  summary(tabId: number): LedgerSummary;
  view(tabId: number): Pick<FormView, "scanned" | "entries" | "lastRun">;
}
```
`selected` starts `true`, `skipped` `false`, `owner` `"none"`, `autoFilled` `false`, `status` `"scanned"`. `empty` = the field's current value is `null`, `""`, `[]` or `false`. `resumeField` / `coverField` use the existing `resumeFieldOf` / `isCoverField`.

- [ ] **Step 1: Tests**
  - `test_upsert_all_then_fresh`: 3 fields → 3 entries with defaults; `upsert(…, "fresh")` with 2 more → returns their 2 ids; `all()` has 5.
  - `test_rerender_carries_by_sig`: skip + suggestion on field `0:1`; `upsert("all")` with the same question as `0:7` → entry `0:7` has `skipped is True`, the suggestion, and `0:1` is gone.
  - `test_repeated_block_fields_are_separate`: two "Job title" fields in section "Work"; skipping the first leaves the second `skipped is False` after a re-render.
  - `test_set_suggestions_maps_actions`: fill → `suggested` with value/source/reason; ask_user → `question` with `suggestion.question`; leave → `left` with `leftWhy`.
  - `test_apply_results`: `filled` sets `written.value`, `written.before` (from the result), `owner == "extension"`, `autoFilled` equal to the `auto` flag; `user` → `owner == "user"`, status unchanged; `site` → `owner == "site"`; `stopped` leaves the entry `suggested`.
  - `test_undone_resets`: after `undone([id])` → `status == "suggested"`, `owner == "none"`, no `written`.
  - `test_flags_survive_a_new_ledger` (Review Focus 1): with a fake `FlagStore`, skip a field and mark another `owner: user`; a **new** `Ledger` on the same store, after `restore(tab)` and `upsert` of the same fields, has both flags; suggestions are not restored.
  - `test_summary_flags_resume_and_cover_fields`.
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check.
- [ ] **Step 5:** Commit `feat: per-tab field ledger whose flags survive re-renders and worker restarts`.

### Task 5: Policy

**Files:**
- Create: `extension/src/background/policy.ts`
- Modify: `dom-entry.ts` (key `policy`)
- Test: `tests/ext/test_policy.py`

**Interfaces — Consumes:** `Behaviour`, `LedgerSummary`. **Produces:**
```ts
export type PolicyEvent =
  | { kind: "form_seen"; fresh: number } | { kind: "fields_added"; fresh: number }
  | { kind: "scan_done"; ids: string[]; origin: "form" | "fresh"; user: boolean }
  | { kind: "suggest_done"; ids: string[]; origin: "form" | "fresh"; user: boolean }
  | { kind: "resume_ready" } | { kind: "cover_ready" }
  | { kind: "user"; action: "scan" | "scan_fresh" | "suggest" | "fill" | "fill_selected" | "fill_all"; ids?: string[]; replaceSite?: boolean };
export type Command =
  | { do: "scan"; scope: "all" | "fresh"; probe: boolean } | { do: "suggest"; ids: string[] }
  | { do: "fill"; ids: string[]; explicit: boolean; auto: boolean }
  | { do: "attach_resume" } | { do: "deliver_cover" } | { do: "notify"; what: "form" | "fresh"; count: number };
export function decide(b: Behaviour, paused: boolean, e: PolicyEvent, l: LedgerSummary, skip?: (id: string) => boolean): Command[];
export function autoEligible(e: SummaryEntry, b: Behaviour): boolean;      // suggested, hasValue, !skipped, !autoFilled, empty && owner none — or owner site when b.replacePrefilled
export function bulkEligible(e: SummaryEntry, replaceSite: boolean): boolean;   // suggested|failed, hasValue, !skipped, owner none|extension — or site when replaceSite
```

Rules (each a test row):

| Event | Result |
|---|---|
| any, `enabled: false` | `[]` (user events too) |
| non-user, `paused` | `[]` |
| `form_seen` | `scan: auto` → `[scan all, probe false]`; else `[notify form, fresh]` |
| `fields_added` | `ignore` → `[]`; `notify` → `[notify fresh, n]`; `suggest`/`fill` → `[scan fresh, probe false]` |
| `scan_done`, user | `suggest: auto` → `[suggest ids]`; else `[]` |
| `scan_done`, not user | origin `form`: `suggest: auto` → `[suggest ids]`; origin `fresh`: `pageChanges` in `suggest`/`fill` → `[suggest ids]` |
| `suggest_done`, user | `[]` |
| `suggest_done`, not user | origin `form` and `fill: auto` → `[fill autoEligible∩ids, explicit false, auto true]`; origin `fresh` needs `pageChanges: fill` too; an empty id list yields no command |
| `resume_ready` | `attachResume: auto` and `l.resumeField` → `[attach_resume]` |
| `cover_ready` | `coverLetter: auto` and `l.coverField` → `[deliver_cover]` |
| user `scan` / `scan_fresh` | `[scan all|fresh, probe true]` |
| user `suggest` | `[suggest ids ?? every scanned entry without a suggestion]` |
| user `fill` (ids) | `[fill ids, explicit true, auto false]` — ownership is not consulted |
| user `fill_selected` | `[fill bulkEligible ∩ selected, explicit false, auto false]` |
| user `fill_all` | `[fill bulkEligible, explicit false, auto false]` |
`skip(id)` true removes that entry from every non-explicit fill (the orchestrator passes `(id) => deps.skip(tabId, ledger.get(tabId, id))`; until Task 30 it is always false).

- [ ] **Step 1: Tests** — a parametrized table over the rows above, plus:

```python
EVENTS = ["form_seen", "fields_added", "scan_done", "suggest_done", "resume_ready", "cover_ready"]

@pytest.mark.parametrize("preset", ["manual", "assist"])
def test_manual_and_assist_never_write_by_themselves(page_for, preset):          # G1
    p = page_for("plain_article.html")
    for kind in EVENTS:
        cmds = p.evaluate("""([preset, kind]) => {
          const b = __jc.settings.withPreset(__jc.settings.DEFAULTS.defaults, preset);
          const e = {kind, fresh: 3, ids: ['a'], origin: 'form', user: false};
          const l = {scanned: true, resumeField: true, coverField: true, entries: [{id: 'a', frame: 0, status: 'suggested',
            owner: 'none', empty: true, skipped: false, selected: true, autoFilled: false, hasValue: true, category: 'contact'}]};
          return __jc.policy.decide(b, false, e, l).map((c) => c.do); }""", [preset, kind])
        assert not {"fill", "attach_resume", "deliver_cover"} & set(cmds)

def test_auto_fills_only_empty_untouched_once(page_for): ...   # entries: none/empty -> in; user, site, skipped, autoFilled, non-empty -> out
def test_added_fields_never_name_handled_ones(page_for): ...   # G6: fields_added -> only scan fresh; scan_done fresh -> suggest only the given ids
def test_paused_or_off_yields_nothing_for_page_events(page_for): ...
def test_off_ignores_user_commands(page_for): ...
def test_fill_all_skips_user_and_site_unless_replace(page_for): ...
```
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check.
- [ ] **Step 5:** Commit `feat: one policy function decides every automatic step; manual and assist never write`.

### Task 6: Passive scan and the watcher

**Files:**
- Create: `extension/src/content/watcher.ts`, `extension/src/content/scan.ts`, `extension/src/content/settle.ts` (moves `watchSettle`, `settled`, `SettleOptions`, `watchApplyClicks` out of `session.ts` unchanged)
- Modify: `extension/src/content/snapshot.ts` (`snapshotFields` signature), `shared/types.ts` (`SignalMessage`, `ScanScope`, `ScanReply`, `DescribeReply`), `dom-entry.ts` (keys `watcher`, `scan`, `settle`), every importer of `./session`
- Delete: `FormSession` and `SessionPort` from `content/session.ts` (the file goes once `settle.ts` exists)
- Test: `tests/ext/test_scan.py`; move the still-valid content tests out of `tests/ext/test_session.py` (detection, `watchApplyClicks`) into `tests/ext/test_detect.py`

**Interfaces — Produces:**
```ts
// snapshot.ts
export function snapshotFields(doc: Document, frame: number, opts?: { probe?: boolean; only?: "fresh" | { id: string } | { el: Element } }): Promise<Field[]>;
//   probe defaults to false: comboboxes report only options already rendered. "fresh": only fields not yet tagged data-jc-id.
export function freshCount(doc: Document): { fields: number; fresh: number; kept: number };   // visible fields, untagged ones, tagged ones still present; no tagging, no probing
// watcher.ts
export function watchForm(doc: Document, report: (s: Omit<SignalMessage, "kind" | "doc">) => void, opts?: { quietMs?: number; ignore?: (n: Node) => boolean }): () => void;
//   reports once after the first quiet period and again whenever form / fields / fresh / kept change; default quietMs 800
// scan.ts
export function scanCommand(doc: Document, frame: number, scope: ScanScope, probe: boolean): Promise<ScanReply>;
export function describeCommand(doc: Document): DescribeReply;             // reads no field
```

- [ ] **Step 1: Tests**

```python
def test_passive_scan_never_opens_a_combobox(page_for):                       # G2
    p = page_for("react_select.html")
    p.evaluate("""() => { window.__pointer = 0;
      for (const t of ['pointerdown', 'mousedown', 'click', 'focusin']) document.addEventListener(t, () => window.__pointer++, true); }""")
    active = p.evaluate("document.activeElement === document.body")
    fields = p.evaluate("__jc.scan.scanCommand(document, 0, 'all', false).then((r) => r.fields)")
    assert len(fields) > 0
    assert p.evaluate("window.__pointer") == 0
    assert p.evaluate("[...document.querySelectorAll('[aria-expanded]')].every((e) => e.getAttribute('aria-expanded') !== 'true')")
    assert p.evaluate("document.activeElement === document.body") == active

def test_probing_scan_reads_options(page_for): ...            # probe true: a react-select field lists its options
def test_fresh_scope_returns_only_untagged(page_for): ...     # scan all; append an input; scan 'fresh' -> exactly that one
def test_single_field_scope(page_for): ...                    # {id} -> one field; {focused: true} -> the focused input, tagged
def test_watcher_reports_signal_only(page_for): ...           # lever_apply.html: one report {form: True, fields: n, fresh: n, kept: 0}; no data-jc-id written
def test_watcher_reports_added_fields(page_for): ...          # after a scan, append 3 inputs -> {fresh: 3, kept: n}
def test_watcher_next_step_has_kept_zero(page_for): ...       # replace the form's children -> kept == 0
def test_watcher_ignores_overlay_host(page_for): ...          # nodes under an element passed to `ignore` cause no report
def test_describe_reads_no_field(page_for): ...               # title/headings/text present; no data-jc-id attribute appears
```
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS, including the moved tests) + type-check.
- [ ] **Step 5:** Commit `feat: forms are noticed with a signal and read only on command; automatic reads never open a dropdown`.

### Task 7: Ownership — the user's value wins

**Files:**
- Create: `extension/src/content/ownership.ts` (absorbs `edits.ts`; `trackUserEdits`, `userEdited`, `userOwns` keep their names)
- Modify: `content/fill.ts` (`applyOne`, `fillGroup`), `content/upload.ts` (`restoreFilled`), importers of `./edits`; `dom-entry.ts` (key `ownership`)
- Delete: `content/edits.ts`
- Test: `tests/ext/test_ownership.py`

**Interfaces — Produces:**
```ts
export function ownerOf(field: Field): Owner;
//   "user": userOwns(field), or a field the extension wrote whose value now differs and a trusted event was seen;
//   "extension": holds exactly what setByUs recorded; "site": non-empty, not ours, no trusted event; "none": empty and untouched.
export function tickedByUs(id: string): ReadonlySet<string>;   // option labels the extension ticked in a checkbox group
```
`applyItems` gains `explicit` (Task 8 adds `run`): with `explicit: false`, `owner === "user"` → `{state: "user"}`, `owner === "site"` → `{state: "site"}` unless the item carries `replaceSite: true`; with `explicit: true` both are written. Every result for a written field carries `before` (the value read just before writing). `fillGroup` unticks only labels in `tickedByUs(id)`. `restoreFilled` skips any field whose `ownerOf` is not `"extension"` at the time the attach started.

- [ ] **Step 1: Tests**
  - `test_cleared_field_is_the_users`: fill "A" → user selects all and deletes → `applyItems([... 'A'], {explicit: False})` returns `state: "user"`, value stays empty.
  - `test_site_prefill_is_kept`: set `input.value = 'Prefilled'` by script (no trusted event) → bulk fill returns `state: "site"`, value unchanged; with `replaceSite: True` it is written and `before == "Prefilled"`.
  - `test_explicit_fill_replaces_the_users_value`: user types "Mine"; `explicit: True` → `state: "filled"`, `before == "Mine"`.
  - `test_group_untick_only_ours`: checkbox group, user ticks "Go", plan asks `["Python"]` → "Go" stays ticked, "Python" ticked.
  - `test_restore_skips_user_and_site_fields`: after an attach, a field the user edited and a field the site prefilled are not restored; a field the extension filled is.
  - Port every `edits`-related test from `tests/ext/test_session.py` (`test_refill_skips_user_edited_field`, `test_refill_keeps_an_edit_to_a_field_the_page_rendered_again`, `test_an_edit_before_the_first_snapshot_is_kept`, …) unchanged in intent.
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check.
- [ ] **Step 5:** Commit `fix: a value the extension did not write is never replaced by a bulk or automatic fill`.

### Task 8: Abortable fills and pause-when-typing

**Files:**
- Modify: `content/fill.ts` (`applyItems`, `fixOne`), `shared/types.ts` (`ActivityMessage`, `abort` command, `stopped` state)
- Test: `tests/ext/test_fill.py` (append)

**Interfaces — Produces:**
```ts
export async function applyItems(items: PlanItem[], opts?: { ask?: Ask; fields?: Field[]; doc?: string; run?: number; explicit?: boolean }): Promise<ItemResult[]>;
export function abortRun(run: number): void;         // items not yet started come back {state: "stopped"}; the one in progress finishes
export function watchActivity(doc: Document, report: (id?: string) => void): () => void;   // trusted keydown / pointerdown inside a form control or a tagged field; never for our own clicks (inOurClick)
```
A fill that needs focus (`combobox`, `contenteditable`) is not started while `document.activeElement` is another form control the user focused: it returns `{state: "stopped"}` so a resume retries it.

- [ ] **Step 1: Tests**

```python
def test_abort_stops_before_the_next_field(page_for):                         # G4
    p = page_for("lever_apply.html")
    ids = [f["id"] for f in p.evaluate("__jc.snapshot.snapshotFields(document, 0)") if f["kind"] in ("text", "email", "tel")][:3]
    out = p.evaluate("""async (ids) => {
      const items = ids.map((id) => ({id, action: 'fill', value: 'x@y.test', source: 'profile'}));
      const run = __jc.fill.applyItems(items, {run: 7});
      __jc.fill.abortRun(7);                       // before the first await resolves
      return (await run).map((r) => r.state); }""", ids)
    assert out[0] in ("filled", "failed") and out[1:] == ["stopped", "stopped"]

def test_focus_needing_fill_waits_while_user_is_in_another_field(page_for): ...   # focus a text input; a combobox item -> "stopped"; document.activeElement unchanged
def test_activity_reports_user_typing_not_ours(page_for): ...                    # p.keyboard.type -> 1+ reports; applyItems -> 0 reports
```
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check.
- [ ] **Step 5:** Commit `feat: a fill can be stopped between fields and never takes focus from the user`.

### Task 9: Linking in two stages, and tailoring on request

**Files:**
- Create: `extension/src/background/linking.ts` (from `session.ts`: `link`, `helperLink`, `digestPage`, `start`, `forgetStart`, `change`, `relink`)
- Modify: `jobflow/helper/tasks/digest.py` (`save`, `start_application`), `dom-entry.ts` (key `linking`)
- Test: `tests/ext/test_linking.py` (adapt), `tests/helper/test_link.py` (append)

**Interfaces — Produces:**
```ts
export interface LinkDeps { ask(type: string, payload: object): Promise<unknown>; ownPosting(tabId: number): Promise<PostingRef | null>;
  openerPosting(tabId: number): Promise<PostingRef | null>; prepare(tabId: number): boolean; changed(tabId: number): void;
  linked?(tabId: number, job: AppJob): void; unlinked?(tabId: number): void }
export class Linking {
  constructor(deps: LinkDeps);
  /** Free and without effect: the tab's own posting, else its opener's, else the helper's `link`. */
  match(tabId: number, page: DescribeReply): Promise<PostingRef | null>;
  /** start_application for the match (with `prepare`); with no match and `allowDigest`, a digest of the page first. */
  start(tabId: number, page: DescribeReply, allowDigest: boolean): Promise<AppJob | null>;
  job(tabId: number): AppJob | undefined; matched(tabId: number): PostingRef | undefined;
  change(tabId: number, key: string): Promise<"linked" | "failed" | "dropped">;
  relink(tabId: number): void; jobStatus(jobId: number, status: string): void; forgetStart(key: string): void; remove(tabId: number): void;
}
```
Helper: `save` and `start_application` read `prepare` (default `True`); when `False` they do everything except starting the tailoring task.

- [ ] **Step 1: Tests**
  - `test_match_changes_nothing`: with a fake `ask`, `match` calls only `link` (never `start_application`, never `digest`).
  - `test_start_sends_prepare_flag`: `prepare()` false → `start_application` payload has `prepare: False`.
  - `test_start_without_match_digests_only_when_allowed`.
  - Existing linking-order tests (own → opener → helper → digest) kept, pointed at `Linking`.
  - Helper: `test_start_application_without_prepare_starts_no_tailoring` (job becomes `applying`; `documents.active(ctx, job_id) is None`), `test_save_without_prepare`.
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check.
- [ ] **Step 5:** Commit `feat: a form sighting only matches a job; the application starts at the user's first action`.

### Task 10: Orchestrator

**Files:**
- Create: `extension/src/background/orchestrator.ts`
- Modify: `shared/types.ts` (`IntentMessage`, `UserCommand`, `AppView` loses `autoFill`, gains nothing — the form goes in `FormView`), `background/resume.ts` + `background/cover.ts` + `background/record.ts` (take `Map<number, FrameForm>` from `ledger.frames`; automatic attach/deliver only on a policy command), `dom-entry.ts` (key `orch`)
- Delete: `extension/src/background/session.ts` (`toTabError`, `unionFields`, `route`, `summarize` move to `orchestrator.ts` or a small `background/util.ts`)
- Test: `tests/ext/test_orchestrator.py`; delete the background half of `tests/ext/test_session.py` once each case is ported

**Interfaces — Consumes:** `Ledger`, `decide`, `Linking`, `SettingsStore`. **Produces:**
```ts
export interface OrchDeps {
  ask(type: string, payload: object): Promise<unknown>;
  toFrame(tabId: number, frameId: number, cmd: FrameCommand): Promise<unknown>;      // null when the frame is gone
  behaviour(tabId: number): Behaviour; paused(tabId: number): boolean; skip(tabId: number, e: FieldEntry): boolean;
  ledger: Ledger; linking: Linking;
  changed(tabId: number): void; log(tabId: number, text: string, why: string): void;
  beforeSuggest?(tabId: number, job: AppJob, frames: Map<number, FrameForm>): Promise<void>;   // resume.ts: attach first when policy said attach_resume
  attachResume?(tabId: number): Promise<void>; deliverCover?(tabId: number): Promise<void>;
}
export class Orchestrator {
  constructor(deps: OrchDeps);
  onSignal(tabId: number, frameId: number, s: SignalMessage): Promise<void>;
  command(tabId: number, c: UserCommand): Promise<void>;
  stop(tabId: number): void; resume(tabId: number): Promise<void>;
  onActivity(tabId: number, frameId: number, m: ActivityMessage): void;   // pauseWhenTyping: pause the fill run; mark the field user-owned
  onSettings(tabId: number): void;                                        // a change that removes automation stops automatic runs
  onNavigated(tabId: number, frameId?: number, url?: string): void;       // was dropFrames
  onEvent(tabId: number, e: Extract<PolicyEvent, { kind: "resume_ready" | "cover_ready" }>): Promise<void>;
  form(tabId: number): FormView | null; app(tabId: number): AppView | null; remove(tabId: number): void;
}
```
Behaviour to implement:
- `onSignal`: first signal with `form` in a document, or `kept === 0 && fresh > 0` → `form_seen`; `fresh > 0 && kept > 0` → `fields_added`. A signal with `form: false` after one with `true` clears the tab's `FormView.found` but keeps the job. On `form_seen` it asks the top frame to `describe` and runs `linking.match` (free) so the panel can show "Looks like …".
- Commands from `decide` run in order, one run per tab (`RunView`, incrementing id). `scan` → `toFrame(scan)` for each frame that signalled a form (all frames for a user scan) → `ledger.upsert` → event `scan_done`. `suggest` → ensure a job (`linking.start`, `allowDigest` = the event was a user's or `scan: auto`) → `beforeSuggest` → `fill_plan` with the ledger's fields → `ledger.setSuggestions` → `suggest_done`. `fill` → items from the entries' suggestions (carrying `edited`, `replaceSite`), routed to each entry's frame and `doc` → `ledger.applyResults`. A frame whose `doc` no longer matches gets nothing.
- A user `fill` for one id with no suggestion: suggest for that id, then fill it with `explicit: true` (the chain is the orchestrator's, not the policy's).
- `stop`: marks the run stopped, sends `abort {run}` to its frames, drops a suggest reply that arrives later.
- Errors: a failed `fill_plan` leaves entries `scanned` and puts the error on `AppView.error`; `not_application_form` (a password field) marks the tab as not a form until no frame reports a password.
- Every state change calls `changed(tabId)`; every action calls `log` with its trigger ("you clicked Scan", "Auto mode", "new fields appeared").

- [ ] **Step 1: Tests** (fake `ask`, fake frames answering `scan` / `fill` / `describe`, real `Ledger`, `Linking`, `decide`):

```python
def test_manual_signal_does_nothing_but_notify(page_for): ...        # G1: after onSignal, frames received only `describe`; ask got only `link`
def test_assist_scans_passively_and_suggests_without_fill(page_for): ...   # frames: scan{probe: False}; ask: fill_plan once; no `fill` command sent
def test_auto_fills_then_added_fields_touch_only_new(page_for): ...  # G6: 2nd signal fresh=2,kept=5 -> scan{scope: 'fresh'}; fill_plan fields limited to the 2; no fill for earlier ids
def test_next_step_is_a_new_form(page_for): ...                      # kept=0 -> in auto: scan all, suggest, fill again
def test_user_fill_one_without_suggestion_chains(page_for): ...      # fill_plan for that id, then fill{explicit: True, items: [that id]}
def test_fill_selected_only_ticked(page_for): ...
def test_stop_aborts_and_drops_late_suggest(page_for): ...           # G4: abort{run} sent; a fill_plan resolving after stop sets no suggestion
def test_settings_change_mid_run_stops_automatic_run(page_for): ...  # G5: behaviour() switches auto -> manual; onSettings -> abort sent
def test_activity_pauses_run_and_marks_field(page_for): ...          # RunView.paused True; entry.owner == 'user'
def test_commands_route_to_owning_frame(page_for): ...               # Review Focus 3: entries in frames 0 and 4 -> each fill goes to its frame with its doc
def test_fill_after_rerender_targets_same_sig(page_for): ...         # Review Focus 2
def test_suggest_failure_leaves_entries_scanned(page_for): ...       # Review Focus 4: helper_disconnected and usage_limit
def test_restart_reports_run_stopped(page_for): ...                  # Review Focus 1: new Orchestrator + restored ledger -> form().run is None, nothing sent to frames
def test_password_page_is_not_a_form(page_for): ...
```
plus the ported `test_session.py` background cases (planned-once, Change, relink, applied job is not planned, answering a question).
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check.
- [ ] **Step 5:** Commit `feat: scan, suggest and fill are commands; page changes never re-plan or re-fill handled fields`.

### Task 11: Wire it up, minimal controls, record without a scan

**Files:**
- Modify: `extension/src/background.ts`, `extension/src/content/index.ts`, `extension/src/content/submit.ts` (capture does a passive `snapshotFields` first and sends `scanned`), `extension/src/background/record.ts` (accepts a submit whose `scanned` fields it had not seen; upserts them into the ledger), `extension/src/panel/panel.ts` + `panel/site.ts` (temporary controls), `shared/types.ts` (`PanelCommand`: remove `fill` and `settings_set`; add `cmd`, `settings_patch`)
- Delete: `extension/src/background/sites.ts`
- Test: `tests/ext/test_submit.py` (append), `tests/ext/test_probes.py` or a new `tests/ext/test_wiring.py` using the `content` and `background` test bundles with the fake `chrome`

Wiring:
- `content/index.ts`: `watchBehaviour(location.hostname, …)`; when `enabled` it starts `watchForm` (→ `signal`), `watchActivity` (→ `activity`), the digest path only when `postings === "auto"`, and answers `scan` / `describe` / `fill` / `abort`. When disabled it stops all of them (submit watching included). No `FormSession`.
- `background.ts`: `SettingsStore` (legacy = `ask("site_settings", {get: true})`), `Ledger` with a `chrome.storage.session` flag store, `Linking`, `Orchestrator`; `signal` / `intent` / `activity` messages; `PanelCommand` `cmd` → `orchestrator.command`, `settings_patch` → `store.patch`; `store.onChange` → `orchestrator.onSettings` for every tab + `pushToPanels`; `resume_status` ready → `onEvent(resume_ready)`; `PanelPush` gains `form`, `behaviour`, `paused`.
- `pause_tab`, `unpause_tab` and `set_mode` (from the panel's `cmd` or a page `intent`) are settings changes: `background.ts` handles them with `store.setPaused` and `store.patch({scope: "preset", host, preset})`; everything else goes to the orchestrator.
- Old panel, until Task 24 replaces it: a mode `<select>` (Manual / Assist / Auto / Off) for the site, a Pause-tab checkbox, **Scan**, **Fill all**, **Stop**, and "N new fields — Scan new" when `form.fresh > 0`; the two old toggles go.

- [ ] **Step 1: Tests**
  - `test_hand_filled_application_is_recorded`: on `submit_form.html` with no scan, type into fields, click submit → the `submit` message carries `scanned` with every field and `fields` marks them `user_edited`.
  - `test_off_site_starts_nothing`: with `enabled: false` in the fake storage, the content bundle sends no message on load or on DOM changes.
  - `test_storage_change_reaches_content_without_reload`: flip `enabled` true → a `signal` arrives.
  - `test_manual_end_to_end`: content + background bundles on `lever_apply.html` with a fake helper: no `fill_plan` request and no field value until the panel `cmd {action: "scan"}`; then suggestions exist and values are still empty; `cmd {action: "fill_all"}` fills.
- [ ] **Step 2–4:** Run (FAIL) → implement → run the **whole** suite (PASS) + type-check + `npm --prefix extension run build`.
- [ ] **Step 5:** Load `extension/dist` in Chrome and check by hand on one real application page: nothing happens until Scan; Stop works. Commit `feat: the extension waits for the user; mode, pause, scan, fill and stop in the panel`.

---

# Phase 2 — Selective fill, undo, plan cache

### Task 12: Helper — plan only the named fields

**Files:**
- Modify: `jobflow/helper/tasks/fill_plan.py` (`fill_plan`, `build_prompt`, `check_items`, `fill_plan_handler`), `jobflow/helper/tasks/fill_prompts.py` (`FILL_SCHEMA`, `INSTRUCTIONS`), `extension/src/background/orchestrator.ts` (send `targets`)
- Test: `tests/helper/test_fill_plan.py` (append)

**Interfaces — Produces:** `fill_plan(ctx, job_id, fields, has_password=False, targets: list[str] | None = None) -> list[dict]` — returns one item per target (all fields when `targets is None`). Handler accepts `targets`. Each item gains `category` (one of the ten `Category` values; anything else or missing becomes `"other"`). The prompt gets a second data block `context_fields` (the non-target fields with their current values) and the sentence: "Plan only the fields in "fields". The fields in "context_fields" are the rest of the form, for context; never return an item for them."

- [ ] **Step 1: Tests**
  - `test_targets_limit_items_and_split_prompt`: 3 fields, `targets=["0:2"]` → one item, id `0:2`; prompt block `fields` holds only `0:2`, block `context_fields` holds `0:1` and `0:3` with their values.
  - `test_item_for_a_context_field_is_dropped`: Claude replies with an extra item for `0:1` → not returned.
  - `test_category_defaults_to_other`, `test_category_passes_through` (`"eeo"`).
  - `test_no_targets_plans_everything` (existing behaviour unchanged).
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS).
- [ ] **Step 5:** Commit `feat: a fill plan can cover chosen fields, with the rest of the form as context`.

### Task 13: Helper — plan cache

**Files:**
- Create: `jobflow/helper/tasks/plan_cache.py`
- Modify: `fill_plan.py` (`fill_plan_handler` reads `sigs: {field_id: sig}`), `orchestrator.ts` (send `sigs`)
- Test: `tests/helper/test_plan_cache.py`

**Interfaces — Produces:**
```python
def inputs_hash(ctx: Ctx, job_id: int) -> str          # sha256 over profile.yaml, answers.yaml, the job's jd.md and tailor.json (missing files count as empty)
def load(folder: Path, inputs: str) -> dict[str, dict]  # sig -> item without "id"; {} when the stored hash differs or the file is unreadable
def store(folder: Path, inputs: str, items: dict[str, dict]) -> None   # applications/<job-key>/plan-cache.json, written atomically
```
Handler flow: for each target with a `sig` in the cache whose cached item still passes `check_items` against the field as sent (options, kind), reuse it; only the rest go to Claude; `fill` and `leave` items of the reply are stored (never `ask_user`). Reply gains `cached: [ids]`.

- [ ] **Step 1: Tests**
  - `test_second_plan_makes_no_claude_call`: same fields and sigs twice → `len(ctx.runner.calls) == 1`, second reply `cached` lists all ids.
  - `test_cache_invalidated_by_answers_change`: rewrite `answers.yaml` → the next plan calls Claude again.
  - `test_cached_value_rechecked_against_options`: cached `"Canada"`, the field now offers `["CA", "US"]` → planned again.
  - `test_ask_user_is_never_cached`, `test_corrupt_cache_file_is_ignored`.
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS).
- [ ] **Step 5:** Commit `feat: suggestions are cached per job, so re-renders and reloads cost no Claude call`.

### Task 14: Selective commands and the form view

**Files:**
- Modify: `orchestrator.ts` (`command` for `select`, `unselect`, `skip`, `include`, `edit`; `form()`), `shared/types.ts`, `content/fill.ts` (`setByUs` keeps `edited`), `content/submit.ts` (`CapturedField.user_edited` is true for a field whose last write carried `edited`)
- Test: `tests/ext/test_orchestrator.py`, `tests/ext/test_submit.py` (append)

- [ ] **Step 1: Tests**
  - `test_skip_and_include`: `skip` → entry `skipped`, left out of `fill_all`; `include` restores it.
  - `test_select_all_by_ids`: `unselect` with 3 ids → `fill_selected` fills the others only.
  - `test_edit_changes_what_fill_writes`: `edit {ids:[id], value:"Edited"}` → suggestion `edited: True`, `source` unchanged; the frame receives `value: "Edited", edited: True`.
  - `test_edited_fill_is_captured_as_user_edited`: content side: `applyItems([{…, edited: true}])`, then the submit capture has `user_edited: True` for that field.
  - `test_form_view_shape`: `form()` returns `found`, `fields`, `fresh`, `scanned`, `entries` (each with label, kind, category, status, selected, skipped, owner, value, source), `run`, `match`.
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check.
- [ ] **Step 5:** Commit `feat: choose, skip and edit suggestions before filling`.

### Task 15: Undo

**Files:**
- Create: `extension/src/content/undo.ts`
- Modify: `content/index.ts` (`undo` command), `orchestrator.ts` (`undo` with ids, `undo_last`), `dom-entry.ts` (key `undo`)
- Test: `tests/ext/test_undo.py`

**Interfaces — Produces:** `export function undoItems(items: { id: string; before: Field["value"] }[]): Promise<{ id: string; ok: boolean; error?: string }[]>` — writes `before` back with the same per-kind handlers as a fill (file: clears the input and fires `input`/`change`; combobox with empty `before`: clears its text); never touches a field whose `ownerOf` is `"user"` (reports `error: "you changed it since"`).

- [ ] **Step 1: Tests** — parametrized over text, textarea, select, radio, checkbox, checkbox group, combobox, contenteditable, file (`test_undo_restores_<kind>`: fill, undo, value equals the earlier one — G7); `test_undo_refuses_a_field_the_user_changed`; orchestrator: `test_undo_last_covers_the_whole_run` (entries back to `suggested`, `owner: none`), `test_undo_one`.
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check.
- [ ] **Step 5:** Commit `feat: undo one field or the whole last fill`.

### Task 16: Activity log

**Files:**
- Create: `extension/src/background/activity.ts`
- Modify: `background.ts` (`log` dep, `PanelPush.activity`), `dom-entry.ts` (key `activity`)
- Test: `tests/ext/test_orchestrator.py` (append)

**Interfaces — Produces:** `export class Activity { add(tabId: number, text: string, why: string, at?: number): void; list(tabId: number): ActivityLine[]; remove(tabId: number): void }` — newest first, capped at 100 per tab.

- [ ] **Step 1: Tests** — `test_log_caps_at_100_newest_first`; `test_every_write_is_attributed`: after a user `fill_all` and an Auto fill, each filled label appears in a line whose `why` is "you clicked Fill all" / "Auto mode".
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: the panel can show what the extension did and why`.

---

# Phase 3 — Side panel rebuild and the Documents dock

### Task 17: Preact, the UI kit and the gallery harness

**Files:**
- Modify: `extension/package.json` (dependency `preact`), `extension/build.mjs` (entry `src/panel/main.tsx`, `jsx: "automatic"`, `jsxImportSource: "preact"`; the test build also emits `test-dist/panel.js`), `extension/tsconfig.json` (`"jsx": "react-jsx"`, `"jsxImportSource": "preact"`), `static/panel.html` (script `panel.js`, stylesheet `tokens.css`), `tests/ext/conftest.py`
- Create: `extension/src/ui/tokens.css`, `extension/src/ui/icons.ts`, `extension/src/ui/components/{Button,IconButton,Chip,Toggle,Segmented,Checkbox,Card,ListRow,Menu,Toast,Banner,ProgressBar,EmptyState,TextField}.tsx`, `extension/src/dev/gallery.html`, `extension/src/dev/gallery.ts`, `tests/ext/test_ui.py`

**Interfaces — Produces:**
- `icons.ts`: `export const ICONS: Record<"idle"|"working"|"ready"|"filled"|"ask"|"failed"|"skipped"|"yours"|"left"|"download"|"copy"|"reveal"|"attach"|"file"|"menu"|"close"|"scan"|"stop"|"undo", string>` (SVG path data) and `iconSvg(name, size = 16): string` — used by the panel and, later, the page overlay.
- Gallery: `gallery.html?state=<name>` mounts the panel with a fake `chrome.runtime.connect` whose port replays the canned `PanelPush` named `<name>` from `gallery.ts` (`export const STATES: Record<string, PanelPush>`) and records posted commands in `window.__sent`.
- `conftest.py`: fixture `panel_page(state: str) -> Page` serving `gallery.html` and `test-dist/panel.js`.
- Tokens: colours (`--bg`, `--fg`, `--muted`, `--accent`, `--ok` #16a34a, `--warn` #f59e0b, `--err` #dc2626, surfaces), spacing 4-px scale, radius 6/10, type 12/13/14/16, light and dark through `prefers-color-scheme`.

- [ ] **Step 1: Tests** — `test_gallery_mounts_and_records_commands` (state `empty`: the app root renders, `window.__sent[0]["kind"] == "hello"`); `test_components_are_keyboard_reachable` (Tab reaches Button, Toggle, Checkbox, Segmented; Space/Enter act; Menu closes on Escape and returns focus); `test_tokens_contrast` (computed `--fg` on `--bg` and `--accent` text contrast ≥ 4.5 in light and dark, emulated with `page.emulate_media`).
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check + build.
- [ ] **Step 5:** Commit `feat: Preact panel foundation, shared components and icons, and a gallery of panel states`.

### Task 18: Panel shell

**Files:**
- Create: `extension/src/panel/main.tsx`, `panel/store.ts`, `panel/Shell.tsx`, `panel/Header.tsx`
- Test: `tests/ext/test_panel_shell.py`; gallery states `empty`, `linked_manual`, `paused`, `site_off`, `disconnected`

**Interfaces — Produces:**
```ts
// store.ts
export interface PanelStore { push: PanelPush; view: "page" | "jobs" | "answers" | "settings"; }
export function connect(onChange: (s: PanelStore) => void): { send(c: PanelCommand): void; call(make: (rid: number) => PanelCommand): Promise<unknown>; setView(v: PanelStore["view"]): void };
```
Header: product name, connection dot, job line with Change (when linked) or "Looks like: … " (when only matched), the site's host, a mode menu (Manual / Assist / Auto / Off / "Custom…" → Settings) sending `settings_patch {scope: "preset", host, preset}`, and **Pause tab** sending `cmd {action: "pause_tab" | "unpause_tab"}`. Tabs: Page · Jobs · Answers · Settings. The body renders the active view; a fixed slot under it is reserved for the Documents dock (Task 20).

- [ ] **Step 1: Tests** — `test_mode_menu_sends_preset`; `test_pause_toggle_sends_cmd_and_shows_state`; `test_tabs_switch_without_losing_focus_on_push` (type in a text box in Settings, deliver a new push, the box keeps its text and focus); `test_site_off_shows_turn_on` (button sends preset `manual`).
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: panel shell with mode, pause and four views`.

### Task 19: Helper — documents, the upload folder, reveal

**Files:**
- Create: `jobflow/helper/tasks/shelf.py`
- Modify: `jobflow/helper/tasks/documents.py` (`file_handler` accepts `which: "base"` without `job_id`), `jobflow/helper/tasks/__init__.py` (import)
- Test: `tests/helper/test_shelf.py`

**Interfaces — Produces:**
```python
UPLOAD = "upload"                      # data/upload/
KEEP_JOBS = 20
def job_dirname(company: str | None, title: str | None, job_id: int) -> str
#   The non-empty ones of company and title joined by " - "; then each of < > : " / \ | ? * and control characters
#   replaced by "-", runs of spaces collapsed, cut to 80 characters, trailing dots and spaces stripped;
#   "job-<id>" when company and title are both empty
async def sync(ctx: Ctx, job_id: int | None) -> dict
#   {"folder": str, "base": Doc, "tailored": Doc, "cover": Doc}
#   Doc = {"state": "ready"|"none"|"running"|"failed", "name"?, "path"?, "version"?, "bytes"?, "note"?, "error"?}
#   base: data/upload/Base/<file_name(home, "resume", "pdf")>, copied from the cached original render when its version changed
#         ("running" while the first render is in flight; "failed" with the render error)
#   tailored: data/upload/<job_dirname>/<same name>, from applications/<job-key>/resume.pdf once tailor.json says ready;
#         "running" while tailoring, "none" before it, "failed" with its error; note "N changes"
#   cover: data/upload/<job_dirname>/<file_name(home, "cover", "pdf")>; the PDF is built from the saved letter when it is
#         missing or stale; "none" with no letter; note "N words"
#   job_id None: tailored and cover are {"state": "none"}
#   After copying: only the KEEP_JOBS most recently modified job folders are kept (Base is never removed).
@handler("documents")   # {job_id?: int} -> sync(...)
@handler("reveal")      # {which: "base"|"tailored"|"cover", job_id?: int} -> {"ok": True}; runs ["explorer.exe", f"/select,{path}"]
#   through an injectable `ctx`-level launcher (default subprocess.Popen); the path comes from sync(), never from the message
```

- [ ] **Step 1: Tests**

```python
async def test_base_is_exported_under_upload_name(ctx_job, monkeypatch):
    monkeypatch.setattr(render, "render_pdf", lambda docx, pdf, **kw: (pdf.write_bytes(b"%PDF-1.4 base"), 1)[1])
    out = await shelf.sync(ctx_job, None)
    path = ctx_job.home / "data" / "upload" / "Base" / "Sam Rivera - Resume.pdf"
    assert out["base"] == {"state": "ready", "name": "Sam Rivera - Resume.pdf", "path": str(path),
                           "version": out["base"]["version"], "bytes": 13}
    assert path.read_bytes() == b"%PDF-1.4 base" and out["tailored"] == {"state": "none"} == out["cover"]

@pytest.mark.parametrize("company, title, want", [
    ("A/B: C?", "Dev <Sr>", "A-B- C- - Dev -Sr-"), ("Zoë Núñez Inc.", "Développeur", "Zoë Núñez Inc. - Développeur"),
    ("", "", "job-7"), ("x" * 200, "y", ("x" * 80)), ("Acme.", "Dev. ", "Acme. - Dev")])
def test_folder_names_are_safe(company, title, want):                      # Review Focus 5
    assert shelf.job_dirname(company, title, 7) == want

async def test_tailored_and_cover_follow_the_job(ctx_job): ...            # ready tailor.json + resume.pdf + cover-letter.md -> both "ready" in data/upload/Acme - Backend Developer/
async def test_states_before_and_during_tailoring(ctx_job): ...           # none -> running -> ready; failed carries the error
async def test_changed_file_is_copied_again(ctx_job): ...                 # new version string, new bytes
async def test_only_20_job_folders_are_kept(ctx_job): ...
async def test_reveal_uses_helper_path_only(ctx_job): ...                 # launcher called with ["explorer.exe", "/select,<exported path>"]; a "path" key in the message is ignored
async def test_file_base_needs_no_job(ctx_job): ...                       # file {which: "base", part: 0} -> name "Sam Rivera - Resume.pdf", mime application/pdf
async def test_profile_name_with_accents_in_file_name(ctx_job): ...       # Review Focus 5: "Zoë Núñez - Resume.pdf" exists on disk
```
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS).
- [ ] **Step 5:** Commit `feat: the helper keeps upload-ready PDFs of the résumés and cover letter in data/upload`.

### Task 20: Documents dock

**Files:**
- Create: `extension/src/background/documents.ts`, `extension/src/panel/dock/Dock.tsx`, `panel/dock/Tile.tsx`, `panel/dock/files.ts`
- Modify: `background.ts` (panel commands `docs_load`, `doc_file`, `doc_reveal`, `doc_attach`; `PanelPush.docs`; refresh on `resume_status`, on a cover-letter reply, on tab link change), `background/resume.ts` (`attach` reused for `doc_attach`, with `force: true` only when the field holds a file the extension put there), `shared/types.ts` (`DocKind`, `DocView`, `DocsView`), `panel/Shell.tsx` (mount the dock in every view), `dom-entry.ts` (key `bgDocs`)
- Test: `tests/ext/test_dock.py`; gallery states `docs_all_ready`, `docs_base_only`, `docs_tailoring`, `docs_failed`, `docs_no_job`

**Interfaces — Produces:**
```ts
// background/documents.ts
export interface DocDeps { ask(type: string, payload: object): Promise<unknown>; job(tabId: number): AppJob | undefined; changed(): void;
  lastJob: { get(): Promise<number | undefined>; set(jobId: number): Promise<void> } }       // chrome.storage.session
export class Documents {
  constructor(deps: DocDeps);
  view(tabId: number | undefined): DocsView;          // the tab's job, else the pinned job, else the last job, else base only
  refresh(jobId?: number): Promise<void>;             // helper `documents`
  pin(jobId: number | null): void;                    // the dock's ▾ or a Jobs row's Documents button
  filePart(which: DocKind, jobId: number | undefined, format: "pdf" | "docx", part: number): Promise<FilePart>;
  reveal(which: DocKind, jobId?: number): Promise<void>;
}
// panel/dock/files.ts
export function loadFile(call: (make: (rid: number) => PanelCommand) => Promise<unknown>, which: DocKind, jobId: number | undefined, doc: DocView, format?: "pdf" | "docx"): Promise<File>;
//   joins the parts (same `version`), caches by which+jobId+version+format in memory; a new version replaces the old entry
export function onDragStart(e: DragEvent, file: File): void;
//   e.dataTransfer.items.add(file); setData("DownloadURL", `${file.type}:${file.name}:${URL.createObjectURL(file)}`); setData("text/plain", file.name); effectAllowed = "copy"
export function download(file: File): void;           // <a download> click on a blob URL
```
Tile (per `DocView`): `ready` → draggable, name (opens the blob in a new tab), meta line (`note`, size), and buttons Download · Copy path (`navigator.clipboard.writeText(doc.path)`) · Show in folder (`doc_reveal`) · Attach (only when `push.form` has a matching file field; sends `doc_attach`) · ⋯ "Get .docx instead" (résumé tiles); `inForm` shows "In the form ✓". `none` → "Not tailored yet · Tailor now" (`resume_retry`) / "No letter yet · Write one" (`cover_write`) / "Pick a job" (opens the job picker). `running` → progress text. `failed` → error and Retry. Each ready file is loaded (`loadFile`) as soon as its tile appears or its `version` changes. The dock collapses to one line ("Documents: Résumé · Tailored · Cover") and never unmounts.

- [ ] **Step 0: Spike (30 minutes, throwaway).** In the unpacked extension, make one draggable element in the side panel with `onDragStart` as specified and drop it on (a) `<input type=file>` and (b) a drop zone on a real Greenhouse and a real Workday application page. Record in this file, under this step, whether `drop` received `dataTransfer.files[0]` for each. If it does not arrive on pages: keep the tile draggable for desktop/Explorer drops (`DownloadURL`), change the hint line to "Drag to your desktop, or use Attach", and make **Attach** the primary button. Everything else in this task is unchanged.

Gallery: its fake port answers `doc_file` with one part of a 1234-byte PDF whose `name` is the tile's `DocView.name`
(`"Sam Rivera - Resume.pdf"`, `"Sam Rivera - Cover Letter.pdf"`), and `docs_load` with the state's `docs`.

- [ ] **Step 1: Tests**

```python
def test_dock_is_in_every_view_and_state(panel_page):                        # G10
    for state in ["empty", "linked_manual", "paused", "site_off", "disconnected", "docs_all_ready"]:
        p = panel_page(state)
        for tab in ["Page", "Jobs", "Answers", "Settings"]:
            p.get_by_role("tab", name=tab).click()
            assert p.get_by_role("region", name="Documents").is_visible()

def test_drag_carries_a_pdf_file(panel_page):                                # G10
    p = panel_page("docs_all_ready")
    p.evaluate("""() => { const t = document.createElement('div'); t.id = 'drop'; t.style.cssText = 'height:80px';
      t.addEventListener('dragover', (e) => e.preventDefault());
      t.addEventListener('drop', (e) => { e.preventDefault(); const f = e.dataTransfer.files[0];
        window.__dropped = f && {name: f.name, type: f.type, size: f.size}; });
      document.body.append(t); }""")
    p.get_by_role("group", name="Tailored résumé").drag_to(p.locator("#drop"))
    assert p.evaluate("window.__dropped") == {"name": "Sam Rivera - Resume.pdf", "type": "application/pdf", "size": 1234}

def test_copy_path_and_reveal(panel_page): ...          # clipboard holds doc.path; __sent has {kind: "doc_reveal", which: "base"}
def test_download_uses_upload_name(panel_page): ...     # page.expect_download(): suggested_filename == "Sam Rivera - Cover Letter.pdf"
def test_attach_only_with_a_file_field(panel_page): ... # hidden in docs_all_ready without form; shown with a résumé field; sends doc_attach
def test_empty_tiles_offer_the_next_step(panel_page): ...   # docs_base_only: "Tailor now" -> resume_retry; "Write one" -> cover_write
def test_no_job_keeps_base_usable(panel_page): ...      # docs_no_job: base tile draggable; the others read "Pick a job"
def test_warm_files_survive_disconnect(panel_page): ... # Review Focus 4: after a push with connected False, the drag still carries the file
def test_new_version_reloads_the_file(panel_page): ...  # a push with another version -> doc_file requested again
def test_documents_view_picks_tab_job_then_pinned_then_last(page_for): ...   # background/documents.ts with fake deps
```
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check + build; repeat the spike drop by hand with the real dock.
- [ ] **Step 5:** Commit `feat: résumé and cover letter PDFs always in the panel, to drag, download, find on disk or attach`.

### Task 21: Page view — Posting and Form cards

**Files:**
- Create: `extension/src/panel/views/PageView.tsx`, `panel/cards/PostingCard.tsx`, `panel/cards/FormCard.tsx`, `panel/cards/FieldRow.tsx`, `panel/cards/QuestionRow.tsx` (ports `panel/questions.ts`'s control choice: `controlFor`)
- Test: `tests/ext/test_panel_form.py`; gallery states `form_found`, `form_scanned`, `form_suggested`, `form_filling`, `form_done_mixed`, `form_new_fields`, `no_form`

FormCard per spec §7.1: action bar (Scan · Fill selected (n) with a ▾ menu "Fill all" / "Replace values the site prefilled" · Undo), progress + Stop while `form.run`, filter chips with counts (All · Ready · Needs you · Filled · Skipped), rows grouped by `category` in the order contact, work_auth, experience, education, question, salary, eeo, document, other, each group header with a tick-all box. FieldRow: tick (`select`/`unselect`), label, value (click to edit → `edit`), source chip (Profile / Saved answer / Résumé / Inferred / Drafted; amber for the last two), state icon, ⋯ menu (Fill · Skip/Include · Undo · Scroll to field · Never fill this question · Why this value). `owner: user` rows read "Yours — kept"; `owner: site` rows read "Site's value differs" with the suggestion; `left` rows are grey with `leftWhy`. QuestionRow answers through the existing `answer` command.

- [ ] **Step 1: Tests** — `test_found_offers_scan` (`cmd scan`); `test_rows_grouped_and_counted`; `test_tick_sends_select_and_group_tick_sends_ids`; `test_fill_selected_count_matches_ticks`; `test_inline_edit_sends_edit_and_keeps_focus_through_pushes`; `test_row_menu_actions` (fill → `cmd fill ids:[id]`; skip; undo; never → `settings_patch rule`); `test_progress_and_stop`; `test_new_fields_notice_scans_fresh`; `test_user_and_site_rows`; `test_no_form_offers_scan_anyway`; the ported `test_questions.py` cases.
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: the form as a list — pick, edit, fill, skip and undo each field from the panel`.

### Task 22: Résumé, cover letter, application and activity cards

**Files:**
- Create: `panel/cards/ResumeCard.tsx`, `CoverCard.tsx`, `ApplicationCard.tsx`, `ActivityCard.tsx` (ports of `panel/resume.ts`, `cover.ts`, `record.ts`)
- Test: `tests/ext/test_panel_cards.py` (ports `test_cover.py`'s and `test_fix.py`'s panel cases, `test_jobs.py` is Task 24)

- [ ] **Step 1: Tests** — résumé: states none/running/ready/failed/interrupted, Compare lists edits, Revert sends `resume_revert`, the autofill-step notice; cover: Write, Edit + Save (`cover_save`), Regenerate, "Put in the form" only for a text field; application: Mark applied and its states; activity: newest first, each line shows text and why.
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: résumé, cover letter, record and activity cards on the new panel`.

### Task 23: Settings view

**Files:**
- Create: `panel/views/SettingsView.tsx`, `panel/settings/{BehaviourSection,PageUiSection,FieldsSection,DocumentsSection,ClaudeSection,ShortcutsSection,DataSection}.tsx`
- Modify: `background.ts` (`PanelPush.settings`; `settings_patch` for every scope; export / import as panel-side JSON download and file input → `settings_patch` per part after `clean`)
- Test: `tests/ext/test_panel_settings.py`

Per spec §7.4. Behaviour: scope switch All sites / This site (with "Reset to defaults" → `{scope: "site", host, patch: "reset"}`), four preset cards each with its one-line description, "Customize" revealing every `Behaviour` switch. Each control sends exactly one `settings_patch`.

- [ ] **Step 1: Tests** — `test_preset_card_sends_preset_for_scope`; `test_customize_switch_sends_single_key` (e.g. `pageChanges: "fill"`) and the preset label turns "Custom"; `test_reset_site`; `test_ui_switches` (badges, badgeSide, launcher, outlines); `test_category_skip`; `test_rules_list_remove`; `test_model_select` (existing `model_set`); `test_import_cleans_bad_file` (a garbage file changes nothing and shows an error); `test_export_downloads_json`.
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: every behaviour is a setting, for all sites or one`.

### Task 24: Jobs view, first run, every state; the old panel goes

**Files:**
- Create: `panel/views/JobsView.tsx` (port of `panel/jobs.ts`, plus text and status filters and a per-row **Documents** button → `Documents.pin(job_id)` through a `docs_load {job_id}` call), `panel/FirstRun.tsx`, `panel/states.tsx` (banners for disconnected, usage-limit pause, tab paused, site off)
- Delete: `extension/src/panel/{panel,questions,cover,jobs,record,resume,site}.ts`, `extension/static/panel.css`; their keys in `dom-entry.ts`
- Test: `tests/ext/test_panel_jobs.py` (ports `test_jobs.py`), `tests/ext/test_panel_states.py`

- [ ] **Step 1: Tests** — ported jobs cases; `test_documents_button_pins_job`; `test_first_run_card_until_onboarded` (three steps; finishing sends `{scope: "onboarded"}` and the chosen preset); `test_disconnected_state` (Review Focus 4: banner with the fix; Scan and Settings enabled; Suggest/Fill-with-Claude controls disabled with "Helper not connected" as their title); `test_usage_limit_banner`; `test_tab_paused_banner_has_resume`.
- [ ] **Step 2–4:** Run (FAIL) → implement → delete the old files → run the whole suite (PASS) + type-check + build.
- [ ] **Step 5:** Load the build in Chrome; walk one application in Manual using only the panel. Commit `feat: the side panel is rebuilt; the old one is removed`.

---

# Phase 4 — On the page

### Task 25: Overlay host and positioning

**Files:**
- Create: `extension/src/content/overlay/host.ts`, `overlay/position.ts`
- Modify: `content/watcher.ts` call site (`ignore` = the host), `dom-entry.ts` (key `overlay`)
- Test: `tests/ext/test_overlay.py`

**Interfaces — Produces:**
```ts
export function overlayHost(doc?: Document): { root: ShadowRoot; host: HTMLElement; destroy(): void };   // lazily created once per document; closed shadow root; styles via adoptedStyleSheets; host is `position: fixed; inset: 0; pointer-events: none; z-index: 2147483647`
export function isOurs(n: Node): boolean;
export interface Anchor { el: HTMLElement; side: "inside" | "outside"; place(box: { x: number; y: number; visible: boolean }): void }
export function track(a: Anchor): () => void;   // one rAF loop for all anchors, running only while any exist; visible = in viewport, non-zero size, and document.elementFromPoint at the badge point is the field, inside it, or ours
export function badgePoint(el: HTMLElement, side: "inside" | "outside", kind: FieldKind): { x: number; y: number };   // inside-right minus the field's padding-right when that exceeds 24px (a trailing icon); groups: top-right of the group box
```

- [ ] **Step 1: Tests**

```python
def test_overlay_changes_no_layout_and_no_form_dom(page_for):                # G8
    p = page_for("lever_apply.html")
    before = p.evaluate("""() => [[...document.querySelectorAll('input,select,textarea')].map((e) => JSON.stringify(e.getBoundingClientRect())),
                                  document.querySelector('form').innerHTML]""")
    p.evaluate("""() => { const { root } = __jc.overlay.overlayHost(); for (const el of document.querySelectorAll('input'))
      __jc.overlay.track({el, side: 'inside', place: () => {}}); root.appendChild(document.createElement('div')); }""")
    p.wait_for_timeout(100)
    assert p.evaluate("""() => [[...document.querySelectorAll('input,select,textarea')].map((e) => JSON.stringify(e.getBoundingClientRect())),
                                document.querySelector('form').innerHTML]""") == before
    assert p.evaluate("document.documentElement.lastElementChild.shadowRoot") is None      # closed

def test_overlay_per_frame(page_for): ...            # Review Focus 3: greenhouse_iframe.html — the iframe's document gets its own host
def test_hidden_when_covered_or_offscreen(page_for): ...
def test_tracks_scroll(page_for): ...                # scroll 200px -> place() called with y shifted by 200
def test_trailing_icon_offset(page_for): ...
def test_loop_stops_with_no_anchors(page_for): ...
```
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: an overlay for on-page controls that never touches the site's layout or form`.

### Task 26: Field badge and popover

**Files:**
- Create: `overlay/badge.ts`, `overlay/popover.ts`
- Modify: `content/index.ts` (`marks` command; focus/hover wiring; `Alt+J`), `orchestrator.ts` (push `marks` to each frame on every ledger change; `intent` → `command`; an `intent {action: "fill", id}` for an untagged field first runs `scan {id}`), `shared/types.ts` (`BadgeState`)
- Test: `tests/ext/test_badge.py`

**Interfaces — Produces:**
```ts
export function renderMarks(entries: BadgeState[], ui: UiSettings, send: (i: Omit<IntentMessage, "kind" | "doc">) => void): void;   // "always": a badge per entry; "focus": only the focused or hovered field's; "off": none
export function focusBadge(el: HTMLElement, send: …): void;      // before any scan: an idle badge on the focused field; its click sends {action: "fill"} after tagging the field (scan {focused: true})
export function openPopover(id: string): void; export function closePopover(): void;
export function badgeStateOf(e: EntryView): BadgeState;           // suggested -> ready; filled+stated source -> filled; filled+inferred/drafted -> inferred; question -> ask; skipped -> skipped; owner user -> yours; left -> left; suggesting/filling -> working; scanned -> idle; failed -> failed
```
Popover content per state (spec §6.1 table): ready → value preview (text clipped to 120 chars; a list joined with ", "), source, reason, **Fill** · **Edit** (focuses the field after filling) · **Skip**; filled → source, **Undo** · **Refill**; ask → the question, "Type your answer in the field"; failed → error, **Retry**; skipped → **Include** · "Never fill this question"; yours → "Your value — kept" · **Replace with suggestion**. ⋯ menu: Skip this time · Never fill this question (this site / everywhere) · Always ask me. For a `file` field the popover lists the dock's documents ("Attach: Base résumé / Tailored résumé / Cover letter") → `intent {action: "fill", id}` with `which`. All text goes in through `textContent`.

- [ ] **Step 1: Tests** — `test_badge_state_mapping` (parametrized over the ten states); `test_focus_mode_shows_one_badge`; `test_always_mode_shows_all`; `test_off_shows_none`; `test_click_ready_sends_fill`; `test_unscanned_focus_click_tags_then_sends_fill`; `test_popover_actions` (Fill / Skip / Undo / Retry / Include / Replace send the right intent); `test_alt_j_opens_popover_and_escape_returns_focus`; `test_popover_shows_text_not_markup` (a suggestion `<b>x</b>` renders as text); `test_file_field_lists_documents`; `test_badge_does_not_count_as_user_activity` (clicking a badge sends no `activity` message and does not mark the field user-owned).
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: an icon beside each field fills that field in one click`.

### Task 27: Launcher

**Files:**
- Create: `overlay/launcher.ts`
- Modify: `orchestrator.ts` (`launcherState(tabId): LauncherState`, pushed to the top frame), `background.ts` (`intent open_panel` → `chrome.sidePanel.open({ tabId })` inside the message handler; on rejection reply `{ok: false}`), `content/index.ts`
- Test: `tests/ext/test_launcher.py`

**Interfaces — Produces:** `export function renderLauncher(s: LauncherState, ui: UiSettings, send: …, savePos: (p: {x: number; y: number}) => void): void;` — top frame only. Text and buttons by state: form found, not scanned → "Form found · N fields" + **Scan**; fresh > 0 → "N new fields" + **Scan new**; suggestions ready → "N ready · M need you" + **Fill N** + **Choose**; running → "Filling d / t" + **Stop**; paused run → "Paused — you're editing" + **Resume (k left)**; after a fill → "Filled N" + **Undo**; tab paused → "Paused on this tab" + **Resume**. Menu: Scan again · Fill all · Choose fields · Undo last fill · Pause on this tab · Mode ▸ Manual / Assist / Auto / Off for this site · Open side panel · Hide launcher on this site. Draggable by its body; `savePos` writes `ui.launcherPos` through `settings_patch`.

- [ ] **Step 1: Tests** — `test_launcher_text_for_each_state` (parametrized); `test_primary_button_sends_intent`; `test_menu_mode_sends_set_mode`; `test_launcher_top_frame_only` (Review Focus 3: none inside the iframe of `greenhouse_iframe.html`); `test_drag_saves_position`; `test_hidden_when_setting_off_or_site_off`; `test_open_panel_failure_shows_hint` ("Click the toolbar icon to open the panel"); orchestrator `test_launcher_state_follows_ledger_and_run`.
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: a launcher on the page for scan, fill, stop, undo and mode`.

### Task 28: Choose-fields mode

**Files:**
- Create: `overlay/choose.ts`
- Modify: `overlay/badge.ts` (a checkbox on each badge while choosing), `overlay/launcher.ts` (bar "k selected · Fill selected · All · None · Done"), `orchestrator.ts` (`choose_on` / `choose_off` → `choose {on}` to every frame)
- Test: `tests/ext/test_badge.py` (append)

- [ ] **Step 1: Tests** — `test_choose_shows_checkbox_on_every_scanned_field`; `test_tick_on_page_sends_select_and_panel_sees_it` (the ledger's `selected` changes; a pushed `marks` reflects it); `test_all_none_done`; `test_fill_selected_from_bar`.
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: tick fields on the page, then fill only those`.

### Task 29: Shortcuts and context menu

**Files:**
- Create: `extension/src/background/commands.ts`
- Modify: `extension/manifest.json` (`"commands"`: `scan-page` Alt+Shift+S, `fill-focused` Alt+Shift+F, `fill-selected` Alt+Shift+A, `stop` Alt+Shift+X; permission `"contextMenus"`), `content/index.ts` (remembers the last right-clicked field's id; answers `focused_field` with the focused field's id, tagging it if needed), `background.ts`
- Test: `tests/ext/test_wiring.py` (append, with the fake `chrome.commands` / `chrome.contextMenus`)

**Interfaces — Produces:** `export function wireCommands(deps: { command(tabId: number, c: UserCommand): Promise<void>; focusedField(tabId: number): Promise<{ frame: number; id: string } | null>; stop(tabId: number): void; patch(p: SettingsPatch): Promise<void>; activeTab(): Promise<number | undefined> }): void;` — `stop` pauses a running fill, and resumes a paused one. Context-menu items on editable elements: "Fill this field", "Skip this field", "Never fill this question".

- [ ] **Step 1: Tests** — `test_scan_shortcut_sends_scan`; `test_fill_focused_uses_focused_field`; `test_stop_shortcut_toggles_stop_and_resume`; `test_context_menu_fill_and_never`; `test_shortcuts_do_nothing_on_off_site`.
- [ ] **Step 2–4:** Run (FAIL) → implement → run (PASS) + type-check + build.
- [ ] **Step 5:** Load in Chrome; fill one real form from the page alone. Commit `feat: keyboard shortcuts and a right-click menu for scan, fill and stop`.

---

# Phase 5 — Rules, answers, instant values

### Task 30: Never-fill rules and category switches

**Files:**
- Modify: `background.ts` (`OrchDeps.skip` = a rule with `action: "never"` matching the entry's `sig` (and site, when the rule has one), or `settings.categories[category] === "skip"`), `orchestrator.ts` (a `never` / `ask_always` command writes the rule through `settings_patch` and marks the entry skipped / question; a rule `ask` turns a suggestion into a question), `ledger.ts` (`upsert` starts an entry `selected: false` when `skip` holds), `panel/cards/FieldRow.tsx`, `overlay/popover.ts`
- Test: `tests/ext/test_orchestrator.py`, `tests/ext/test_policy.py` (append)

- [ ] **Step 1: Tests** — `test_never_rule_excludes_from_bulk_and_auto_but_not_explicit`; `test_site_scoped_rule_only_on_that_site`; `test_category_skip_starts_unticked`; `test_ask_rule_makes_a_question`; `test_rule_survives_rerender_and_reload` (by `sig`).
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: never-fill and always-ask rules, and whole categories that stay untouched`.

### Task 31: Answers view

**Files:**
- Modify: `jobflow/helper/tasks/answers.py` (handlers), `background.ts` (panel commands `answers_load {rid}`, `answer_update {rid, …}`, `answer_delete {rid, …}`), `shared/types.ts`
- Create: `extension/src/panel/views/AnswersView.tsx`
- Test: `tests/helper/test_answers.py` (append), `tests/ext/test_panel_answers.py`

**Interfaces — Produces (helper):**
```python
@handler("answers_list")    # {} -> {"answers": [{"q", "answer", "kind", "scope", "source", "options_seen"}]}, consent entries included, secrets never present
@handler("answer_update")   # {"q", "scope", "answer"} -> the updated row; source becomes "user"; unknown (q, scope) -> bad_request; a blank answer -> bad_request
@handler("answer_delete")   # {"q", "scope"} -> {"deleted": True}; unknown -> bad_request
```
Both writes are synchronous load-modify-save, like `save_answer`.

- [ ] **Step 1: Tests** — helper: `test_list_returns_rows`, `test_update_sets_user_source`, `test_update_unknown_is_bad_request`, `test_delete_removes_only_that_scope`; panel: `test_search_filters_by_question_and_answer`, `test_edit_and_save`, `test_delete_asks_first`, `test_rules_listed_with_remove` (from `push.settings.rules`).
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: saved answers can be seen, edited and deleted in the panel`.

### Task 32: Instant values

**Files:**
- Create: `jobflow/helper/tasks/quick.py`
- Modify: `orchestrator.ts` (before `fill_plan`: `quick_values` for the targets; fields it answers become `suggested` at once and leave the Claude request), `jobflow/helper/tasks/__init__.py`
- Test: `tests/helper/test_quick.py`, `tests/ext/test_orchestrator.py` (append)

**Interfaces — Produces:** `@handler("quick_values")  # {job_id, fields} -> {"items": [fill items]}` — only for: identity fields matched by label on text/email/tel kinds (`first name`, `last name`, `full name`/`name`, `email`, `phone`, `city`, `linkedin`, `github`, `website`/`portfolio`) from `profile.yaml` (`source: "profile"`, `category: "contact"`); and fields whose `config.normalize_question(label)` equals a `factual` or `eeo` answers-bank entry in scope (global, this company, this job) with `source` not `"inferred"`, whose answer passes `check_items` against the field's options (`source: "answers"`). Never a secret, a consent, a file, or a free-text kind. No Claude call.

- [ ] **Step 1: Tests** — `test_identity_fields`; `test_exact_answer_match_respects_scope_and_options`; `test_inferred_answers_are_not_quick`; `test_secret_and_consent_never`; `test_no_claude_call` (`ctx.runner.calls == []`); orchestrator `test_quick_values_first_then_claude_for_the_rest` and `test_single_field_click_is_instant_when_quick_answers`.
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: name, contact and exactly-matching saved answers are suggested without waiting for Claude`.

### Task 33: Ask before restoring after a résumé parser

**Files:**
- Modify: `content/upload.ts` (`attachCommand` with `restore: "ask"` reports `changed: {id, was, now}[]` instead of restoring), `background/resume.ts` (keeps the pending list per tab; commands `restore_mine` / `keep_sites`), `panel/cards/ResumeCard.tsx` (banner "The site changed N fields after reading your résumé — Restore mine · Keep the site's"), `shared/types.ts` (`ResumeView.parserChanged?: {id: string; label: string}[]`)
- Test: `tests/ext/test_upload.py` (append), `tests/ext/test_panel_cards.py` (append)

- [ ] **Step 1: Tests** — `test_ask_reports_without_restoring`; `test_restore_mine_puts_extension_values_back_only`; `test_keep_sites_marks_fields_site_owned`; `test_always_and_never_settings`; panel banner sends the two commands.
- [ ] **Step 2–5:** Run (FAIL) → implement → run (PASS) → commit `feat: after a site reads the résumé, the user decides whose values stay`.

---

# Phase 6 — Polish and live check

### Task 34: Accessibility and idle cost

**Files:**
- Modify: as findings require in `ui/`, `panel/`, `content/overlay/`, `content/watcher.ts`
- Test: `tests/ext/test_a11y.py`, `tests/ext/test_idle.py`

- [ ] **Step 1: Tests** — `test_every_control_has_a_name` (each gallery state: every `button`, `input`, `[role]` control has an accessible name); `test_run_progress_is_announced` (`aria-live="polite"` region updates); `test_panel_fully_keyboard_operable` (scan → tick → fill selected → undo using only the keyboard in the gallery); `test_non_job_page_does_no_work` (`plain_article.html`, content bundle, 200 DOM mutations: at most one `signal`, no overlay host, no `data-jc-id`); `test_off_site_has_no_observers` (a `MutationObserver` spy counts zero).
- [ ] **Step 2–5:** Run (FAIL) → fix → run (PASS) → commit `fix: panel and page controls are named, keyboard-operable and idle on other pages`.

### Task 35: Documents, cleanup and the live check

**Files:**
- Modify: `README.md`, `CLAUDE.md` (the rules gain "The extension writes to a page only on the user's command, unless the site is in Auto"; the install steps are unchanged), `docs/superpowers/specs/2026-12-01-browser-extension-design.md` (a line under the title: "Amended by 2026-12-03-user-control-overhaul-design.md §13"), `jobflow/helper/tasks/record.py` (remove the `site_settings` handler and `SITE_SETTINGS`), `tests/helper/test_record.py`
- [ ] **Step 1:** Remove the handler and its tests; in `SettingsStore`, a failed legacy read now counts as migrated. Run the whole suite. Expected: PASS.
- [ ] **Step 2:** Update the three documents.
- [ ] **Step 3: Live check with the user** on five real applications — Greenhouse, Workday, LinkedIn Easy Apply, Indeed Apply and one site no pattern knows — each in Manual and in Auto. For each, confirm and write down: nothing happens before a click in Manual; opening a section or adding an entry never refills earlier fields; typing during a fill pauses it; Stop and Undo work; a value typed by hand is kept; each of the three PDFs can be dragged or attached; the application is recorded after submit.
- [ ] **Step 4:** Fix what the live check finds, each fix with its test.
- [ ] **Step 5:** Commit `docs: the extension is user-driven; legacy site settings removed`. Then use superpowers:finishing-a-development-branch.

---

## Order

Tasks run in number order. After Task 16, Phase 3 (17–24) and Phase 4 (25–29) touch different files and may run side by side; Task 26's file-field menu needs Task 20. Phase 5 needs both.
