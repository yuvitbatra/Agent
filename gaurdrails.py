
import asyncio
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional
from pydantic_ai.capabilities import Hooks

READONLY = ("read", "list", "search", "get", "current", "fetch",
            "find", "view", "show", "time", "weather", "post", "search")

DESTRUCTIVE = ("delete", "remove", "destroy", "erase", "clear", "cancel",
               "stop", "abort", "terminate", "end", "close", "trash")


@dataclass
class Deps:
    # async (message, destructive) -> bool ; None = fall back to terminal
    confirm: Optional[Callable[[str, bool], Awaitable[bool]]] = None


def _has(name, words):
    n = name.lower()
    return any(w in n for w in words)


async def _terminal_confirm(message, destructive):
    print(f"\n[confirm] {message}")
    prompt = "  type 'yes' to allow: " if destructive else "  Proceed? [y/N] "
    reply = (await asyncio.to_thread(input, prompt)).strip().lower()
    return reply == "yes" if destructive else reply in ("y", "yes")


async def _confirm(ctx, *, call, tool_def, args, handler):
    name = call.tool_name
    if _has(name, READONLY) and not _has(name, DESTRUCTIVE):
        return await handler(args)

    destructive = _has(name, DESTRUCTIVE)
    message = f"Jarvis wants to run `{name}`\nargs: {str(args)[:500]}"

    confirm_fn = getattr(ctx.deps, "confirm", None) if ctx.deps else None
    confirm_fn = confirm_fn or _terminal_confirm

    if await confirm_fn(message, destructive):
        return await handler(args)
    return "Action declined by the user."


guardrails = Hooks(tool_execute=_confirm)
