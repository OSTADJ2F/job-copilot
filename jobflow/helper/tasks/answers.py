"""The user's answers to questions the fill plan could not answer, saved to the answers bank."""
from pathlib import Path

from jobflow import config
from jobflow.helper.app import Ctx, HelperError, handler


def _blank(answer) -> bool:
    if isinstance(answer, str):
        return not answer.strip()
    if isinstance(answer, list):
        return not any(isinstance(a, str) and a.strip() for a in answer)
    return answer is None


def save_answer(home: Path, q: str, answer, kind: str, source: str, options: list[str] | None) -> None:
    """Saves one answer to the global scope of data/answers.yaml: replaces the entry with the same normalized
    question (merging the options seen), else appends one. Entries of other scopes are left alone.

    Atomic with respect to other requests: the helper handles them on one event loop thread, and this is
    synchronous (no `await` between load and save), so no other handler can run in between. Keep it that way."""
    if _blank(answer):
        raise HelperError("answer is empty", "bad_request")
    if kind not in config.ANSWER_KINDS:
        raise HelperError(f"bad kind '{kind}'", "bad_request")
    if source not in config.ANSWER_SOURCES:
        raise HelperError(f"bad source '{source}'", "bad_request")
    key = config.normalize_question(q)
    if not key:
        raise HelperError("question is empty", "bad_request")
    path = Path(home) / "data" / "answers.yaml"
    rows = config.load_answers(path)
    seen = list(options or [])
    for row in rows:
        if row.scope == "global" and row.q == key:
            row.answer, row.source = answer, source
            row.options_seen = list(row.options_seen) + [o for o in seen if o not in row.options_seen]
            break
    else:
        rows.append(config.Answer(q=key, answer=answer, kind=kind, options_seen=seen, scope="global", source=source))
    config.save_answers(path, rows)


@handler("answer")
async def answer(ctx: Ctx, msg: dict) -> dict:
    q, a, options = msg.get("question"), msg.get("answer"), msg.get("options")
    if not isinstance(q, str) or not q.strip():
        raise HelperError("answer needs a question", "bad_request")
    if not (isinstance(a, str) or (isinstance(a, list) and all(isinstance(x, str) for x in a))):
        raise HelperError("answer must be text or a list of texts", "bad_request")
    if options is not None and not (isinstance(options, list) and all(isinstance(o, str) for o in options)):
        raise HelperError("options must be a list of texts", "bad_request")
    save_answer(ctx.home, q, a, "factual", "user", options)
    return {"ok": True}
