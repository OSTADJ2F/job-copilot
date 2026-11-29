---
name: job-status
description: Show the job search funnel and follow-ups due, and record application outcomes or notes. Use for "job status", "what's due", "I got an interview at X", "X rejected me", "I applied to X", "add a note".
---

# Status, outcomes, notes

`jf` below means `.venv/Scripts/python.exe -m jobflow`, run with the Bash tool from the workspace root.
Put user text in single quotes; write a `'` inside it as `'\''`.

**If the user reported an application, an outcome, or a note** ("I applied to Acme", "Acme
rejected me", "second interview at Beta on Tuesday"):

1. Run `jf list --company '<company>' --json`.
   - No rows: say so in one line and offer to add it with /job-add. Stop.
   - Several rows: show `id | title | status` and ask which one. Stop until they answer.
2. Bring the job to the reported state:
   - "I applied": if its status is before `applied`, run `jf set-status <id> applied --json`.
   - An outcome (`interview`, `rejected`, `offer`, `ghosted`):
     - status is before `applied`: first run `jf set-status <id> applied --json` and tell the user
       the applied date was recorded as today; then run the outcome below.
     - status already equals the outcome (e.g. another interview round): skip to the note.
     - otherwise: run `jf set-status <id> <outcome> --json`.
   - If a command returns an error, show it in one line and stop.
3. Any detail (dates, names, round, next steps): run `jf note <id> '<detail>' --json`.
4. Reply with one line per change: `#<id> <company>: <new status>` / `note added`.

**Otherwise (status report):**

1. Run `jf stats --json`, `jf due --json` and `jf dashboard --json`.
2. Reply with:
   - one line: `<total> tracked · <applied> applied · response rate <rate or n/a>`, then the
     `by_status` counts in one line
   - if anything is due, a table `id | company | title | applied | follow up since`
   - if `by_verdict` has 5 or more `decided` in total, one line:
     `Scorer: you approved <apply.approval_rate> of "apply" picks, <maybe.approval_rate> of "maybe"`
     (as percentages; `n/a` for null), then `· top skip reasons: <reason (count)>, …` from `skip_reasons`
   - if `apply.decided` is 10 or more and `apply.approval_rate` is below 0.5, or a skip reason has a
     count of 3 or more: offer in one line to add the top reasons to `dealbreakers` or
     `titles_exclude` in `data/preferences.yaml`, so the filter and scorer stop showing such jobs.
     Edit it only after they agree.
   - one line: `Dashboard: <path from jf dashboard --json>` (a local page; open it in a browser)
3. If follow-ups are due, offer in one line to draft short follow-up emails. Draft only; never
   send anything.
