"""In-process `timer` FastMCP server: countdown timers and clock-time reminders.

Plugged into the agent as `MCP(local=timer_server).prefix_tools("timer")`. The
countdown is a plain asyncio task on the agent's own event loop, so it fires a
Mac banner + sound when due even after the tool call returns — as long as the
process is alive (always, under Slack Socket Mode).
"""
import time
import uuid
import asyncio
from datetime import datetime, timedelta

from fastmcp import FastMCP

from mac_tools import mac_notify

# id -> {"label", "due", "task", "kind", "message"}
_timers: dict[str, dict] = {}


def _parse_time(s: str) -> datetime:
    """Parse an absolute time: ISO 8601, 'HH:MM' (24h), or '3:30 PM'. Rolls to
    tomorrow if the clock time has already passed today."""
    now = datetime.now().astimezone()
    s2 = s.strip()
    try:
        dt = datetime.fromisoformat(s2)
        return dt if dt.tzinfo else dt.replace(tzinfo=now.tzinfo)
    except ValueError:
        pass
    for fmt in ("%H:%M", "%I:%M %p", "%I:%M%p", "%I %p", "%I%p"):
        try:
            t = datetime.strptime(s2.upper(), fmt)
        except ValueError:
            continue
        dt = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        return dt + timedelta(days=1) if dt <= now else dt
    raise ValueError(
        f"Could not parse time {s!r}. Use 'HH:MM' (24h), '3:30 PM', or an ISO datetime."
    )


async def _fire(tid: str, title: str, message: str, due_ts: float) -> None:
    try:
        await asyncio.sleep(max(0.0, due_ts - time.time()))
        await mac_notify(message, title)
    finally:
        _timers.pop(tid, None)


def _schedule(label: str, message: str, due_ts: float, kind: str) -> str:
    tid = uuid.uuid4().hex[:6]
    task = asyncio.create_task(_fire(tid, f"⏰ {label}", message, due_ts))
    _timers[tid] = {"label": label, "due": due_ts, "task": task,
                    "kind": kind, "message": message}
    return tid


timer_server = FastMCP("timer")


@timer_server.tool
async def set_timer(minutes: float, label: str = "Timer") -> str:
    """Start a countdown timer that fires a Mac banner + sound when it finishes.

    Args:
        minutes: How long from now, in minutes (fractions allowed, e.g. 0.5).
        label: A short name shown in the notification.
    """
    if minutes <= 0:
        return "Duration must be greater than 0 minutes."
    due = time.time() + minutes * 60
    tid = _schedule(label, f"{label} is up! ({minutes:g} min)", due, "timer")
    return f"Timer '{label}' set for {minutes:g} min — id {tid}."


@timer_server.tool
async def set_reminder(at_time: str, message: str) -> str:
    """Set a reminder for a specific clock time that fires a Mac banner + sound.

    Args:
        at_time: When to fire — 'HH:MM' (24h), '3:30 PM', or an ISO datetime.
        message: The reminder text to show.
    """
    try:
        when = _parse_time(at_time)
    except ValueError as e:
        return str(e)
    tid = _schedule(message[:40] or "Reminder", message, when.timestamp(), "reminder")
    return f"Reminder set for {when:%a %H:%M} — id {tid}."


@timer_server.tool
def list_timers() -> str:
    """List all pending timers and reminders with their time remaining."""
    if not _timers:
        return "No active timers or reminders."
    now = time.time()
    lines = []
    for tid, t in sorted(_timers.items(), key=lambda kv: kv[1]["due"]):
        rem = int(max(0, t["due"] - now))
        mm, ss = divmod(rem, 60)
        lines.append(f"  [{tid}] {t['kind']}: {t['label']} — {mm}m{ss:02d}s left")
    return "Active:\n" + "\n".join(lines)


@timer_server.tool
def cancel_timer(id: str) -> str:
    """Cancel a pending timer or reminder by its id (from set_timer/list_timers)."""
    t = _timers.pop(id, None)
    if not t:
        return f"No active timer with id {id}."
    t["task"].cancel()
    return f"Cancelled '{t['label']}' (id {id})."
