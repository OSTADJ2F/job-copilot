"""The user's answers to questions the fill plan could not answer, saved to the answers bank."""
from pathlib import Path

from jobflow import config, db, pipeline
from jobflow.helper.app import Ctx, HelperError, handler


FREE_TEXT = {"textarea", "contenteditable"}


def _blank(answer) -> bool:
    if isinstance(answer, str):
        return not answer.strip()
    if isinstance(answer, list):
        return not any(isinstance(a, str) and a.strip() for a in answer)
    return answer is None


def put_answer(rows: list[config.Answer], q: str, answer, kind: str, source: str, options: list[str] | None,
               scope: str = "global") -> None:
    """Puts one answer into the loaded bank `rows`: replaces the entry with the same normalized question and scope
    (merging the options seen), else appends one. Entries of other scopes are left alone. A secret (config.SECRET:
    a password, a government ID number, bank or card details) is refused."""
    if config.SECRET.search(q):
        raise HelperError("this question asks for a password, a government ID number, or bank or card details; "
                          "those are never saved", "bad_request")
    if _blank(answer):
        raise HelperError("answer is empty", "bad_request")
    if kind not in config.ANSWER_KINDS:
        raise HelperError(f"bad kind '{kind}'", "bad_request")
    if source not in config.ANSWER_SOURCES:
        raise HelperError(f"bad source '{source}'", "bad_request")
    key = config.normalize_question(q)
    if not key:
        raise HelperError("question is empty", "bad_request")
    seen = list(options or [])
    for row in rows:
        if row.scope == scope and row.q == key:
            row.answer, row.source = answer, source
            row.options_seen = list(row.options_seen) + [o for o in seen if o not in row.options_seen]
            break
    else:
        rows.append(config.Answer(q=key, answer=answer, kind=kind, options_seen=seen, scope=scope, source=source))


def save_answer(home: Path, q: str, answer, kind: str, source: str, options: list[str] | None,
                scope: str = "global") -> None:
    """Saves one answer to data/answers.yaml (see put_answer).

    Atomic with respect to other requests: the helper handles them on one event loop thread, and this is
    synchronous (no `await` between load and save), so no other handler can run in between. Keep it that way."""
    path = Path(home) / "data" / "answers.yaml"
    rows = config.load_answers(path)
    put_answer(rows, q, answer, kind, source, options, scope)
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
    kind, scope = "factual", "global"
    if msg.get("field_kind") in FREE_TEXT:
        # Written for this job's company: another company's "Why us?" must never be filled from it.
        job_id = msg.get("job_id")
        if not isinstance(job_id, int) or isinstance(job_id, bool):
            raise HelperError("a free-text answer needs job_id", "bad_request")
        try:
            company = db.get_job(ctx.conn, job_id)["company"]
        except db.NotFound as e:
            raise HelperError(str(e), "bad_request")
        kind, scope = "freetext", f"company:{pipeline.norm_company(company or '')}"
    save_answer(ctx.home, q, a, kind, "user", options, scope)
    return {"ok": True}


# ---- the panel's Answers view. Each write is a synchronous load-modify-save, like save_answer: keep it that way.

def _row(a: config.Answer) -> dict:
    return {"q": a.q, "answer": a.answer, "kind": a.kind, "scope": a.scope, "source": a.source,
            "options_seen": list(a.options_seen)}


def _key(msg: dict) -> tuple[str, str]:
    q, scope = msg.get("q"), msg.get("scope")
    if not isinstance(q, str) or not isinstance(scope, str):
        raise HelperError("needs the answer's q and scope", "bad_request")
    return q, scope


def _path(ctx: Ctx) -> Path:
    return Path(ctx.home) / "data" / "answers.yaml"


@handler("answers_list")
async def answers_list(ctx: Ctx, msg: dict) -> dict:
    # a secret never reaches the panel, even one written into the file by hand
    return {"answers": [_row(a) for a in config.load_answers(_path(ctx)) if not config.SECRET.search(a.q)]}


@handler("answer_update")
async def answer_update(ctx: Ctx, msg: dict) -> dict:
    q, scope = _key(msg)
    a = msg.get("answer")
    if not (isinstance(a, (str, bool)) or (isinstance(a, list) and all(isinstance(x, str) for x in a))):
        raise HelperError("answer must be text, a list of texts, or yes/no", "bad_request")
    if _blank(a):
        raise HelperError("answer is empty", "bad_request")
    path = _path(ctx)
    rows = config.load_answers(path)
    row = next((r for r in rows if r.q == q and r.scope == scope and not config.SECRET.search(r.q)), None)
    if row is None:
        raise HelperError("no saved answer for that question", "bad_request")
    row.answer, row.source = a, "user"
    config.save_answers(path, rows)
    return _row(row)


@handler("answer_delete")
async def answer_delete(ctx: Ctx, msg: dict) -> dict:
    q, scope = _key(msg)
    path = _path(ctx)
    rows = config.load_answers(path)
    keep = [r for r in rows if not (r.q == q and r.scope == scope)]
    if len(keep) == len(rows):
        raise HelperError("no saved answer for that question", "bad_request")
    config.save_answers(path, keep)
    return {"deleted": True}
