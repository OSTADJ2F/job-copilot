---
name: job-setup
description: One-time setup of the job copilot - installs the helper, builds the user's profile and answers bank from their résumé, and confirms which résumé blocks tailoring may edit. Use for "set me up", "job setup", "here is my resume", or when a jobflow command reports the profile is incomplete.
---

# Job setup

`jf` below means `.venv/Scripts/python.exe -m jobflow`, run with the Bash tool from the workspace root.

1. Run `jf init --json`.
2. Get the résumé. If the user gave no path, ask for it (DOCX; tailoring edits a Word file, so a PDF
   alone is not enough) and stop until they answer. Copy it to `data/resumes/resume.docx` with `cp`.
   This is the master résumé: never modify it. Read it.
3. Edit `data/profile.yaml`: fill `identity`, `links`, `experience`, `education`, `skills` with
   what the résumé states, nothing more. Set `resumes.default` to `resumes/resume.docx`.
4. Send ONE message asking only what the résumé does not say. Always ask:
   - countries they may work in, and whether they need visa sponsorship now or in future
   - salary minimum and target, with currency
   - notice period or earliest start date; willing to relocate?
   - EEO questions: answer, or "decline to answer" (the default)
   Stop until they answer.
5. Fill the rest of `data/profile.yaml` (`work_auth`, `compensation`, `availability`, `eeo`).
6. Write `data/answers.yaml` entries (kind `factual`, source `user`) from their answers for:
   authorized to work in <each country>; require sponsorship now; require sponsorship in future;
   willing to relocate; earliest start date; salary expectations; how did you hear about us
   ("Company careers page").
7. Run `jf check --json`. If it returns an error, fix the named key and run it again.
8. Install the helper if it is not installed yet. From the workspace root: `npm --prefix extension install`,
   `npm --prefix extension run build`, then `jf helper-install --json`. Tell the user to open
   `chrome://extensions`, turn on Developer mode, choose Load unpacked and pick `extension/dist`
   (skip this if the extension is already loaded). Then run `jf helper-selftest --json`; if it
   reports `"ok": false` or an error, show it to the user and stop.
9. Classify the résumé: run `jf resume-map --json` (a live Claude call). It returns the blocks
   tailoring may edit (`editable`) and how many are locked. Show the user the editable blocks
   (id, role, first words) and ask them to confirm. To change one, run
   `jf resume-map --set <id>=editable --json` or `<id>=locked`; show the list again after any change.
   Tailoring never edits a locked block. Stop until they confirm.
10. Reply with one line: "Setup done: <name>, <N> saved answers, <N> editable résumé blocks, helper installed: yes/no. Open a job posting in Chrome and use the side panel."

Never write passwords, government ID numbers, or bank details into any file.
