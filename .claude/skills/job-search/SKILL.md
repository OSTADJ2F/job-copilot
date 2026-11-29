---
name: job-search
description: Fetch new job postings from every source, score them, and show the shortlist. Use for "find jobs", "run the search", "search for jobs", or the daily scheduled run.
---

# Job search

`jf` below means `.venv/Scripts/python.exe -m jobflow`, run with the Bash tool from the workspace root.
Do not open postings in a browser. Do not ask questions; if a step fails, report it in the final
reply and carry on.

1. Run `jf fetch --json`. Keep `new`, `filtered` and `errors` for the final reply.
   If it returns `{"error"}` because the profile or preferences are incomplete, tell the user to run
   /job-setup and stop.
2. If the OpenJobs `search_jobs` tool is available in this session: call it once per entry in
   `titles_include` from `data/preferences.yaml` (at most 5 calls), with `keyword` set to the
   title and `posted_within_days: 3`. Collect every result. With the Write tool, write them to
   `data/scoring/openjobs.json` as a JSON list, mapping each result to
   `{"url", "title", "company", "location", "remote": <remote_option>, "salary_min", "salary_max", "posted_at": <posted_on>, "source": "openjobs"}`.
   Then run `jf fetch --import data/scoring/openjobs.json --json` and add its `new` to the count.
   If the tool is not available, skip this step without comment.
3. Run `jf batch --json`. If `jobs` is 0, go to step 5.
4. Dispatch one `job-scorer` agent per path in `batches`, all in the same message (they run in
   parallel). Prompt for each: `Score the batch file <path>.` Wait for all of them.
5. Run `jf shortlist --json`, then `jf list --status shortlisted --json`.
6. Reply with:
   - one line: `<new> new · <filtered> filtered out · <n> on the shortlist`, plus
     `· failed: <source names>` if `errors` was not empty
   - a table `# | company | title | location | score | why`, best score first
   - one closing line: `Reply e.g. "apply 3 7, skip 4 too junior", or /job-review.`
