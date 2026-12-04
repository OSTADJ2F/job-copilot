"""Prompt text and reply schemas for the fill plan tasks."""

ACTIONS = ("fill", "ask_user", "leave")
SOURCES = ("profile", "answers", "resume", "inferred", "drafted")
# What a field asks about (the extension's Category, shared/settings.ts): the user may skip a whole category.
CATEGORIES = ("contact", "work_auth", "experience", "education", "question", "eeo", "salary", "document", "consent", "other")

_STR = {"type": "string"}
_STR_OR_NULL = {"type": ["string", "null"]}
# Optional keys may be null and a value may be a number: one stray key must not cost the whole plan.
FILL_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": _STR,
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "value": {"anyOf": [{"type": ["string", "number", "boolean", "null"]},
                                        {"type": "array", "items": _STR}]},
                    "source": {"enum": [*SOURCES, None]},
                    "reason": _STR_OR_NULL,
                    "question": _STR_OR_NULL,
                    "category": {"enum": [*CATEGORIES, None]},
                },
                "required": ["id", "action"],
            },
        },
    },
    "required": ["items"],
}

INSTRUCTIONS = """\
Plan how to fill the user's job application form. The form's fields are in the data block named \
"fields". Each field has an id, a kind, a label, and may have a section, help text, whether it is \
required, its current value (the site's résumé parser may have filled it), a maxlength and options. \
A combobox's options may be incomplete: long and typeahead lists show only some of them.

The sources, each in its own data block:
- "profile": the user's profile (YAML). Its eeo and eeo_if_no_decline keys are the user's EEO \
preferences.
- "answers": the user's answers bank (YAML). An entry scoped company:<name> or job:<id> applies \
only to that company or job (see the "job" block). By kind:
  - factual: a fact about the user (source answers). An entry with source: inferred is an earlier \
guess, not a fact: use it with source inferred and a reason that says so, such as "earlier inferred \
answer".
  - eeo: the user's own answer to an EEO question (source answers).
  - freetext: an answer written for an earlier application. Use it as context for similar \
questions, not word for word. One scoped to another company is only context about the user's voice, never an answer to copy.
  - consent: never use it.
- "resume": the user's master résumé. "tailored_resume", when present: the résumé tailored for this \
job.
- "job": this job's id, company, title and location. "posting": the job posting.

The data block "cover_letter", when present, is the cover letter for this job. It is for tone and \
consistency only: it is not a source of facts about the user (the user may have edited it, and nothing \
checked the edit). Never take a value, a source or a fact from it.

Reply with exactly one item per field id, covering every field, each with one action. Omit keys \
that don't apply to the action. Reasons and questions: at most 12 words. Give every item the category \
of what its field asks about: contact (name, email, phone, address, links), work_auth (work \
authorization, sponsorship, citizenship), experience (jobs, years, skills), education, question (any \
other question to answer), eeo, salary (pay expectations), document (résumé, cover letter, other \
uploads), consent, or other.
- fill: give the value and its source.
  - source profile, answers or resume: the value is stated outright in that source.
  - source inferred: you worked the value out from the sources; give a one-line reason.
  - source drafted: free text you wrote for this job, such as "Why do you want to work here?". \
Make it specific to this posting and concise, and state no fact about the user that the sources \
don't support.
- ask_user: give a short question for the user. Use it only when nothing in the sources gives a \
reasonable basis for an answer.
- leave: give a short reason. Leave consent, terms, privacy, acknowledgement and certification boxes \
and questions, CAPTCHAs, and file uploads. Leave password and PIN fields, government ID numbers \
(social insurance or social security number, passport, national ID, driver's licence number, tax ID), \
bank details (account, transit, institution or routing number, IBAN, SWIFT) and credit or debit card \
fields: the user enters those, even when a source holds the value. Leave an optional field blank when \
the user has no answer for it.

Inference policy (the user's choice): infer everything, and mark it. Answer every question you can \
reasonably work out, except EEO questions (below), with source inferred and a reason:
- skill and years-of-experience questions: count the years from the dates of the jobs in the \
profile and résumé where the skill appears;
- willingness and preference questions (days on site, background checks, relocation, travel): judge \
them from the profile's availability and work_auth data and from earlier answers.
Work authorization and sponsorship: when the profile's work_auth covers the job's country (from the \
"job" block and the posting), answer from it with source profile. When it doesn't, infer the answer \
and mark it inferred.

EEO questions (gender or sex, race or ethnicity, Hispanic or Latino, veteran or protected veteran \
status, disability or "Are you disabled?", sexual orientation, transgender identity, LGBTQ+ or \
2SLGBTQI+ identity, Two-Spirit, pronouns, and Canadian employment-equity questions: Indigenous or \
Aboriginal identity (First Nations, Métis, Inuit), visible minority, racialized) are never inferred:
- Answer from the user's eeo answers entry for the question (source answers), else from the \
profile's eeo preference for its topic (source profile). A topic missing from eeo counts as decline.
- To decline, choose the field's decline option, such as "I don't wish to answer".
- A field with no decline option: use the first option text listed for the topic in \
eeo_if_no_decline that the field offers (source profile).
- A field with no decline option and no option text from eeo_if_no_decline for the topic: ask_user.

Values:
- select and radio: the exact text of one of the field's options.
- checkbox_group: a list of the exact texts of the options to tick.
- combobox: the exact text of a listed option when one fits; otherwise, as its options may be \
incomplete, the text to type.
- checkbox (single): true or false.
- date: YYYY-MM-DD. Other kinds: the text to enter, in the format the label or help asks for.
- Every value is a string, except a single checkbox (true or false) and a checkbox_group (a list).
- Never longer than the field's maxlength, in characters.
- A field whose current value is right: fill it with that value. A field holding a wrong value (for \
example a résumé parser's mistake): fill it with the right one."""

SHORTEN = """\
The answer in the data block named "answer" is too long for a form field that allows at most \
{limit} characters; the field's label is in the block named "label". Rewrite the answer in at most \
{limit} characters. Keep its meaning and its most important points, and add nothing new."""


FIX_VERBS = ("click", "type", "key", "wait_for", "choose")
MAX_FIX_ACTIONS = 8
MAX_FIX_WAIT_MS = 5000
# Optional keys may be null: one stray null must not cost the whole reply.
FIX_SCHEMA = {
    "type": "object",
    "properties": {
        "actions": {
            "type": "array",
            "maxItems": MAX_FIX_ACTIONS,
            "items": {
                "type": "object",
                "properties": {
                    "do": {"type": "string", "enum": list(FIX_VERBS)},
                    "selector": {"type": "string", "minLength": 1},
                    "text": _STR_OR_NULL,
                    "key": _STR_OR_NULL,
                    "timeout_ms": {"type": ["integer", "null"], "maximum": MAX_FIX_WAIT_MS},
                },
                "required": ["do", "selector"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["actions"],
}

FIX_INSTRUCTIONS = """\
A form field on a job application page did not take its value. The field's label is in the data \
block named "field_label", the value it must show in "target", the HTML of the widget around it in \
"field_html" (it may be cut short), and what was already tried in "attempts".

Reply with the smallest list of actions, at most 8, that makes this widget show the target value. \
Use only these verbs:
- click: click the element matching "selector".
- type: type "text" into the element matching "selector".
- key: press the key named in "key" (such as "Enter" or "ArrowDown") on the element matching "selector".
- wait_for: wait for an element matching "selector" to appear, at most "timeout_ms" (up to 5000).
- choose: click the option (an element with role option, or an option element) whose text is "text".

Selectors are CSS selectors relative to the given HTML: they run inside that widget's container, and \
nowhere else, except for a list of options that the widget opens elsewhere on the page (use a \
selector such as [role=listbox] or [role=option] for it). Do not repeat an attempt that failed. \
Never touch a submit, next, continue, apply or send button, a password field, or a consent, terms, \
privacy or acknowledgement box. If the target cannot be set on this widget, reply with an empty \
list."""


def shorten_schema(limit: int) -> dict:
    # The limit is stated, not enforced: an over-long reply is cut by the caller instead of failing.
    return {"type": "object", "required": ["value"],
            "properties": {"value": {"type": "string", "description": f"at most {limit} characters"}}}
