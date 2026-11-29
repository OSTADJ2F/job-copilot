---
name: job-status
description: Show the job search funnel and follow-ups due, and record application outcomes or notes. Use for "job status", "what's due", "I got an interview at X", "X rejected me", "add a note".
---

# Status, outcomes, notes

`jf` below means `.venv/Scripts/python.exe -m jobflow`, run with the Bash tool from the workspace root.

**If the user reported an outcome or a note** ("Acme rejected me", "interview at Beta on Tuesday"):

1. Run `jf list --company "<company>" --json`. If several rows match, ask which one (show id,
   title, status) and stop until they answer.
2. Outcome: run `jf set-status <id> <interview|rejected|offer|ghosted> --json`.
   Any detail (dates, names, next steps): run `jf note <id> "<detail>" --json`.
3. Reply with one line per change: `#<id> <company>: <new status>` / `note added`.

**Otherwise (status report):**

1. Run `jf stats --json` and `jf due --json`.
2. Reply with:
   - one line: `<total> tracked · <applied> applied · response rate <rate or n/a>` and the
     `by_status` counts in one line
   - if anything is due, a table `id | company | title | applied | follow up since`
3. If follow-ups are due, offer in one line to draft short follow-up emails. Draft only; never
   send anything.
