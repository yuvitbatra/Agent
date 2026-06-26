"""In-process `mac` FastMCP server: local macOS control via built-in CLIs.

Plugged into the agent as `MCP(local=mac_server).prefix_tools("mac")`, exposing
namespaced `mac_*` tools. All shell-outs use argv lists (never shell=True) so
user/model strings can't inject commands.
"""
import os
import asyncio
from datetime import datetime

from fastmcp import FastMCP

_SCREENSHOT_DIR = os.path.join(os.path.dirname(__file__), "screenshots")


async def _run(*argv: str, stdin: str | None = None) -> tuple[int, str, str]:
    """Run a command (argv list, no shell) and return (returncode, stdout, stderr)."""
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE if stdin is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate(stdin.encode() if stdin is not None else None)
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")


async def mac_notify(message: str, title: str = "Jarvis", sound: str = "Glass") -> str:
    """Show a macOS notification banner with a sound. Importable for reuse (e.g. timers).

    Passes text via osascript `argv` so no string escaping/injection is possible.
    """
    rc, _, err = await _run(
        "osascript",
        "-e", "on run argv",
        "-e", "display notification (item 1 of argv) with title (item 2 of argv) "
              "sound name (item 3 of argv)",
        "-e", "end run",
        message, title, sound or "Glass",
    )
    return "Notification shown." if rc == 0 else f"Failed to notify: {err.strip()}"


mac_server = FastMCP("mac")


@mac_server.tool
async def notify(message: str, title: str = "Jarvis", sound: str = "Glass") -> str:
    """Show a macOS notification banner with a sound.

    Args:
        message: The notification body text.
        title: The bold title line (default "Jarvis").
        sound: A built-in macOS sound name, e.g. Glass, Ping, Funk, Hero, Submarine.
    """
    return await mac_notify(message, title, sound)


@mac_server.tool
async def set_volume(level: int) -> str:
    """Set the Mac's system output volume.

    Args:
        level: Volume from 0 (mute) to 100 (max).
    """
    level = max(0, min(100, int(level)))
    rc, _, err = await _run("osascript", "-e", f"set volume output volume {level}")
    return f"Volume set to {level}." if rc == 0 else f"Failed: {err.strip()}"


@mac_server.tool
async def clipboard_get() -> str:
    """Return the current contents of the macOS clipboard as text."""
    rc, out, err = await _run("pbpaste")
    return out if rc == 0 else f"Failed to read clipboard: {err.strip()}"


@mac_server.tool
async def clipboard_set(text: str) -> str:
    """Replace the macOS clipboard contents with the given text."""
    rc, _, err = await _run("pbcopy", stdin=text)
    return "Clipboard updated." if rc == 0 else f"Failed: {err.strip()}"


@mac_server.tool
async def open_app(name: str) -> str:
    """Launch (or focus) a macOS application by name, e.g. "Safari" or "Notes"."""
    rc, _, err = await _run("open", "-a", name)
    return f"Opened {name}." if rc == 0 else f"Failed to open {name}: {err.strip()}"


@mac_server.tool
async def open_url(url: str) -> str:
    """Open a URL in the default browser (or a file path in its default app)."""
    rc, _, err = await _run("open", url)
    return f"Opened {url}." if rc == 0 else f"Failed to open {url}: {err.strip()}"


@mac_server.tool
async def screenshot(path: str = "") -> str:
    """Capture the full screen to a PNG and return the saved file path.

    Args:
        path: Optional absolute path. If empty, saves a timestamped file under ./screenshots.
    """
    if not path:
        os.makedirs(_SCREENSHOT_DIR, exist_ok=True)
        path = os.path.join(
            _SCREENSHOT_DIR, f"screenshot-{datetime.now():%Y%m%d-%H%M%S}.png"
        )
    rc, _, err = await _run("screencapture", "-x", path)
    return f"Saved screenshot to {path}." if rc == 0 else f"Failed: {err.strip()}"
