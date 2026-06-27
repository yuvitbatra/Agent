"""In-process `memory` FastMCP server: durable long-term facts about the user.

Two-tier design:
  - Hot tier: the most-recent facts kept in a deque and injected into the agent's
    context every turn (`memories_block`), so recent stuff needs no lookup.
  - Cold tier: every fact stored durably in SQLite with an embedding, recalled by
    semantic (cosine) similarity via a local Ollama embed model.

Wired in as `MCP(local=memory_server).prefix_tools("memory")`.
"""
import os
import math
import sqlite3
import asyncio
from array import array
from collections import deque
from datetime import datetime

from fastmcp import FastMCP
from openai import AsyncOpenAI

_DB_PATH = os.environ.get(
    "MEMORY_DB_PATH", os.path.join(os.path.dirname(__file__), "memory.db")
)
_EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
_OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")
_HOT_SIZE = 8

# Most-recent facts, always injected into context. Primed from SQLite on import.
_hot: deque[str] = deque(maxlen=_HOT_SIZE)

_embed_client = AsyncOpenAI(base_url=_OLLAMA_URL, api_key="ollama")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS memories ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "text TEXT NOT NULL, created TEXT NOT NULL, embedding BLOB)"
    )
    return conn


def _prime_hot() -> None:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT text FROM memories ORDER BY id DESC LIMIT ?", (_HOT_SIZE,)
        ).fetchall()
    finally:
        conn.close()
    _hot.clear()
    for (text,) in reversed(rows):  # oldest -> newest so deque order is chronological
        _hot.append(text)


_prime_hot()


async def _embed(text: str) -> array:
    """Embed text with the local Ollama model; returns a float32 array."""
    resp = await _embed_client.embeddings.create(model=_EMBED_MODEL, input=text)
    return array("f", resp.data[0].embedding)


def _cosine(a: array, b: array) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb) if na and nb else 0.0


memory_server = FastMCP("memory")


@memory_server.tool
async def remember(text: str) -> str:
    """Save a durable fact about the user (a preference, name, ongoing project,
    person, etc.) so you remember it in future conversations.

    Args:
        text: The fact to remember, as a short self-contained sentence.
    """
    text = (text or "").strip()
    if not text:
        return "Nothing to remember (empty text)."
    try:
        emb = await _embed(text)
    except Exception as e:
        return f"Could not embed the memory (is the embed model pulled?): {e}"

    def _insert():
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO memories (text, created, embedding) VALUES (?, ?, ?)",
                (text, datetime.now().astimezone().isoformat(), emb.tobytes()),
            )
            conn.commit()
        finally:
            conn.close()

    await asyncio.to_thread(_insert)
    _hot.append(text)
    return f"Got it — I'll remember that: {text}"


@memory_server.tool
async def recall(query: str, k: int = 5) -> str:
    """Return the saved facts most semantically relevant to `query`. Use this for
    older facts that aren't in the recent list already shown to you.

    Args:
        query: What you're trying to remember about the user.
        k: Max number of facts to return.
    """
    try:
        qemb = await _embed(query)
    except Exception as e:
        return f"Could not embed the query: {e}"

    def _load():
        conn = _connect()
        try:
            return conn.execute(
                "SELECT id, text, embedding FROM memories"
            ).fetchall()
        finally:
            conn.close()

    rows = await asyncio.to_thread(_load)
    if not rows:
        return "I don't have any saved memories yet."

    scored = []
    for mid, text, blob in rows:
        emb = array("f")
        if blob:
            emb.frombytes(blob)
        scored.append((_cosine(qemb, emb), mid, text))
    scored.sort(reverse=True)

    top = [f"[{mid}] {text}" for score, mid, text in scored[:k] if score > 0.0]
    if not top:
        return f"Nothing saved seems related to {query!r}."
    return "Relevant memories:\n" + "\n".join(top)


@memory_server.tool
async def list_memories() -> str:
    """List every saved memory with its id."""
    def _load():
        conn = _connect()
        try:
            return conn.execute(
                "SELECT id, text FROM memories ORDER BY id"
            ).fetchall()
        finally:
            conn.close()

    rows = await asyncio.to_thread(_load)
    if not rows:
        return "No memories saved yet."
    return "\n".join(f"[{mid}] {text}" for mid, text in rows)


@memory_server.tool
async def forget(id: int) -> str:
    """Delete a saved memory by its id (from list_memories/recall)."""
    def _delete():
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (id,))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()

    n = await asyncio.to_thread(_delete)
    _prime_hot()  # rebuild the hot cache in case the deleted fact was in it
    return f"Forgot memory {id}." if n else f"No memory with id {id}."


def memories_block() -> str:
    """A compact bullet list of the recent (hot) facts for context injection, or
    '' when there are none."""
    if not _hot:
        return ""
    return "\n".join(f"- {t}" for t in _hot)
