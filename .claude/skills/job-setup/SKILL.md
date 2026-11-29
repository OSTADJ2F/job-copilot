---
name: job-setup
description: One-time setup of the job search tool - builds the user's profile, preferences and answers bank from their résumé. Use for "set me up", "job setup", "here is my resume", or when a jobflow command reports the profile is incomplete.
---

# Job setup

`jf` below means `.venv/Scripts/python.exe -m jobflow`, run with the Bash tool from the workspace root.

1. Run `jf init --json`.
2. Get the résumé. If the user gave no path, ask for it (PDF or DOCX) and stop until they answer.
   Copy it to `data/resumes/resume.<ext>` with `cp`. Read it.
3. Edit `data/profile.yaml`: fill `identity`, `links`, `experience`, `education`, `skills` with
   what the résumé states, nothing more. Set `resumes.default` to the copied file's path relative
   to `data/`.
4. Send ONE message asking only what the résumé does not say. Always ask:
   - target job titles, and levels to avoid
   - locations, and remote / hybrid / on-site
   - countries they may work in, and whether they need visa sponsorship now or in future
   - salary minimum and target, with currency
   - notice period or earliest start date; willing to relocate?
   - dealbreakers (industries, company size, travel), and must-haves
   - EEO questions: answer, or "decline to answer" (the default)
   Stop until they answer.
5. Fill the rest of `data/profile.yaml` (`work_auth`, `compensation`, `availability`, `eeo`).
6. Edit `data/preferences.yaml`: `titles_include` (one lowercase regex per target title, e.g.
   `"software engineer"`, `"backend (engineer|developer)"`), `titles_exclude`, `locations`,
   `remote`, `min_salary`, `must_have`, `nice_to_have`, `dealbreakers`, and `keywords`: 3 to 8
   single words or short terms from their core skills (e.g. `python`, `postgres`, `aws`). Jobs
   whose posting mentions none of them do not reach scoring.
7. Write `data/answers.yaml` entries (kind `factual`, source `user`) from their answers for:
   authorized to work in <each country>; require sponsorship now; require sponsorship in future;
   willing to relocate; earliest start date; salary expectations; how did you hear about us
   ("Company careers page").
8. Seed the watchlist: pick 10 to 20 companies that hire for their target titles in their
   locations (ask them to name any they want included). For each, run
   `jf companies add '<company name>' --json` (write a `'` in a name as `'\''`, e.g.
   `'Moody'\''s'`); if it errors, skip that company. Report how many
   were added.
9. Run `jf check --json`. If it returns an error, fix the named key and run it again.
10. Reply with one line: "Setup done: <name>, <N> target titles, <N> saved answers, <N> companies, résumé found: yes/no. Run /job-search next, or /job-schedule to run it every morning."

If the user has more than one résumé (e.g. one for data roles, one for backend roles), copy each to
`data/resumes/` and add it under `resumes.variants` in `data/profile.yaml`: a lowercase title pattern
(like `titles_include`) mapped to the file path relative to `data/`. The first matching pattern wins;
other jobs use `default`. `jf check` lists variant files it cannot find in `variants_missing`.

Never write passwords, government ID numbers, or bank details into any file.
