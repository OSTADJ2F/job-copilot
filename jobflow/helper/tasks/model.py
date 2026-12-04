"""The Claude model every task uses, as the side panel shows and sets it."""
from jobflow.helper import claude
from jobflow.helper.app import Ctx, HelperError, handler


@handler("model")
async def model_handler(ctx: Ctx, msg: dict) -> dict:
    """{get: true} -> {model}; {model: "sonnet" | "haiku"} keeps it (the jobflow commands use it too), and the next
    task runs on it; replies {model}."""
    if msg.get("get") is True:
        return {"model": claude.model_setting(ctx.home)}
    model = msg.get("model")
    if model not in claude.MODELS:
        raise HelperError(f"model must be one of: {', '.join(claude.MODELS)}", "bad_request")
    claude.save_model_setting(ctx.home, model)
    if callable(getattr(ctx.runner, "set_model", None)):
        ctx.runner.set_model(model)
    return {"model": model}
