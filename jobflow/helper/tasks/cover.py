"""The cover_letter handler (spec §6.5): the job's cover letter as text for a textarea, or as a PDF for a file field.
{job_id, mode: "text"|"file", regenerate?, text?}: `text` is the user's own edit, saved as it is (no Claude, no
fact-check: they wrote it); else the saved letter is reused unless `regenerate`, and a missing one is written. Text
mode replies {text, words}; file mode builds cover-letter.pdf (when it is missing or not made from the saved letter) and
replies {ready: true, text, words}, the PDF then fetched with the `file` handler (which: "cover")."""
import asyncio
import logging

from jobflow.helper import store
from jobflow.helper.app import Ctx, HelperError, handler
from jobflow.helper.tasks.documents import _job_id
from jobflow.resume import cover, render

log = logging.getLogger("jobflow.helper")

MAX_EDIT_CHARS = 20_000

# The letter being written per (home, job id): requests meanwhile wait for it and share its outcome. A failed run
# is gone from here once it ends, so asking again starts a new one.
_WRITING: dict[tuple[str, int], asyncio.Task] = {}
_RENDERING: dict[tuple[str, int], asyncio.Lock] = {}   # one PDF build per job at a time


def _live(key: tuple[str, int]) -> asyncio.Task | None:
    task = _WRITING.get(key)
    return task if task is not None and not task.done() else None


async def _generate(ctx: Ctx, key: tuple[str, int], job_id: int, regenerate: bool) -> str:
    """The letter: one being written now (waited for), else the saved one unless `regenerate`, else a new one."""
    task = _live(key)
    if task is None:
        saved = cover.read_letter(store.job_folder(ctx.conn, job_id))
        if saved is not None and not regenerate:
            return saved
        task = asyncio.create_task(cover.write_cover(ctx.runner, ctx.home, job_id, conn=ctx.conn))
        _WRITING[key] = task
        task.add_done_callback(lambda t: _WRITING.pop(key) if _WRITING.get(key) is t else None)
    return await asyncio.shield(task)   # a caller that goes away does not stop the run the others wait for


async def _pdf(ctx: Ctx, key: tuple[str, int], job_id: int, folder) -> None:
    """cover-letter.pdf made from the saved letter, unless it was made from this letter already."""
    async with _RENDERING.setdefault(key, asyncio.Lock()):
        if cover.pdf_is_current(ctx.home, folder):
            return
        try:
            await asyncio.to_thread(cover.cover_pdf, ctx.home, job_id, folder)
        except render.RenderError as e:
            raise HelperError(f"couldn't make the cover letter PDF: {e}", "render_failed") from None


def _edit(msg: dict) -> str | None:
    text = msg.get("text")
    if text is None:
        return None
    if not isinstance(text, str) or len(text) > MAX_EDIT_CHARS or not cover.normalize(text):
        raise HelperError(f"text must be the letter, 1 to {MAX_EDIT_CHARS} characters", "bad_request")
    return cover.normalize(text)


@handler("cover_letter")
async def cover_letter(ctx: Ctx, msg: dict) -> dict:
    job_id = _job_id(ctx, msg, "cover_letter")
    mode, regenerate = msg.get("mode"), msg.get("regenerate", False)
    if mode not in ("text", "file") or not isinstance(regenerate, bool):
        raise HelperError('cover_letter needs mode "text" or "file", and regenerate true or false', "bad_request")
    edited = _edit(msg)
    folder = store.job_folder(ctx.conn, job_id)
    key = (str(ctx.home), job_id)
    if edited is not None:
        if task := _live(key):   # the user's text lands after the letter being written, and stays
            await asyncio.wait([task])
        await asyncio.to_thread(cover.save_letter, folder, edited)
        text = edited
    else:
        text = await _generate(ctx, key, job_id, regenerate)
    if mode == "file":
        await _pdf(ctx, key, job_id, folder)
        return {"ready": True, "text": text, "words": cover.word_count(text)}
    return {"text": text, "words": cover.word_count(text)}
