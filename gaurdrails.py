
import asyncio
from pydantic_ai.capabilities import Hooks

READONLY = ("read", "list", "search", "get", "current", "fetch",
            "find", "view", "show", "time", "weather")

DESTRUCTIVE = ("delete", "remove", "destroy", "erase", "clear", "cancel",
               "stop", "abort", "terminate", "end", "close", "trash")

def _has(name, words):
    n = name.lower()
    return any(n in w for w in words)

async def _confirm(ctx, *, call, tool_def, args, handler):
    name = call.tool_name

    if _has(name, READONLY) and not _has(name, DESTRUCTIVE):
        return await handler(args)

    print(f"\n[confirm] Jarvis wants to run: {name}")
    print(f"args: {args}")

    if _has(name, DESTRUCTIVE):
        print("THIS DELETES DATA. Type 'yes' to allow.")
        reply = (await asyncio.to_thread(input, "> ")).strip().lower()
        ok = reply == "yes"
    else:
        reply = (await asyncio.to_thread(input, "Proceed? [y/N] ")).strip().lower()
        ok = reply in ("y", "yes")

    if ok:
        return await handler(args)
    return "Action declined by the user."


guardrails = Hooks(tool_execute=_confirm)
