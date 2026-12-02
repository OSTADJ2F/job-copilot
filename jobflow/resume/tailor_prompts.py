"""Prompts and reply schemas for résumé tailoring: the tailor call, the fact-check, and the shorten call."""
import json

from jobflow.helper.claude import data_block

_STR = {"type": "string"}
_EDIT = {"type": "object", "properties": {"block_id": _STR, "new_text": _STR, "reason": _STR},
         "required": ["block_id", "new_text", "reason"], "additionalProperties": False}

TAILOR_SCHEMA = {
    "type": "object",
    "properties": {"edits": {"type": "array", "items": _EDIT},
                   "reorders": {"type": "array", "items": {"type": "array", "items": _STR}}},
    "required": ["edits", "reorders"], "additionalProperties": False}

FACTCHECK_SCHEMA = {
    "type": "object",
    "properties": {"unsupported": {"type": "array", "items": {
        "type": "object", "properties": {"block_id": _STR, "claim": _STR},
        "required": ["block_id", "claim"], "additionalProperties": False}}},
    "required": ["unsupported"], "additionalProperties": False}

TAILOR = """\
Tailor the user's résumé to the job posting by rewording some of its editable blocks.

The data blocks hold:
- posting: the job posting.
- digest: a summary of the posting (JSON).
- resume: the whole original résumé, as plain text.
- blocks: the blocks you may edit, one JSON object per line: id, role (summary, bullet, skills_value, \
or manual: a block the user unlocked by hand), text, and list (the bullet list the block belongs to, \
or null).
- profile: the fact sections of the user's profile (YAML): experience, projects, education, skills, \
languages, work authorization and availability.

Rules:
- Use the posting's terms only where they describe something the user really did or knows, as the \
profile or the original résumé shows. Rewording a true statement in the posting's language is the goal.
- Never add a skill, tool, technology, employer, title, date, metric, number or claim that is not in \
the profile or the original résumé. Never make scope, seniority or results bigger than the sources say.
- Keep each block's new text within 15% of its original length, longer or shorter. Together, the edits \
may change the length of the whole résumé by 10% at most.
- Keep each block's tab and line-break structure exactly: the same tab and newline characters, in the \
same order.
- Edit only the blocks listed, at most once each. Leave a block alone when it already fits or no true \
change would help; a few good edits beat many small ones.
- Keep the user's voice, tense and punctuation. A bullet stays one sentence or fragment, like the original.
- A skills_value block is a list: you may put the posting's matches first, or use the posting's name \
for the same thing, but never add a value the sources don't support.
- reorders (optional): put the most relevant bullets first. Each reorder lists the ids of bullets from \
one list (the same "list" value) in their new order. Reorder bullets only within the same list.
- reason: one short sentence naming the posting requirement the edit serves.

Reply with edits ({block_id, new_text, reason}) and reorders (lists of block ids); either may be empty."""

FACTCHECK = """\
Fact-check the edits made to the user's résumé.

The data blocks hold:
- edits: one JSON object per line: block_id, original (the block's text in the original résumé), \
edited (its new text) and new_terms (a hint: words and acronyms of the edited text that appear \
nowhere in the sources).
- resume: the whole original résumé, as plain text.
- profile: the fact sections of the user's profile (YAML): experience, projects, education, skills, \
languages, work authorization and availability.

For each edit, compare the edited text with the original block, the rest of the original résumé and \
the profile. Flag every claim in the edited text that these sources do not support: a skill, tool, \
technology, employer, title, date, number, metric, scope, seniority or result that is new, or stronger \
than the sources state. Rewording with the same meaning is supported; another name for something the \
sources show is supported.
new_terms are words and acronyms that appear nowhere in the sources: flag each one the sources do not \
support, but check every claim in the edit, not only these. An ordinary word that states no fact about \
the user needs no support.
Use only the block_id values listed in the edits block.

Reply with unsupported: one entry per flagged claim, with its block_id and the claim (quote the words \
from the edited text). Reply with an empty list when every edit is supported."""

SHORTEN = """\
The tailored résumé now runs to more pages than the original. Shorten these edits so it fits again.

The data block "edits" holds one JSON object per line: block_id, original (the block's original text), \
edited (its current new text) and reason.

Rules:
- Give a shorter new_text for as many edits as you can: each must be shorter than its current edited \
text, ideally no longer than the original. Giving back the original text undoes that edit.
- Add nothing: no skill, tool, employer, metric, number or claim that the edited or original text \
doesn't already state.
- Keep each block's tab and line-break structure exactly: the same tab and newline characters, in the \
same order.
- Use only the block ids listed; keep each reason or update it.

Reply with edits ({block_id, new_text, reason}) and an empty reorders list."""


def _lines(items: list[dict]) -> str:
    return "\n".join(json.dumps(i, ensure_ascii=False) for i in items)


def tailor_prompt(posting: str, digest: str, resume: str, blocks: list[dict], profile: str) -> str:
    """`blocks`: {id, role, text, list} for each editable block."""
    return "\n\n".join([TAILOR, data_block("posting", posting), data_block("digest", digest),
                        data_block("resume", resume), data_block("blocks", _lines(blocks)),
                        data_block("profile", profile)])


JOB_NOTE = """\
A data block "job" also names the job the user applies for. It is context about the employer and the role \
only: the edited text may name them, but a skill, tool, technology or duty that only the job block mentions \
is not supported as something the user has or did."""


def factcheck_prompt(edits: list[dict], resume: str, profile: str, context: str = "") -> str:
    """`edits`: {block_id, original, edited, new_terms} for each edit to check. `context`: the job, in its own block."""
    parts = [FACTCHECK + ("\n\n" + JOB_NOTE if context else ""), data_block("edits", _lines(edits)),
             data_block("resume", resume), data_block("profile", profile)]
    if context:
        parts.append(data_block("job", context))
    return "\n\n".join(parts)


def shorten_prompt(edits: list[dict]) -> str:
    """`edits`: {block_id, original, edited, reason} for each kept edit."""
    return "\n\n".join([SHORTEN, data_block("edits", _lines(edits))])
