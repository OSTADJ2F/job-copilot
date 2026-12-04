# Model choice: Haiku or Sonnet

## Why

The user wants Job Copilot faster and lighter on their Claude usage limit, and judges Haiku good enough for its tasks.

## Measured after the design was approved

- **The task:** the digest task on a realistic posting page, four runs per setting, on 2026-12-03.
- **Sonnet at low effort:** a median of 3.0 s and about 470 output tokens, with no reasoning. Turning thinking off changed nothing (3.1 s).
- **Haiku at low effort:** a median of 8.5 s and about 1,900 output tokens. Haiku reasons on every task. Every SDK way of turning thinking off was slower (9.4–11 s):
  - thinking disabled;
  - a zero thinking budget;
  - a capped thinking budget;
  - `MAX_THINKING_TOKENS=0`.
- **The outcome:** Haiku is neither faster nor clearly lighter on usage here. The user chose Sonnet as the default and kept the choice.

## What

- One setting, **Claude model**: Sonnet or Haiku. Nothing else is offered.
- It applies to every Claude task:
  - the helper's: reading postings, fill plans and field fixes, résumé tailoring and its fact-check, cover letters;
  - the `jobflow` commands that call Claude: `helper-selftest` and `resume-map`.
- **Default: Sonnet**, listed first as "Sonnet (recommended)", the user's call after the measurements above. Haiku was the default in the first draft.
- The setting is in the side panel, below the per-site toggles, and isn't tied to any site. It's shown whenever the helper is connected.
- A change applies to the next task. A task already running finishes on the model it started with.

## Not part of it

- Per-task models.
- Opus or other models.
- Changing effort, which stays low for both.

**Anti-goal:** switching models never loosens the locked-down options: no tools, no API key, no settings, skills or MCP servers.

## Approaches

- **A, the pick: the helper keeps the setting**, next to the per-site settings, in a JSON file under `data/`.
  - A `model` message reads it (`{get: true}`) or sets it (`{model: "haiku" | "sonnet"}`).
  - The runner builds new connections with the setting and replaces its idle pre-opened connections when it changes.
  - The `jobflow` commands read the same file, so the panel and the command line always agree.
- **B: the extension keeps it in Chrome storage and sends it with each task.**
  - Rejected: the `jobflow` commands couldn't see it, and every message would have to carry it.
- **C: a model per task.**
  - Rejected: one choice for every task is all the user asked for.

## Details

- A missing or unreadable file, or an unknown value in it, means Sonnet.
- A set with any other value is refused as a bad request.
- `helper-selftest` already reports the model it reached; it now reflects the setting.

## Left to the builder

- The control's exact form: a two-option select or a toggle.
- The file's name.
- How the runner swaps its idle connections, as long as no running task is cut off.
