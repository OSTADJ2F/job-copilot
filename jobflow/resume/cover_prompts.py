"""Prompts and the reply schema for cover letters: the writing call and the rewrite that removes flagged claims.
The letter is fact-checked with tailoring's FACTCHECK prompt (tailor_prompts), as one edit of the block "cover"."""
import json

from jobflow.helper.claude import data_block

COVER_SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"],
                "additionalProperties": False}

RULES = """\
Rules:
- Under 250 words in all. Plain paragraphs separated by blank lines: no address block, no date, no \
subject line, no signature or name at the end, no bullet points, no markdown. A template adds the \
header. Start with a short greeting line ("Dear Hiring Team," unless the posting names a person).
- Be specific to this company and this role. Build the letter on concrete overlaps between what the \
posting asks for and what the user really did, as the résumé and the profile show: name the actual \
projects, tools and results.
- No clichés and no filler. Never write "I am writing to express my interest", "passionate", \
"team player", "hard worker", "fast learner", "I believe I would be a great fit", "excited to apply" \
or anything like them. Say what the user did and why it matters for this job.
- State no fact about the user that the résumé and the profile do not support: no skill, tool, \
technology, employer, title, date, number, metric, scope, seniority or result beyond them. When the \
posting asks for something the sources don't show, say nothing about it. Terms from the posting may \
appear only as what the employer needs, never as something the user has.
- Do not mention salary, pay expectations, age, address, phone number, visa or any other personal \
detail.
- Write in the first person, in plain, direct sentences, the way the résumé reads."""

WRITE = """\
Write a cover letter for the user's application to the job in the posting.

The data blocks hold:
- posting: the company, the title and the job posting.
- digest: a summary of the posting (JSON).
- resume: the user's résumé (the version tailored to this job), as plain text.
- profile: facts from the user's profile, one value per line.

""" + RULES + """

Reply with text: the whole letter."""

REWRITE = """\
A fact-check found claims in this cover letter that the user's résumé and profile do not support. Rewrite \
the letter without them.

The data blocks hold:
- letter: the cover letter.
- unsupported: the flagged claims, one JSON object per line.
- posting: the company, the title and the job posting.
- resume: the user's original résumé, as plain text.
- profile: facts from the user's profile, one value per line.

Remove every flagged claim, or restate it only as far as the résumé and the profile support it. Keep \
what is supported; add no new claim to make up for a removed one.

""" + RULES + """

Reply with text: the whole rewritten letter."""

TOO_LONG = """\

Your previous draft ran to {n} words. The limit is 249 words, so aim for 200 to 230. Write the whole \
letter again, shorter."""


def write_prompt(posting: str, digest: str, resume: str, profile_facts: str) -> str:
    return "\n\n".join([WRITE, data_block("posting", posting), data_block("digest", digest),
                        data_block("resume", resume), data_block("profile", profile_facts)])


def too_long(prompt: str, n: int) -> str:
    """`prompt` again, with a reminder that the last draft had `n` words."""
    return prompt + TOO_LONG.format(n=n)


def rewrite_prompt(letter: str, flagged: list[str], posting: str, resume: str, profile_facts: str) -> str:
    claims = "\n".join(json.dumps({"claim": c}, ensure_ascii=False) for c in flagged)
    return "\n\n".join([REWRITE, data_block("letter", letter), data_block("unsupported", claims),
                        data_block("posting", posting), data_block("resume", resume),
                        data_block("profile", profile_facts)])
