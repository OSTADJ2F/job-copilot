# Job Copilot: User-Control Overhaul — Design and Build Plan

Date: 2026-12-03. Builds on `docs/superpowers/specs/2026-12-01-browser-extension-design.md` (the "v1 spec").
Where the two disagree, this document wins; §13 lists exactly what it replaces.

Each decision is marked **(user)** — the user asked for it — or **(call)** — the designer chose it and the
user can still overturn it. Unmarked text follows from those.

---

## 1. Intent

The extension works, but it behaves like an autopilot the user cannot steer:

- it scans and fills by itself as soon as a form appears;
- it scans and fills *again* whenever the page changes a little (a panel opening, a section being added);
- it can write over what the user did;
- the only controls are two per-site checkboxes at the bottom of the side panel.

The overhaul turns it into a tool the user drives **(user)**:

1. The user decides how much the extension does by itself, and can change that at any moment.
2. The user picks which boxes get filled and which don't.
3. The user can scan a page by hand, and can turn automatic scanning off.
4. Every box on the page can carry an icon; one click fills that box.
5. The side panel becomes a complete, deliberately designed UI rather than a status readout.
6. The base résumé, the tailored résumé and the cover letter are always within reach in the panel as PDFs,
   for manual upload or drag and drop.

## 2. Why it misbehaves today (what the code does)

| Symptom | Cause in the code |
|---|---|
| Fills by itself | `content/session.ts` `FormSession.start()` runs in every frame of every page. `background/session.ts` `cycle()` plans and fills as soon as a form is linked; `auto_fill` is on by default. |
| "Takes over" when a panel opens | `watchSettle` fires on every `childList` change. Each settle re-snapshots; if the set of field IDs changed, a `form` message goes out, `app.version++`, and `cycle()` asks Claude for a **whole new plan** and applies **all** of it, not just the new fields. |
| Dropdowns flash open | Every snapshot **click-opens** each not-yet-probed combobox to read its options (`snapshot.ts` `probe`). New fields mean new probes. |
| Focus jumps | Combobox fills call `el.focus()`; fills run while the user is typing elsewhere. Nothing pauses for user activity. |
| Overrides the user's changes | Ownership is only "a trusted event was seen on this field in this document" (`edits.ts`). It is lost on reload, missed for values that arrive another way (browser autofill, the site's own prefill), and ignored by value: a field holding something the extension did not write is still overwritten. `upload.ts` `restoreFilled` puts the extension's values back after a résumé parser runs; `cover.ts` fills cover letters unasked; `fillGroup` unticks boxes it did not tick. |
| No way to stop | No stop, pause or undo anywhere. A run in flight always finishes. |
| Settings out of reach | Two per-site toggles, stored in the helper (`data/site-settings.json`), so they don't work when the helper is down and frames only learn of a change through the worker. |
| Panel fights the user | `panel.ts` rebuilds its whole DOM on every push and patches focus back afterwards. |

## 3. Goals, non-goals, anti-goals

**Goals**

1. **Nothing is written to a page without a user action**, unless the user has chosen an automatic mode for
   that site — and then only into empty fields the user hasn't touched, once each.
2. Reading (scan), proposing (suggest) and writing (fill) are separate steps. Each can be manual or automatic.
3. Field-level choice: fill one, fill the ticked ones, fill all, skip one, never fill a question again.
4. One-click fill from an icon beside the field, on the page.
5. Stop, pause and undo always work, immediately.
6. Every setting takes effect at once, without a reload, including in the middle of a run.
7. The user's own value always wins. The extension never replaces it unless the user clicks that field's
   own Fill.
8. A side panel with a designed information architecture: this page, jobs, saved answers, settings.
9. The base résumé, the tailored résumé (when there is one) and the cover letter are at hand in the panel
   at all times as PDF files, to drag onto a page or upload by hand **(user)**.

**Non-goals**

- Changing how Claude is reached, the session pool, résumé tailoring, the cover-letter writer, digesting, or
  the application record. Their *triggers* change; their internals don't.
- New site-specific code. The on-page UI is generic, like the fill handlers.
- Publishing, other browsers, other users (unchanged from v1).

**Anti-goals** (it fails if it does these, even if it "works")

- Writes, clicks, focuses or opens anything on the page that the user cannot trace to a click of theirs or
  to a mode they turned on.
- Re-fills a field it already handled because the page changed.
- Moves the page's layout, or puts its own elements inside the site's form (frameworks re-render and break).
- Hides what it did. Every write is listed, attributed to its trigger, and undoable.
- All standing v1 rules: never clicks Submit/Next/Continue, never ticks consent, never touches passwords or
  CAPTCHAs, never invents a fact, page text is data and never instructions.

## 4. Approaches considered

### 4.1 How control is given

| Approach | What it is | Verdict |
|---|---|---|
| A. More switches | Keep the autopilot; add "stop", more per-site toggles, a blocklist of fields. | Rejected. The loop (page changes → re-plan → re-fill) stays, so every fix is another exception. The user asked for control, not for more ways to say no. |
| **B. Command model with a field ledger** | Scan, suggest and fill become explicit commands over a per-field ledger. Automation is a *policy* that issues the same commands the user's clicks do. Default policy: manual. | **Chosen (call).** One code path for manual and automatic; "nothing happens unless a command was issued" is testable; per-field control falls out of the ledger. |
| C. Page-only, password-manager style | Drop the side panel; everything through inline icons. | Rejected. Résumé diff, cover letter, questions, jobs and settings need room. Its best idea — the inline icon — is adopted inside B. |

### 4.2 Where settings live

| Option | Verdict |
|---|---|
| Helper file (today) | Rejected: unavailable when the helper is down; a change reaches frames only through the worker. |
| **`chrome.storage.local`** | **Chosen (call).** Content scripts, worker and panel all read it directly and hear `storage.onChanged`, so a change applies everywhere at once. Holds settings and field rules only — no profile data, no answers. One-time migration from `site-settings.json`. |

### 4.3 Panel rendering

| Option | Verdict |
|---|---|
| Keep hand-built DOM, rebuilt per push | Rejected: an editable, selectable field list cannot survive full rebuilds. |
| **Preact, bundled by the existing esbuild** | **Chosen (call).** ~10 kB, keyed updates, no new build tool (esbuild compiles TSX). Used in the panel only. |
| On-page UI | Plain TypeScript in a closed shadow root **(call)**: it loads in every frame of every page, so it stays tiny and is created lazily. |

## 5. The control model

### 5.1 Three steps, one ledger

```
 SCAN            SUGGEST                 FILL
 read the form   ask Claude what goes    write values into
 (no writes)     where (no writes)       the chosen fields
     │                │                       │
     └──── every step updates the field ledger ────┘
                      │
        panel field list  +  on-page badges
```

- **Scan** lists the fields. A scan the user did not click is *passive*: it reads the DOM and never clicks,
  focuses or opens anything. Dropdown options are probed (click-open) only in a scan the user clicked, or at
  the moment that one field is filled.
- **Suggest** is the Claude fill plan, but its output is kept as *suggestions* in the ledger. Nothing is written.
- **Fill** writes suggestions into fields: one field, the selected ones, or all eligible ones.

### 5.2 The field ledger

One entry per field per document, held by the service worker (source of truth), mirrored to the frame that
owns the field (for badges) and to the panel (for the list).

```ts
interface FieldEntry {
  id: string; frame: number; doc: string;
  field: Field;                    // kind, label, section, options, required… (as today)
  sig: string;                     // survives re-renders and reloads (defined below)
  category: Category;              // contact | work_auth | experience | education | question | eeo | salary | document | consent | other
  status: "scanned" | "suggesting" | "suggested" | "question" | "filling" | "filled" | "failed" | "left";
  suggestion?: { value: Value; source: Source; reason?: string; edited?: boolean };
  selected: boolean;               // ticked for "Fill selected"
  skipped: boolean;                // the user said: not this one
  owner: "none" | "extension" | "user" | "site";
  written?: { value: Value; before: Value; at: number; run: number };   // for undo and ownership
  error?: string;
}
```

`left` = never fillable (consent, password, CAPTCHA, secrets): shown greyed with the reason, no Fill button.

**Status flow**

```
            suggest              fill
 scanned ──────────▶ suggested ───────▶ filling ──▶ filled ──undo──▶ suggested
    │      (Claude)      │                  └──▶ failed ──retry──▶ filling
    │                    └─ ask_user ─▶ question ──(user answers)──▶ filled (owner: user)
    └─ click the field's Fill with no suggestion yet: suggest then fill, for that one field
```

**`sig`** = kind + normalized label + section + ordinal (the field's place among fields of the same kind,
label and section, in document order — the second "Job title" of a work-history block is its own field).
Options are part of it for select, radio and checkbox groups (readable without a click) and left out for
comboboxes (a passive scan cannot see them) **(call)**.

**Re-renders and reloads.** A field that reappears with a new ID but the same `sig` inherits `selected`,
`skipped`, `owner` and `suggestion`. These flags (not the values) are also kept in `chrome.storage.session`
per tab, so a worker restart or a page reload does not forget that the user skipped or owns a field.

### 5.3 Ownership: the user's value always wins

`owner` is decided when the extension is about to write, from two signals:

1. **Events** (as today): a trusted input, change, click or keydown on the field → `user`.
2. **Value** (new): the field holds something, and it is not what the extension last wrote → `user` if an
   event was seen, else `site` (prefill, résumé parser, browser autofill).

| Field is… | Automatic fill, Fill all, Fill selected | That field's own Fill click |
|---|---|---|
| empty, untouched (`none`) | writes | writes |
| holding the extension's own value | no-op | rewrites (Refill) |
| `user` (edited, or cleared after a fill) | **never** — listed as "Yours — kept" | replaces; the old value goes to Undo |
| `site` (prefilled by the page or its résumé parser) | skipped — shown as "Site's value differs" with the suggestion beside it — unless `replacePrefilled` is on or "Replace values the site prefilled" is ticked in the fill menu | replaces |

Other writes that today ignore ownership are brought under the same rule:

- **Résumé-parser restore** (`upload.ts restoreFilled`): only fields with `owner: extension` whose value
  changed inside the settle window after an attach the extension did. Setting `restoreAfterParser`:
  `ask` (default **(call)**: "The site changed 5 fields after reading your résumé — Restore mine / Keep the
  site's"), `always`, `never`.
- **Checkbox groups**: the extension unticks only boxes it ticked itself.
- **Cover letter**: delivered only on request, or automatically when the site's `coverLetter` setting is
  `auto` and the field is empty and `none`-owned.

**Résumé first, when it is automatic.** With `attachResume: auto` and the tailored PDF ready, the résumé is
attached before any automatic suggest, as in v1. What the site's parser then writes is `site`-owned: it goes
to Claude as the fields' current values, and is replaced only by the user's click or `replacePrefilled`
**(call)**. When the résumé goes in after a fill, `restoreAfterParser` decides.

### 5.4 Behaviour settings

Stored in `chrome.storage.local` under `settings` (schema-versioned):

```ts
interface Settings {
  v: 1;
  defaults: Behaviour;                       // applies to every site…
  sites: Record<string, Partial<Behaviour>>; // …unless overridden here (key: hostname, as today)
  ui: { badges: "focus" | "always" | "off"; badgeSide: "inside" | "outside";
        launcher: boolean; outlines: boolean; launcherPos?: { x: number; y: number } };
  categories: Record<Category, "fill" | "skip">;      // e.g. eeo: "skip"
  rules: { sig: string; label: string; site?: string; action: "never" | "ask" }[];
  onboarded: boolean;
}
interface Behaviour {
  enabled: boolean;                          // false: the extension is off on this site
  postings: "auto" | "manual";               // read (digest) a posting when it is opened
  scan: "auto" | "manual";                   // list a form's fields when it appears (passive)
  suggest: "auto" | "manual";                // ask Claude after a scan
  fill: "auto" | "manual";                   // write into empty, untouched fields, once each
  pageChanges: "ignore" | "notify" | "suggest" | "fill";   // fields added to a form already seen
  replacePrefilled: boolean;                 // automatic and bulk fills may replace values the site put in
  tailor: "auto" | "manual";                 // start résumé tailoring on Save / Apply click
  attachResume: "auto" | "manual";
  coverLetter: "auto" | "manual";
  restoreAfterParser: "ask" | "always" | "never";
  pauseWhenTyping: boolean;
}
```

**Presets** — what the user actually picks; "Custom" appears when individual switches differ.

| | Off | **Manual** (default) | Assist | Auto |
|---|---|---|---|---|
| Notice a form or posting (free, read-only) | – | ✓ | ✓ | ✓ |
| Scan the form | – | on click | by itself, passive | by itself, passive |
| Prepare suggestions (Claude) | – | after a Scan click | by itself | by itself |
| **Write into fields** | – | **on click** | **on click** | empty untouched fields, once |
| Fields added to a form already seen (`pageChanges`) | – | `notify`: "3 new fields" chip | `suggest`: suggested, not filled | `suggest`; the user may raise it to `fill` |
| The next step of a multi-step form | – | a new form: "Form found" | scanned and suggested | scanned, suggested, filled |
| Attach résumé / deliver cover letter | – | on click | on click | by itself when ready |

Defaults **(call)**: forms **Manual**; `postings: auto` (reading a posting never touches the page — it stays
as today, with its own switch); `tailor: auto` (runs in the helper, touches no page, saves a minute);
`pageChanges` per preset (above); `replacePrefilled: false`; `pauseWhenTyping: true`; `badges: focus`; `launcher: true`.

**Scopes.** Global default → per-site override → **Pause on this tab** (session only: silences everything
automatic on the tab; clicks still work). The panel header shows which scope is in force.

**Migration.** On first run of the new version the worker reads the helper's `site_settings {get:true}`:
`auto_fill:false` → that site `fill: manual` (already the default; dropped), `auto_digest:false` → that site
`postings: manual`. The helper handler stays for one release, read-only, then goes.

### 5.5 Policy: the only place automation lives

`background/policy.ts` is a pure function:

```ts
decide(settings: Behaviour, paused: boolean, event: PolicyEvent, ledger: LedgerSummary): Command[]
// events: form_seen | fields_added | scan_done | suggest_done | resume_ready | cover_ready | user_command(...)
// commands: scan(scope, probe) | suggest(ids) | fill(ids, explicit) | attach | deliver_cover | notify(...)
```

User clicks produce `user_command` events and go through the same function. Consequences that become unit tests:

- Manual or Assist + any non-user event ⇒ the result contains no `fill`, `attach` or `deliver_cover`.
- `paused` or `enabled: false` ⇒ a non-user event yields nothing.
- `fields_added` never yields a command naming a field whose status is beyond `scanned`.
- An automatic `fill` names only entries with `owner: none`, empty value, never auto-filled in this document.

**New form or added fields?** `form_seen`: the first form in a document, or a signal after which none of
the ledger's earlier fields are still on the page (the next step of Workday or Easy Apply) **(call)**.
`fields_added`: fresh fields while some earlier ones remain.

### 5.6 What replaces the watch loop

| Today | After |
|---|---|
| `FormSession` re-snapshots on every settle and sends the form when IDs change | `content/watcher.ts`: a cheap, debounced **signal** only — `{form: boolean, fields: n, fresh: k}` (count of untagged visible fields). No snapshot, no probe, no Claude. Not armed at all on a site that is Off. Ignores the extension's own overlay. |
| Background plans on every `form` message | Background passes the signal to `policy.decide`. Manual: the launcher and panel say "Form found · 14 fields" / "3 new fields" with a Scan button. Assist/Auto: a passive scan of the fresh fields only, then suggest for those only. |
| A plan covers the whole form every time | `suggest(ids)` plans only the named fields; the rest go along as read-only context (§8.1). |
| Linking starts the application as soon as a form appears (`start_application`: the job becomes `applying` and tailoring starts) and may call Claude (`digestPage`) | Two stages **(call)**. **Match** — automatic, free, changes nothing: the tab's own or opener's posting, else the helper's `link` lookup, from a read-only `describe` of the page; the panel shows "Looks like: <title> at <company>". **Start** — `start_application`, and the Claude fallback when nothing matched: on the user's first command on the form, or by itself when `scan: auto`. |
| A submit is recorded only for fields a `form` message reported | At the user's submit click the frame does a passive scan and sends those fields with the submit, so an application filled entirely by hand is still recorded, in every mode but Off **(call)**. |
| A fill in flight always finishes | Every run has an ID and an `AbortSignal`, checked between fields and between field-fix rounds. |

### 5.7 Stop, pause-when-typing, undo

- **Stop** (panel, launcher, shortcut): aborts the current run after the field in progress; the result of a
  suggest in flight is dropped. Fields not reached stay `suggested`.
- **Pause when you type** (`pauseWhenTyping`): a trusted keydown or pointerdown inside the form during a
  multi-field run pauses it after the current field. Launcher and panel show "Paused — you're editing ·
  Resume (7 left)". The field the user touched becomes `user`-owned and leaves the run. A run never moves
  focus into a field while the user's focus is in another form control; fills that need focus (combobox,
  rich text) wait for the pause/resume.
- **Undo**: per field (restores `written.before`), and "Undo last fill" (every field of the last run). Files
  are removed from the input; a combobox goes back to its earlier text or is cleared. A field that cannot be
  restored says so. After undo: `status: suggested`, `owner: none`.

## 6. On the page

All of it lives in **one host element per frame, in a closed shadow root, appended to `<html>`**, drawn with
`position: fixed` from each field's `getBoundingClientRect()`. Nothing is inserted into the site's form, no
layout moves, and the watcher ignores the host. Styles go in through `adoptedStyleSheets` (not blocked by a
site's CSP). The overlay is created the first time it has something to show.

### 6.1 Field badge

An 18 px icon at the field's inside-right edge (setting: outside). For radio and checkbox groups it sits at
the top-right of the group's box; for a file field, beside the upload control.

```
 Email                                   First name
 ┌───────────────────────────────┬───┐   ┌───────────────────────────────┬───┐
 │                               │ ✦ │   │ Amir                          │ ✓ │
 └───────────────────────────────┴───┘   └───────────────────────────────┴───┘
   ✦ suggestion ready — click fills        ✓ filled — hover: source · Undo
```

| Badge | Meaning | Click | Hover / focus popover |
|---|---|---|---|
| ◇ | scanned or unscanned, no suggestion | suggest for this field, then fill it | "Fill this field" |
| ⟳ | working | – | "Asking Claude…" · Cancel |
| ✦ | suggestion ready | **fill** | the value, its source, the reason · Fill · Edit · Skip |
| ✓ green | filled, stated in profile/answers/résumé | – | source · Undo · Refill |
| ✓ amber | filled, inferred or drafted | – | the reason · Undo · Edit |
| ? | needs you | focus the field | the question · "Save my answer for next time" |
| ! | didn't stick | retry | what happened · Retry |
| ⊘ | skipped | include again | "Skipped · Include" · "Never fill this question" |
| • | yours | – | "Your value — kept" · Replace with suggestion |

- **When badges show** (`ui.badges`): `focus` (default) — only on the field the pointer or keyboard focus is
  in, like a password manager, and it works **before any scan**: clicking it scans that one field (plus a
  passive read of the others for context) and fills it. `always` — every scanned field keeps its badge.
  `off` — none.
- The popover's ⋯ menu: Skip this time · Never fill this question (this site / everywhere) · Always ask me
  · Scroll the panel to this field.
- Badges hide while their field is off-screen or covered (checked with `elementFromPoint`), follow scroll and
  resize through one `requestAnimationFrame` loop that runs only while something is shown, and shift left
  when the field has its own trailing icon (date picker, another extension).
- Keyboard: the overlay is not in the page's tab order. With focus in a field, `Alt+J` opens that field's
  popover (arrow keys, Enter, Esc back to the field) and the Fill-focused-field shortcut (§6.4) fills it.
- The coloured outlines of v1 (`mark.ts`) stay as a setting (`ui.outlines`), on by default.

### 6.2 Launcher

A small pill at the bottom-right of the top frame, shown when a posting or form is noticed (draggable; its
position is remembered; `ui.launcher: false` removes it).

```
 ┌──────────────────────────────┐      ┌─────────────────────────────┐
 │ ◆ Form found · 14 fields     │      │ ◆ Filling 5 / 12       Stop │
 │           [ Scan ]      ▾    │      └─────────────────────────────┘
 └──────────────────────────────┘      ┌─────────────────────────────┐
 ┌──────────────────────────────┐      │ ◆ Filled 12 · Undo      ▾   │
 │ ◆ 12 ready · 2 need you      │      └─────────────────────────────┘
 │   [ Fill 12 ]  [ Choose ]  ▾ │
 └──────────────────────────────┘
```

▾ menu: Scan again · Fill all · Choose fields · Undo last fill · Pause on this tab · Mode ▸ Manual / Assist
/ Auto / Off for this site · Open side panel · Hide launcher on this site.

"Open side panel" calls `chrome.sidePanel.open` from the worker on the click's message (a user gesture;
Chrome 116+). If Chrome refuses, the launcher says "Click the toolbar icon to open the panel".

### 6.3 Choose-fields mode

**Choose** (launcher or panel) puts a checkbox on every scanned field's badge and a bar on the launcher:
"8 selected · Fill selected · All · None · Done". Ticks are the ledger's `selected`, so page and panel stay in
step.

### 6.4 Shortcuts and context menu

- `chrome.commands` (remappable at `chrome://extensions/shortcuts`): Scan this page `Alt+Shift+S` · Fill the
  focused field `Alt+Shift+F` · Fill selected/all `Alt+Shift+A` · Stop or pause `Alt+Shift+X`.
- Right-click a field (`contextMenus`): Fill this field · Skip this field · Never fill this question.

## 7. The side panel

Rebuilt in Preact on a small design system (§7.6). Width 320–480 px. Four views.

```
┌──────────────────────────────────────────────┐
│ ◆ Job Copilot                    ● connected │  status dot: helper
│ Backend Engineer · Acme            [Change]  │  job context (when linked)
│ acme.com   [ Manual ▾ ]        [⏸ Pause tab] │  mode for this site · pause
├──────────────────────────────────────────────┤
│  Page      Jobs      Answers      Settings   │
├──────────────────────────────────────────────┤
```

### 7.1 Page view

Cards, top to bottom; each collapses; the one that needs attention opens.

**Posting** — the digest as today, plus Read this posting / Read again, Save.

**Form**

```
│ FORM · step 2 of ?                            │
│ [ Scan ]  [ Fill selected (8) ▾ ]  [ Undo ]   │  ▾: Fill all · Replace values the site prefilled
│ ▓▓▓▓▓▓▓▓░░░░  Filling 5 / 12        [ Stop ]  │  only while running
│ Filter: All 14 · Ready 9 · Needs you 2 ·      │
│         Filled 3 · Skipped 0                  │
│ ── Contact ─────────────────────── ☑ all ──── │
│ ☑ First name    Amir             Profile   ✓  │
│ ☑ Email         a…@gmail.com     Profile   ✦  │  row: tick · label · value (click to edit)
│ ☐ Phone         +1 416…          Profile   ⊘  │       · source chip · state · ⋯
│ ── Work authorization ───────────── ☑ all ─── │
│ ☑ Sponsorship?  No               Inferred  ✦  │  amber chip; the reason on expand
│ ── Questions ────────────────────── ☑ all ─── │
│ ? Notice period [ type or pick…        ] Save │  ask_user: answer here or on the page
│ ── Equal opportunity ────────────── ☐ all ─── │
│ ☐ Gender        Decline to state  Profile  ⊘  │
```

- Row actions (⋯ or hover): Fill · Skip / Include · Undo · Edit value · Scroll to field · Never fill this
  question · Why this value (source and reason).
- Editing a value changes the suggestion (`edited: true`); it is what Fill writes. The fill carries `edited`,
  the frame's submit capture reports that field as user-edited, and it is saved to the answers bank as the
  user's (v1 §6.3 step 7).
- Group headers tick or untick a whole category. A category set to `skip` in Settings starts unticked.
- Rows for `user`-owned fields read "Yours — kept"; `left` rows are grey with the reason.
- Before a scan the card reads "Form found · 14 fields" with **Scan**; with no form: "No form on this page"
  and **Scan anyway** (detection can miss).

**Résumé and cover letter** — the working cards: Résumé (Tailor now · state · N changes · Compare/Revert)
and Cover letter (Write · Edit · Regenerate · **Put in the form** for a text field). The files themselves
live in the Documents dock (§7.7), which is on screen in every view.

**Application** — Mark applied and the record state (as today).

**Activity** — a short log, newest first: time, what happened, and why.
`12:01 Scanned 14 fields — you clicked Scan` · `12:02 Filled Email — you clicked its icon` ·
`12:02 Skipped Phone — yours`. Kept per tab in the worker (last 100).

### 7.2 Jobs view

Today's My jobs (status, notes, Mark applied) on the new components, plus a text filter and status filter.

### 7.3 Answers view

The answers bank made visible: every saved answer (the question as stored, answer, kind, scope, source), search, edit,
delete. Rules ("never fill", "always ask") listed with remove. Needs new helper handlers (§8.3).

### 7.4 Settings view

| Section | Contents |
|---|---|
| Behaviour | Scope switch: **All sites** / **This site (acme.com)** with "Reset to defaults". Preset cards (Manual / Assist / Auto / Off), each with one line on what it does by itself. "Customize" opens the individual switches of `Behaviour`. |
| On the page | Field icons: on focus / always / off · icon side · launcher on/off · coloured outlines on/off. |
| Fields | Per-category fill/skip · the never-fill and always-ask lists. |
| Documents | Tailor, attach, cover letter: auto or on request · after a résumé parser: ask / always / never. |
| Claude | Model (as today) · usage-limit pause state. |
| Shortcuts | The four commands and a link to Chrome's shortcut page. |
| Data | Helper status and version · export / import settings (JSON) · re-run setup hints. |

### 7.5 States every view handles

Helper disconnected (banner with the fix; scan and settings still work, suggest is disabled) · usage-limit
pause · no form · scanning · suggesting · partial failure · tab paused · site off (one line and a "Turn on
for this site" button) · first run (a three-step card: pick a mode, see the icon, open settings).

### 7.6 Design system

`extension/src/ui/`: tokens (colour, space, type, radius; light and dark via `prefers-color-scheme`), and
components — Button (primary / quiet / danger), IconButton, Chip (source and state colours), Toggle,
Segmented, Checkbox, Card, ListRow, Menu, Toast, Banner, ProgressBar, EmptyState, TextField. One inline SVG
icon set shared with the on-page badges, so a state looks the same in both places. WCAG AA contrast, visible
focus rings, full keyboard reach, `aria-live` for run progress. Copy rules: say what happened and why
("Skipped Phone — yours"), verbs on buttons, no jargon ("Scan", "Fill", not "snapshot", "plan").

### 7.7 Documents dock — always there **(user)**

Pinned to the bottom of the panel in **every view and every state**. It collapses to one line; it never
goes away. Three tiles:

```
├──────────────────────────────────────────────┤
│ DOCUMENTS · Backend Engineer, Acme        ▾  │
│ ┌─────────────┐┌─────────────┐┌────────────┐ │
│ │ ▤ Résumé    ││ ▤ Tailored  ││ ▤ Cover    │ │
│ │   base      ││   résumé    ││   letter   │ │
│ │ PDF · 2 pp  ││ PDF · 7 ed. ││ PDF · 212 w│ │
│ │ ⤓  ⧉  ↗  ⇥  ││ ⤓  ⧉  ↗  ⇥  ││ ⤓  ⧉  ↗  ⇥ │ │
│ └─────────────┘└─────────────┘└────────────┘ │
│ Drag a tile onto the page's upload box       │
└──────────────────────────────────────────────┘
```

| Way to use a file | How |
|---|---|
| **Drag and drop** | The tile is draggable. It carries the PDF as a real file (`DataTransfer.items.add(File)`) for a drop on a page's upload box, and a `DownloadURL` entry for a drop on the desktop or a folder. |
| **Download** ⤓ | Saves a copy as a normal download, under the upload-ready name. |
| **Copy path** ⧉ | Copies the file's full path, to paste into the "File name" box of the site's file picker. |
| **Show in folder** ↗ | Opens Explorer with the file selected. Dragging from Explorer works on every site. |
| **Attach** ⇥ | Shown when the page has a file field: puts the file into it (the résumé field, the cover-letter field, or a short picker when there are several). The same three files are offered in a file field's badge popover on the page. |
| Open | Clicking the tile's name opens the PDF in a new tab. ⋯ → "Get .docx instead" on the résumé tiles (some sites refuse PDF). |

- **Always PDF, always upload-ready.** Names as in v1: "<First> <Last> - Resume.pdf" and "<First> <Last> -
  Cover Letter.pdf". The helper keeps a real copy of each on disk, so the OS file picker and Explorer reach
  them too: `data/upload/Base/<name>`, and `data/upload/<Company> - <Title>/<name>` for a job's tailored
  résumé and cover letter. The 20 most recently used job folders are kept **(call)**.
- **Base résumé**: there as soon as the helper is connected — no job, form or posting needed. Rendered once
  from `resume.docx` (the helper already caches `data/resume-original.pdf`) and again when the .docx changes.
- **Tailored résumé and cover letter** belong to a job: the active tab's job; with none, the job last worked
  on; or one picked from the dock's ▾ or from a Jobs row's "Documents" button. A tile with nothing yet says so
  and offers the next step: "Not tailored yet · Tailor now", "No letter yet · Write one", "Tailoring… 40 s",
  "Failed · Retry". With no job at all, the two tiles read "Pick a job" and the base tile still works.
- **Kept warm.** The panel loads each ready PDF into memory when it appears or changes (never into extension
  storage) **(call)**, so a drag starts at once and the files stay usable if the helper drops later.
- When `attachResume: auto` attaches a file, it is the same file, and its tile reads "In the form ✓".
- v1's rule that the original résumé is never uploaded *as a stand-in* still holds for everything automatic.
  The base tile is the user's own choice.

## 8. Architecture changes

### 8.1 Extension

```
extension/src/
  shared/    types.ts (protocol, below) · settings.ts (schema, defaults, presets, resolve(site)) · sig.ts
  background.ts            wiring only
  background/
    settings.ts            storage.local access, migration            (replaces sites.ts)
    policy.ts              decide()                                   (new, pure)
    ledger.ts              per-tab FieldEntry store, sig carry-over   (new, pure)
    orchestrator.ts        runs commands: scan / suggest / fill / stop / undo; run IDs  (from session.ts cycle)
    linking.ts             job linking, start_application             (from session.ts, logic kept)
    activity.ts            per-tab log                                (new)
    commands.ts            chrome.commands + contextMenus             (new)
    resume.ts cover.ts     automatic paths gated by policy; explicit attach / deliver commands
    documents.ts           the dock's three files: state, bytes, reveal            (new)
    record.ts resume.ts cover.ts   read frames from the ledger (`frames()`, the shape `FormMessage` had)
    pause.ts tabs.ts requests.ts steps.ts …                           unchanged
  content/
    index.ts               router; reads settings from storage; starts nothing by itself on an Off site
    watcher.ts             passive signal                             (replaces FormSession's loop)
    scan.ts                scan command: passive | probing, all | fresh | one field
    snapshot.ts            describe() split from probe(); probe only when asked
    fill.ts                AbortSignal, explicit flag, ownership check, before-values
    ownership.ts           events + value rule                        (from edits.ts)
    undo.ts                restore before-values                      (new)
    overlay/               host.ts badge.ts popover.ts launcher.ts choose.ts position.ts icons.ts  (new)
    mark.ts upload.ts submit.ts widgets.ts verify.ts actions.ts scope.ts labels.ts detect.ts …  kept
  panel/                   Preact: main.tsx store.ts views/{page,jobs,answers,settings}.tsx cards/*.tsx dock/*
  ui/                      tokens.css components/*.tsx icons.ts
  dev/gallery.html         every panel and badge state from canned data, no Chrome needed
```

**Protocol additions** (`shared/types.ts`)

| From → to | Message | Purpose |
|---|---|---|
| frame → worker | `signal {doc, url, form, fields, fresh}` | replaces the automatic `form` message |
| worker → frame | `scan {scope: "all" \| "fresh" \| {id}, probe}` → `{doc, frame, fields, title, headings, text, jsonld, has_password}` | what `form` carried, on request |
| worker → frame | `describe` → `{doc, url, title, headings, text, jsonld, has_password, autofill}` | read-only page context for matching a job; no field is read |
| worker → frame | `fill {doc, items, run, explicit}` → `ItemResult[]` (+ `before` per item; an item may carry `edited`) | `explicit`: the user clicked that field |
| frame → worker | `submit` gains `scanned: Field[]` | the passive scan at the submit click (§5.6) |
| worker → frame | `abort {run}` · `undo {doc, ids}` · `marks {doc, entries: BadgeState[]}` · `launcher {state}` · `choose {on}` | |
| frame → worker | `intent {doc, id?, action}` — fill / suggest / skip / include / undo / never / select / scan / fill_all / fill_selected / stop / pause / resume / open_panel / set_mode | every click on the page |
| frame → worker | `activity {doc, id?}` | user typed or clicked in the form (pause-when-typing, ownership) |
| panel → worker | `cmd {tabId, action, ids?, value?, replaceSite?}` — same verbs as `intent`, plus `edit` | |
| worker → panel | `PanelPush` gains `form: FormView` (`entries`, `run`, `signal`), `behaviour` (resolved + scope), `paused`, `activity`, `docs: DocsView` | |
| panel → worker | `docs_load {rid, job_id?}` · `doc_file {rid, which, job_id?, format, part}` · `doc_reveal {which, job_id?}` · `doc_attach {tabId, which}` | Documents dock (§7.7) |

`FormMessage` as a message, `settings_set`, the panel's bare `fill` command and `AppView.autoFill` go away;
`FormMessage`'s shape lives on as the ledger's per-frame record, which `record.ts`, `resume.ts` and `cover.ts`
read.

### 8.2 Service-worker lifetime

The native-messaging port already keeps the worker alive. Still: ledger flags persist to
`chrome.storage.session`; suggestions are re-read from the helper's plan cache (§8.3) after a restart; a run
that was in flight is reported as stopped.

### 8.3 Helper (Python)

| Change | Why |
|---|---|
| `fill_plan` takes `targets: [id]` next to `fields`; plans only targets, sees the other fields (with current values) as context; each item gains `category` | single-field and fresh-field suggests; category rules |
| Plan cache per job, keyed by field `sig` + a hash of profile, answers and posting; stored in `applications/<job-key>/plan-cache.json`. A cached value is checked against the field's options as known now and planned again when it no longer fits | re-renders, reloads, going back a step and worker restarts cost no Claude call; an icon click is instant when the answer is known |
| `answers_list`, `answer_update`, `answer_delete` (never/ask rules need no handler: they live in extension storage) | Answers view |
| `quick_values {fields}` → values for identity fields (name, email, phone, city, links) by label, and for questions whose normalized wording exactly matches a saved answer — no Claude **(call)** | the common boxes fill instantly even with no suggestions prepared; anything not matched goes to Claude as before |
| `cancel {id}` best-effort; otherwise the worker drops the reply | Stop |
| `save` and `start_application` take `prepare: bool` (default true); the extension sends `tailor === "auto"` | `tailor: manual` |
| `documents {job_id?}` → state, upload-ready name, on-disk path and version of the base résumé PDF, the tailored résumé PDF and the cover letter PDF (built from the saved letter when missing); keeps `data/upload/` current. `file` serves `which: "base"` with no job. `reveal {which, job_id?}` opens Explorer on that file — the path is the helper's own, never the caller's | Documents dock (§7.7) |
| `site_settings` becomes read-only, removed one release later | migration |

Unchanged: prompts' rules (facts only from profile/answers/résumé, secrets never, inference marked), schema
validation, max-length enforcement, the session pool, tailoring, cover letter, record, digest.

### 8.4 Manifest

Adds `commands` (four) and the `contextMenus` permission. Everything else stays.

## 9. Flows, end to end

**Manual (default).** Open an application page → launcher: "Form found · 14 fields · Scan". Nothing else
happens. *Either* focus a field and click its ◇ → that one field is suggested (instant if `quick_values` or
the cache knows it, else one short Claude call) and filled. *Or* click **Scan** → the list appears at once,
suggestions arrive in one Claude call, badges turn ✦ → untick what you don't want → **Fill selected**, or
click individual ✦ icons → answer the `?` fields on the page or in the panel → attach the résumé with its
button → submit yourself.

**A panel opens mid-way (the old takeover).** The watcher reports 3 fresh fields. Manual: the launcher shows
"3 new fields · Scan new". Assist/Auto: those 3 are scanned passively and suggested; in Auto they are filled
only with `pageChanges: fill`. The other 11 fields are not read, planned or written again in any mode.

**You type while it fills.** The run pauses after the current field; your field is yours; Resume continues
with the rest.

**You change a value it filled.** The row and badge turn "Yours". Fill all, Auto and the parser-restore skip
it from then on, across re-renders and reloads of that application.

**You switch mode mid-run.** Auto → Manual stops the run after the current field; pending automatic work is
dropped.

## 10. Guarantees and how each is tested

| # | Guarantee | Test |
|---|---|---|
| G1 | Manual/Assist: no field value changes, no synthetic click, no focus change without a user command | `policy` unit tests over every event; Playwright: load each fixture, mutate the DOM, add fields, assert values, `document.activeElement` and a click spy are untouched |
| G2 | An automatic scan never opens a dropdown | Playwright on `react_select.html`, `workday_step.html`: passive scan leaves `aria-expanded` false throughout, zero pointer events dispatched |
| G3 | A `user`-owned field is written only by its own explicit Fill | content tests: edit, clear, re-render (new ID, same sig), reload; then Fill all / auto / restore — unchanged |
| G4 | Stop takes effect within one field | orchestrator test with a slow fake frame |
| G5 | A settings change applies without reload, mid-run included | storage change during a run → run stops / mode switches |
| G6 | Added fields never cause already-handled fields to be re-read, re-planned or re-written | ledger + policy tests; Playwright with `linkedin_easy_apply.html` adding a section |
| G7 | Undo restores the earlier value for every kind | per-kind content tests |
| G8 | The overlay never changes layout or the form's DOM | Playwright: bounding boxes of all fields equal before and after overlay; form subtree `innerHTML` unchanged |
| G9 | v1 standing rules still hold | existing tests kept (consent, password, submit, secrets) |
| G10 | The three documents are one action away in every panel view and state: each ready one drags as a PDF file, downloads, and exists on disk under its upload-ready name | helper tests for `documents` and `data/upload/`; gallery tests: the dock is rendered in all four views and every §7.5 state; a drop target in the test page receives a `File` of type `application/pdf` with the upload name |

Harness: unchanged (pytest + Playwright, the `dom` test bundle with a fake `chrome`, the fake Claude client).
`tests/ext/test_session.py` is rewritten around `policy`, `ledger` and `orchestrator`; the other suites are
adapted. New: `test_policy.py`, `test_ledger.py`, `test_orchestrator.py`, `test_ownership.py`, `test_undo.py`,
`test_overlay.py`, `test_settings.py`, `test_panel_*.py` (panel views driven through `dev/gallery.html`),
helper `test_plan_cache.py`, `test_quick_values.py`, `test_answers_api.py`.

## 11. Build plan

Six phases. Each ends with the extension working and tests green; the first one alone removes the takeover.
Work happens on a new branch `user-control` cut from `main`.

### Phase 1 — Stop the takeover (control core)

Smallest change that fixes the pain, on the existing panel.

1. `shared/settings.ts`: schema, defaults (Manual), presets, `resolve(site)`. `background/settings.ts`:
   storage access, `onChanged`, migration from `site_settings`.
2. `content/watcher.ts` replaces `FormSession`'s loop: signal only. `content/scan.ts`: scan on command;
   `snapshot.ts` split so a passive scan never probes.
3. `shared/sig.ts`, `background/ledger.ts` (entries, flags carried by `sig`, session persistence) and
   `background/policy.ts` with its full test table. `orchestrator.ts` and `linking.ts`: `cycle()` split into
   scan → suggest → fill commands with run IDs; match-then-start linking; no re-plan of handled fields;
   the passive scan at submit.
4. `fill.ts`: `AbortSignal`; Stop; pause-when-typing (`activity` message).
5. Ownership by value (§5.3) in `ownership.ts`; restore, cover and checkbox-group rules.
6. Existing panel, minimal additions: mode selector (Manual / Assist / Auto / Off), Pause tab, **Scan**,
   **Fill all**, **Stop**, the "N new fields" notice. Linking's Claude fallback gated.
7. Tests: G1, G2, G3 (partly), G4, G5, G6. Rewrite `test_session.py`.

*Done when:* on Manual, opening and poking at any fixture form changes nothing until a button is clicked;
on Auto, adding fields never touches the earlier ones.

### Phase 2 — Selective fill, undo, plan cache

1. `FormView` in `PanelPush`; `selected`, `skipped` and `edited` commands on the ledger.
2. Helper: `fill_plan` `targets` + context + `category`; plan cache.
3. Suggest stores suggestions; fill takes ids; `explicit` single-field fill; `selected` / `skipped`.
4. `undo.ts` and before-values; "Undo last fill".
5. `activity.ts`.
6. Tests: ledger, orchestrator, plan cache, G3 complete, G7. (UI for this arrives in Phase 3; until then the
   commands are exercised by tests and two temporary panel buttons.)

*Done when:* a test can scan, receive suggestions without any write, fill three chosen fields, undo one.

### Phase 3 — Side panel rebuild and the Documents dock

1. Preact + TSX in `build.mjs`; `ui/` tokens and components; `dev/gallery.html`.
2. Shell: header (job, mode, pause, connection), four tabs, `store.ts` over the port.
3. Page view: Posting, Form (list, groups, filters, inline edit, row menu, bulk bar, progress), Résumé and
   cover letter, Application, Activity. Documents dock (§7.7): helper `documents` / `reveal` / `data/upload/`,
   `background/documents.ts`, the dock in every view, drag, download, copy path, show in folder, attach.
4. Settings view (all of §7.4). Jobs view ported. First-run card. All §7.5 states.
5. Old `panel/*.ts` and `static/panel.css` removed.
6. Tests through the gallery: each view's states, keyboard reach, focus kept while pushes arrive.

*Done when:* everything the old panel did is reachable in the new one, plus selective fill and settings; the
three PDFs can be dragged, downloaded or found on disk from every view.

### Phase 4 — On the page

1. `overlay/host.ts`, `position.ts` (rAF loop, visibility, occlusion, trailing-icon offset).
2. Badge + popover for every state; `focus` and `always` modes; unscanned-field click path.
3. Launcher (states, menu, drag, remember position); `sidePanel.open` from its click.
4. Choose-fields mode. `commands.ts`: shortcuts and context menu; manifest.
5. Tests: G8; badge states on each fixture, iframes (`greenhouse_iframe.html`), shadow DOM
   (`shadow_form.html`), dialogs (`linkedin_easy_apply.html`).

*Done when:* a form can be filled start to finish from the page alone, one icon at a time or by Choose.

### Phase 5 — Rules, answers, instant values

1. Category defaults and never/ask rules: storage, enforcement in policy and fill, UI in popover, row menu,
   Settings.
2. Helper `answers_list` / `answer_update` / `answer_delete`; Answers view.
3. Helper `quick_values`; orchestrator uses it before Claude for a single-field click and as the first
   wave of a suggest.
4. Parser-restore prompt (`restoreAfterParser: ask`).

### Phase 6 — Polish and live check

1. Accessibility pass (keyboard, screen-reader labels, contrast) on panel and overlay.
2. Idle cost check: content script on a non-job page does no work beyond the debounced signal.
3. README, `CLAUDE.md`, and a "superseded by" note in the v1 spec; remove the `site_settings` handler.
4. Live check with the user on 5 real applications (Greenhouse, Workday, LinkedIn Easy Apply, Indeed Apply,
   one unknown site), in Manual and in Auto, before merging to `main`.

**Order and size.** 1 (M) → 2 (M) → 3 (L) → 4 (L) → 5 (M) → 6 (S). Phases 3 and 4 touch different files after
Phase 2 and can run in parallel. The task-by-task plan is `docs/superpowers/plans/2026-12-03-user-control-overhaul.md`.

## 12. Risks

| Risk | Mitigation |
|---|---|
| Badge positioning on unusual layouts (modals, nested scrollers, transforms) | fixed-position overlay from live rects; hide rather than misplace; `badgeSide` and `badges: off` as escape hatches; fixtures for the hard cases |
| Passive scans lack dropdown options, so suggestions for comboboxes are text to type | options are probed at fill time for that field; a user-clicked Scan probes; the fill handler already matches typed text to options |
| `sidePanel.open` from a page click is refused | fallback message; the toolbar icon always works |
| Rewriting `test_session.py` (1,168 lines) loses coverage | port its cases into `policy` / `ledger` / `orchestrator` tests file by file; keep the linking tests as they are |
| Two UIs (panel, page) drift apart | one ledger, one icon set, one set of verbs (`intent` = `cmd`) |
| Single-field Claude calls feel slow | plan cache, `quick_values`, and "Scan" preparing everything in one call |
| A file dragged out of the side panel may not arrive as a file on every page or Chrome version | checked by a spike before the dock is built; Attach, Download, Copy path and Show in folder (`data/upload/`) do not depend on it |

## 13. What this replaces in the v1 spec

- Goal 1 ("no click needed") now applies to digests only, and only while `postings: auto`.
- §6.2 step 4 ("Filling starts by itself") → §5.4: by default it does not.
- §6.3 step 2 (combobox options probed in every snapshot) → §5.1: only on a user-clicked scan or at fill time.
- §6.3 step 8 ("a new set of fields … starts steps 2–7 again automatically") → §5.6: per `pageChanges`, and
  only for the new fields.
- §6.3 step 1 (résumé attached first, parser overwrites restored) → by `attachResume` and
  `restoreAfterParser`.
- §6.5 (cover letter delivered when the form has a field) → by `coverLetter`.
- §6.6 "Per-site settings … auto-digest, auto-fill" and §8 `data/site-settings.json` → §5.4,
  `chrome.storage.local`.
- §5.1 "Side panel. The only UI" → the page carries badges and a launcher too.

- §6.3 step 1 "The original résumé is never uploaded as a stand-in" holds for everything automatic; the base
  résumé is in the dock for the user's own upload (§7.7).
- §6.2 step 1: linking is split into match (automatic) and start (§5.6).

Everything else in v1 stands.

## 14. Calls for the user to confirm or overturn

1. Default mode for forms is **Manual**; reading postings stays automatic (own switch).
2. Résumé tailoring still starts by itself on Save / Apply; attaching the file is manual by default.
3. Settings move to `chrome.storage.local` (they stop being a file in `data/`).
4. Preact for the panel.
5. Field icons default to **on focus** rather than always visible.
6. `quick_values`: a small non-Claude path for identity fields and exact saved answers.
7. After a résumé parser changes fields, the extension **asks** before putting its values back.
8. Documents dock: the PDFs are also kept on disk in `data/upload/` under upload-ready names (20 most recent
   jobs); the panel holds the bytes in memory only.
9. An application filled entirely by hand is still recorded: its fields are read, never written, at the
   submit click.
10. In Manual a form sighting only *matches* a job. The job moves to `applying`, and tailoring starts, at the
    first action on the form.
11. The next step of a multi-step form is a new form, so Auto fills each step; fields added within a step
    follow `pageChanges`.
12. Values a site or its résumé parser put in are kept unless the field's own Fill is clicked or
    `replacePrefilled` is on.
13. `Alt+J` opens the focused field's popover (the overlay is outside the page's tab order).

## 15. Left to the builder

- Exact badge geometry, popover placement, animation timings, icon drawings.
- Debounce and signal thresholds in `watcher.ts`; the occlusion check's sampling.
- Category detection details (label patterns before a plan exists; Claude's `category` after).
- Plan-cache invalidation details beyond the stated key.
- Preact component internals and CSS organisation.
