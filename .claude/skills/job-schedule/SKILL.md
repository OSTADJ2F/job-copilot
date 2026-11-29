---
name: job-schedule
description: Schedule the job search to run by itself every morning (or change its time, pause or stop it). Use for "run the search every day", "schedule job search", "change the search time", "stop the daily search".
---

# Daily search

`jf` below means `.venv/Scripts/python.exe -m jobflow`, run with the Bash tool from the workspace root.
This uses the Claude app's local scheduled tasks (the data lives on this computer), never cloud routines.

**Pause or stop** ("pause/stop the daily search"): call `list_scheduled_tasks`; if `job-search-daily`
exists, call `update_scheduled_task` with `enabled: false` (pause) or `delete_scheduled_task` (stop).
Reply in one line and stop.

**Schedule or change the time:**

1. Run `jf check --json`. If it returns an error, say "Finish /job-setup first." and stop.
2. Time: the one the user named, else 08:00 every day. Turn it into a 5-field cron in local time
   (08:00 daily = `0 8 * * *`; weekdays only = `0 8 * * 1-5`).
3. Run `pwd -W` with the Bash tool for the workspace path.
4. Call `list_scheduled_tasks`. If `job-search-daily` exists, call `update_scheduled_task` with the new
   `cronExpression` (and `enabled: true`). Otherwise call `create_scheduled_task` with:
   - `taskId`: `job-search-daily`, `title`: `Daily job search`
   - `description`: `Fetch, score and shortlist new job postings`
   - `cronExpression`: from step 2
   - `prompt` (put the real path from step 3 in place of `<workspace>`):
     ```
     Run the daily job search for the jobflow workspace at <workspace>.
     Work from that folder: if your working folder is different, prefix every Bash command with
     cd "<workspace>" &&.
     Use the /job-search skill and follow its steps exactly. If that skill is not available, Read
     <workspace>/.claude/skills/job-search/SKILL.md and follow it. If the job-scorer agent is not
     available, stop after the fetch step and report that scoring was skipped. This run is unattended: ask no
     questions, never open a browser, and if a step fails, note it and carry on.
     Your final reply is the skill's summary line and shortlist table, then one line:
     Dashboard: <workspace>/data/dashboard.html
     ```
5. Reply in two lines:
   - `Daily search scheduled: <time, days>. It runs while the Claude app is open; a run missed while it was closed happens at the next launch.`
   - `Before relying on it: click "Run now" on "Daily job search" under Scheduled in the sidebar, approve any tool it asks for, and check it ends with the shortlist table.`
