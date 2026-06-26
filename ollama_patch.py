"""Workaround: Ollama's /v1 endpoint rejects assistant messages whose `content`
is null, which pydantic-ai emits for tool-call-only replies (openai.py:1285).
Force empty-string content instead. Safe to remove once pydantic-ai/Ollama fix it.
"""
from pydantic_ai.models.openai import OpenAIChatModel

_ctx = OpenAIChatModel._MapModelResponseContext
_orig = _ctx._into_message_param


def _into_message_param(self):
    msg = _orig(self)
    if msg is not None and msg.get("content") is None:
        msg["content"] = ""
    return msg


_ctx._into_message_param = _into_message_param
