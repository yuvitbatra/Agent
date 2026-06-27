
import asyncio
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional
from pydantic_ai.capabilities import Hooks

READONLY = ("read", "list", "search", "get", "current", "fetch",
            "find", "view", "show", "time", "weather", "post", "search")

DESTRUCTIVE = ("delete", "remove", "destroy", "erase", "clear", "cancel",
               "stop", "abort", "terminate", "end", "close", "trash")

# Benign local tools (in-process timer/mac/memory servers) that should never
# prompt. timer_cancel_timer and memory_forget are intentionally absent —
# cancelling and deleting stay gated.
LOCAL_SAFE = frozenset({
    "mac_notify", "mac_set_volume", "mac_clipboard_get", "mac_clipboard_set",
    "mac_open_app", "mac_open_url", "mac_screenshot",
    "timer_set_timer", "timer_set_reminder", "timer_list_timers",
    "memory_remember", "memory_recall", "memory_list_memories",
    "convo_recall_conversation",
})

# How often to emit a "still working" heartbeat during a slow tool, in seconds.
_HEARTBEAT_SECS = 8


@dataclass
class Deps:
    # async (message, destructive) -> bool ; None = fall back to terminal
    confirm: Optional[Callable[[str, bool], Awaitable[bool]]] = None
    # async (message) -> None ; spoken/printed progress for slow tools. None = silent.
    progress: Optional[Callable[[str], Awaitable[None]]] = None


def _has(name, words):
    n = name.lower()
    return any(w in n for w in words)


async def _terminal_confirm(message, destructive):
    print(f"\n[confirm] {message}")
    prompt = "  type 'yes' to allow: " if destructive else "  Proceed? [y/N] "
    reply = (await asyncio.to_thread(input, prompt)).strip().lower()
    return reply == "yes" if destructive else reply in ("y", "yes")


def _pretty(name: str) -> str:
    """Turn a tool name like 'gcal_list_events' into 'gcal list events' for speech."""
    return name.replace("_", " ")


async def _run(ctx, name, args, handler):
    """Run the tool, emitting spoken/printed progress for slow ones when a
    `progress` callback is provided (voice mode). Silent otherwise."""
    progress = getattr(ctx.deps, "progress", None) if ctx.deps else None
    if not progress:
        return await handler(args)

    async def _heartbeat():
        try:
            while True:
                await asyncio.sleep(_HEARTBEAT_SECS)
                await progress("Still working on it…")
        except asyncio.CancelledError:
            pass

    await progress(f"Working on {_pretty(name)}…")
    beat = asyncio.create_task(_heartbeat())
    try:
        return await handler(args)
    finally:
        beat.cancel()


async def _confirm(ctx, *, call, tool_def, args, handler):
    name = call.tool_name
    if name in LOCAL_SAFE:
        return await _run(ctx, name, args, handler)
    if _has(name, READONLY) and not _has(name, DESTRUCTIVE):
        return await _run(ctx, name, args, handler)

    destructive = _has(name, DESTRUCTIVE)
    message = f"Jarvis wants to run `{name}`\nargs: {str(args)[:500]}"

    confirm_fn = getattr(ctx.deps, "confirm", None) if ctx.deps else None
    confirm_fn = confirm_fn or _terminal_confirm

    if await confirm_fn(message, destructive):
        return await _run(ctx, name, args, handler)
    return "Action declined by the user."


guardrails = Hooks(tool_execute=_confirm)
