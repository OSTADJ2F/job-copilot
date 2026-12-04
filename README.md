<div align="center">

# Job Copilot

**Apply to jobs at the speed you read them.**

A Chrome extension and a local Claude-powered helper that sum up every job posting you open, fill the
application, tailor your résumé to the role, draft the cover letter, and keep track of every
application. You review everything, and you always press Submit yourself.

[![CI](https://github.com/OSTADJ2F/job-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/OSTADJ2F/job-copilot/actions/workflows/ci.yml)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Chrome-blue)
![Python](https://img.shields.io/badge/python-3.13%2B-blue)
![TypeScript](https://img.shields.io/badge/extension-TypeScript%20%C2%B7%20MV3-blue)
![Claude](https://img.shields.io/badge/powered%20by-Claude-d97757)

</div>

---

## Why

Job boards and applicant tracking systems all ask the same questions in different shapes. Scripted
autofill breaks on every new widget, and copy-pasting your résumé into the twentieth form of the day is
where good applications go to die. Job Copilot puts Claude where the variation is (reading the posting,
understanding the form, choosing the answer, tailoring the wording) and keeps plain code where
guarantees matter (what gets clicked, what gets saved, what counts as a fact about you).

## What it does

| | |
|---|---|
| **Posting digest** | Open a posting on LinkedIn, Indeed, Glassdoor or a company careers page and the side panel shows the essentials in seconds: title, company, location, work mode, salary, seniority, years required, stack, must-haves, nice-to-haves, restrictions and red flags. |
| **Form filling, on your command** | Scan a form, see a suggested value for every field, then fill one field, the ones you tick, or all of them, from the side panel, from the icon beside each field, from a right-click, or with a keyboard shortcut. Works on text fields, dropdowns, comboboxes, radio groups, checkboxes and file uploads, across iframes, shadow DOM and multi-step forms (LinkedIn Easy Apply, Indeed Apply, Greenhouse, Lever, Ashby, Workday and similar). Hard widgets are handled by a Claude-planned fix confined to that one field. Stop, Pause and Undo work at any point. |
| **Your way, per site** | Four presets (Manual, Assist, Auto, Off), set for every site or for one: Manual does nothing until you click; Auto reads, suggests and fills empty fields by itself. Rules keep a question untouched ("never fill") or always ask you, and whole kinds of question (equal opportunity, salary…) can stay unticked. Name, contact details and exact saved answers are suggested at once, without waiting for Claude. |
| **Infer everything, mark it** | Every value is outlined by where it came from: **green** for facts you stated, **amber** for anything inferred or drafted (with the reason shown in the panel), **red** for what is left to you. Your own edits are never overwritten. |
| **Tailored résumé** | Small, keyword-aware edits to the bullets, summary and skills of your master `.docx`, attached to the form as a PDF. Every change is listed in the panel and can be reverted one by one. |
| **Cover letters** | Drafted from the posting and your profile when a form asks for one (under 250 words), fact-checked, and delivered as text or as a PDF. |
| **Answers that learn** | The answers you submit are saved to your answers bank and reused for the same question on the next form. The **Answers** view lists them, with search, edit and delete. |
| **Application record** | Detects your submit, confirms it from the confirmation page (or one click on **Mark applied**), and files the posting, digest, résumé, cover letter and answers sent under `applications/<job>/`. |
| **My jobs** | A tracker in the panel for saved, in-progress and applied jobs, with outcomes (interview, offer, rejected, ghosted) and notes. It also keeps a CSV and an HTML dashboard up to date. |

## Guardrails

These are enforced in code, not only in prompts, and they are covered by the test suite.

- **You submit every application.** The extension never clicks Submit, Next or Continue, never ticks a
  consent box, and never touches a password field or a CAPTCHA.
- **Nothing is written unasked.** The extension writes to a page only on your command, unless you put the
  site in Auto. A value you typed is never replaced, and after a site reads your résumé you decide whose
  values stay.
- **No invented facts.** Facts about you come only from your profile, the answers you marked as
  factual, and your master résumé. The résumé and cover letter are fact-checked against those sources
  before you see them, and the check fails closed.
- **Your résumé stays yours.** The master file is never modified. Tailoring edits only blocks you
  allowed, changes each by at most ±15% and the whole document by at most 10%, never adds a number,
  and keeps the page count.
- **EEO questions follow your stated preference** and are never inferred. This covers Canadian
  employment-equity wording too.
- **Sensitive numbers are never stored.** Government ID, bank, card and password fields are left for you,
  never saved to the answers bank, and recorded as `[not recorded]`.
- **Page text is data, never instructions.** Everything taken from a web page reaches Claude inside
  marked data blocks, so a posting cannot steer what gets filled, saved or recorded.
- **Applications are never filed under the wrong job.** Each tab is linked to one job, and the link is
  dropped when you move to another posting or site.
- **Nothing crawls.** The extension reads only the pages you open.

## How it works

```mermaid
flowchart LR
    subgraph Chrome
        CS["Content scripts<br/>(every frame)"] <--> SW["Service worker"]
        SW <--> SP["Side panel"]
    end
    SW <-- "native messaging" --> H["Local helper<br/>(Python)"]
    H --> C["Claude Agent SDK<br/>(your Claude login)"]
    H --> D[("data/<br/>profile · answers · tracker")]
    H --> A[("applications/<br/>one folder per job")]
    H --> W["Word or LibreOffice<br/>(PDF rendering)"]
```

- **Extension** (TypeScript, Manifest V3): content scripts read the page and the form, and type into
  fields; the service worker links each tab to a job and coordinates the work; the side panel is the
  only UI.
- **Helper** (Python, launched by Chrome through native messaging): runs every Claude task, edits the
  résumé, renders PDFs, and owns the tracker database.
- **Claude** runs through the Claude Agent SDK on your existing Claude login, with no API key and no
  tools, skills or MCP servers. Every task uses Sonnet at low effort, with a warm client pool so
  digests start fast. When you hit a usage limit, automatic reading pauses until it resets.

## Requirements

- Windows 10 or 11 and Google Chrome
- Python 3.13 or later, and Node.js (LTS)
- [Claude Code](https://docs.claude.com/en/docs/claude-code) installed and signed in with a Claude
  subscription
- Microsoft Word for PDF rendering (LibreOffice works as a fallback)
- Your résumé as a `.docx` file

## Quick start

```powershell
git clone <this repository> job-copilot
cd job-copilot
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
npm --prefix extension ci
npm --prefix extension run build
.venv\Scripts\python.exe -m jobflow init
.venv\Scripts\python.exe -m jobflow helper-install
```

1. In Chrome, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**, and pick
   `extension\dist`.
2. Put your résumé at `data\resumes\resume.docx` and fill in `data\profile.yaml`, `data\preferences.yaml`
   and `data\answers.yaml`. If you use Claude Code, the `/job-setup` skill builds them from your résumé
   with you.
3. Run `.venv\Scripts\python.exe -m jobflow resume-map` once. It shows which résumé blocks tailoring may
   edit; adjust them with `--set <id>=editable|locked`.
4. Run `.venv\Scripts\python.exe -m jobflow helper-selftest` to confirm the helper reaches Claude.
5. Open a job posting and click the Job Copilot icon to open the side panel.

`data\` and `applications\` hold your personal data. They stay on your machine and are git-ignored.

## Using it

1. **Read.** Open a posting and the digest appears in the side panel. **Save** it to the tracker, or
   just click the site's Apply button.
2. **Fill.** On the application form the panel shows "Applying for: *title* at *company*". Press
   **Scan** to see a suggestion for every field, then fill one, the ones you tick, or all of them (in
   Auto, empty fields are filled by themselves). The panel lists what it inferred, what it drafted and
   what it left for you; answer those questions in the panel and they go straight into the form.
3. **Review.** Check the tailored résumé's changes and the cover letter in the panel, and revert or
   regenerate anything.
4. **Submit.** You press Submit. The application is recorded and the job moves to *applied*.
5. **Track.** Use **Jobs** to set outcomes and add notes. **Settings** chooses a preset for every site
   or for this one, the field icons and shortcuts, and which kinds of question stay untouched.

## Command line

Run each command as `.venv\Scripts\python.exe -m jobflow <command>`. With `--json` it prints one line of
JSON, and it exits non-zero on failure.

| Command | Use |
|---|---|
| `jobflow init` | Create `data\` and the database |
| `jobflow check` | Validate the profile, preferences and answers |
| `jobflow add <url>` | Add a posting found elsewhere |
| `jobflow list` / `show <id>` | Browse the tracker |
| `jobflow set-status <ids> <status>` / `note <id> "<text>"` | Update jobs |
| `jobflow answer add --from-json F` / `answer list` | Manage the answers bank |
| `jobflow stats` / `due` / `export` / `dashboard` | Funnel counts, follow-ups due, `tracker.csv`, `dashboard.html` |
| `jobflow resume-map` | Choose which résumé blocks tailoring may edit |
| `jobflow helper-install` / `helper-selftest` | Register the helper with Chrome, and check it reaches Claude |

## Development

```powershell
.venv\Scripts\python.exe -m pytest -q     # Python and extension tests (about 3-4 minutes)
npm --prefix extension run check         # TypeScript type-check
npm --prefix extension run build         # build extension\dist, then reload it in chrome://extensions
```

The extension tests build a test bundle and drive the installed Chrome through Playwright against
fixture pages modeled on real application forms. Claude is replaced by a scripted fake in the tests, so
the suite needs no login and no network.

```
extension/      Chrome extension: background (service worker), content scripts, side panel
jobflow/        Python package: CLI, tracker, dashboard
  helper/       native-messaging helper and its Claude tasks (digest, fill plan, field fix, answers, record)
  resume/       .docx block model, résumé map, tailoring and fact-check, PDF rendering, cover letters
tests/          pytest suites for the helper, résumé pipeline, CLI and extension
docs/           design spec and build plan
```

CI runs the type-check, the extension build and the full test suite on every pull request and on every
push to `main`. Pushing a `v*` tag publishes a release with the built extension as a zip.

## Status

Job Copilot is in active development. The test suite pins the behavior above against fixture pages
modeled on LinkedIn, Indeed, Greenhouse, Lever, Ashby and Workday forms; checks on the live sites are
ongoing, and site markup changes often. It runs on Windows only, because of the native-messaging
installer and Word rendering.

Job Copilot is not affiliated with LinkedIn, Indeed, Glassdoor, Workday, Greenhouse, Lever, Ashby or
Anthropic. Check each site's terms before you use automation on it.
