---
name: job-add
description: Add one job posting to the tracker from a URL the user found themselves (any site, including LinkedIn or Indeed). Use for "add this job", "track this posting", or a pasted job URL.
---

# Add a job by URL

`jf` below means `.venv/Scripts/python.exe -m jobflow`, run with the Bash tool from the workspace root.

1. Run `jf add "<url>" --json`. If it returns `{"id", "new"}`, go to step 4.
2. It returned an error asking for `--title`. Get the posting text:
   - LinkedIn or Indeed URL: do not fetch it. Ask the user to paste the posting text and stop
     until they do.
   - Any other URL: fetch that one page and take its text.
3. From the text, take the exact job title, company, and location. Save the text to
   `applications/_incoming.md`, then run
   `jf add "<url>" --title "<title>" --company "<company>" --location "<location>" --jd-file applications/_incoming.md --json`
   and delete `applications/_incoming.md`.
4. Reply with one line: `Added #<id>: <title> at <company> (<status>)`, or
   `Already tracked as #<id> (<status>)` when `new` is false.
