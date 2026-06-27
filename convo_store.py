"""Redis-backed conversation memory: a durable, searchable transcript of every
turn so the model can pull back earlier parts of the conversation that have
rolled out of the live (in-process) context window.

Wired into the agent as `MCP(local=convo_server).prefix_tools("convo")`, exposing
the `convo_recall_conversation` tool. Each app sets the active session id with
`set_session(...)` before running the agent and logs each turn with `log_turn`.
"""
import os
import json
import time
import contextvars

import redis.asyncio as redis
from fastmcp import FastMCP

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379")
MAX_TURNS = 2000  # keep the transcript bounded per session

# The active conversation id, set per-task by the app before agent.run. A
# ContextVar (not a global) so concurrent Slack channels stay isolated.
_session: contextvars.ContextVar[str] = contextvars.ContextVar(
    "convo_session", default="default"
)

_client: redis.Redis | None = None


def _redis() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.from_url(REDIS_URL, decode_responses=True)
    return _client


def set_session(session: str) -> None:
    """Set the conversation id for the current task (e.g. 'terminal', 'voice',
    a Slack channel)."""
    _session.set(session)


def _key(session: str | None = None) -> str:
    return f"convo:{session or _session.get()}"


async def log_turn(role: str, text: str) -> None:
    """Append one turn (role + text) to the current session's transcript."""
    text = (text or "").strip()
    if not text:
        return
    key = _key()
    entry = json.dumps({"role": role, "text": text, "ts": time.time()})
    try:
        client = _redis()
        await client.rpush(key, entry)
        await client.ltrim(key, -MAX_TURNS, -1)
    except Exception:
        # Memory logging must never break a conversation.
        pass


convo_server = FastMCP("convo")


@convo_server.tool
async def recall_conversation(query: str, k: int = 6) -> str:
    """Search earlier messages in THIS conversation for ones relevant to `query`
    and return the best matches. Use this when the user refers to something said
    earlier that may have scrolled out of recent context.

    Args:
        query: What to look for (keywords/topic from the user's question).
        k: Max number of matching turns to return.
    """
    terms = [t for t in query.lower().split() if len(t) > 2]
    try:
        raw = await _redis().lrange(_key(), 0, -1)
    except Exception as e:
        return f"Conversation store unavailable: {e}"
    if not raw:
        return "No earlier conversation is stored for this session."

    scored = []
    for i, item in enumerate(raw):
        try:
            turn = json.loads(item)
        except (json.JSONDecodeError, TypeError):
            continue
        text = turn.get("text", "")
        low = text.lower()
        score = sum(low.count(t) for t in terms) if terms else 0
        if score:
            scored.append((score, i, turn["role"], text))

    if not scored:
        return f"No earlier messages mention {query!r}."

    # Highest score first; ties broken by recency (later index).
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    lines = [f"{role}: {text}" for _, _, role, text in scored[:k]]
    return "Earlier in this conversation:\n" + "\n".join(lines)
