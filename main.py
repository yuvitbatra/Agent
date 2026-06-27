import ollama_patch  # noqa: F401  -- must run before any Ollama request
import os
import asyncio
import logfire

from datetime import datetime

from dotenv import load_dotenv
from pydantic_ai import Agent
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport
from pydantic_ai.capabilities import (
    Thinking, WebSearch, WebFetch, MCP,
    ToolSearch
    )

from prompts import SYSTEM_INSTRUCTIONS
from gaurdrails import guardrails, Deps
from timer_tools import timer_server
from mac_tools import mac_server
from memory_tools import memory_server, memories_block
from convo_store import convo_server, set_session, log_turn

load_dotenv()
logfire.configure()
logfire.instrument_pydantic_ai()

WOLFRAM_MCP_URL = os.environ.get("WOLFRAM_MCP_URL")
GCAL_CREDENTIALS = os.environ.get(
    "GOOGLE_OAUTH_CREDENTIALS",
    os.path.join(os.path.dirname(__file__), "gcp-oauth.keys.json"),
)
GOOGLE_CLIENT_ID = os.environ["GOOGLE_OAUTH_CLIENT_ID"]
GOOGLE_CLIENT_SECRET = os.environ["GOOGLE_OAUTH_CLIENT_SECRET"]
ALLOWED_FILE_DIR = os.environ["ALLOWED_FILE_DIR"]
OBSIDIAN_VAULT = os.environ["OBSIDIAN_VAULT"]



# Everyday servers are NOT deferred so the model sees them directly and calls them
# (qwen3:30b reliably uses visible tools but does not reliably call the ToolSearch
# discovery tool — deferred servers were being ignored, e.g. calendar queries).
# Only the heavy/rare servers stay deferred to keep the prompt from ballooning:
# Playwright (~25 tools) and Wolfram. They're discoverable via ToolSearch when needed.
mcp_servers = [
    MCP(local=StdioTransport(command="uvx", args=["mcp-server-time"]))
        .prefix_tools("time"),
    MCP(local=StdioTransport(
            command="npx",
            args=["-y", "@cocal/google-calendar-mcp"],
            env={"GOOGLE_OAUTH_CREDENTIALS": GCAL_CREDENTIALS},
        ))
        .prefix_tools("gcal"),
    MCP(local=StdioTransport(
            command="uvx",
            args=["workspace-mcp", "--single-user", "--tools", "gmail", "tasks"],
            env={
                "GOOGLE_OAUTH_CLIENT_ID": GOOGLE_CLIENT_ID,
                "GOOGLE_OAUTH_CLIENT_SECRET": GOOGLE_CLIENT_SECRET,
                "OAUTHLIB_INSECURE_TRANSPORT": "1",
            },
        ))
        .prefix_tools("google"),
    MCP(local=StdioTransport(
            command="npx",
            args=["-y", "@modelcontextprotocol/server-filesystem", ALLOWED_FILE_DIR],
        ), id="files", defer_loading=True)
        .prefix_tools("files"),
    MCP(local=StdioTransport(
            command="npx",
            args=["-y", "obsidian-mcp", OBSIDIAN_VAULT],
        ), id="notes", defer_loading=True)
        .prefix_tools("notes"),
    MCP(local=StdioTransport(
            command="npx",
            args=["-y", "@modelcontextprotocol/server-slack"],
            env={
                "SLACK_BOT_TOKEN": os.environ["SLACK_BOT_TOKEN"],
                "SLACK_TEAM_ID": os.environ["SLACK_TEAM_ID"],
            },
        ), id="slack", defer_loading=True)
        .prefix_tools("slack"),

    # In-process FastMCP servers (timers fire on this loop) — always available.
    MCP(local=timer_server).prefix_tools("timer"),
    MCP(local=mac_server).prefix_tools("mac"),
    MCP(local=memory_server).prefix_tools("memory"),
    MCP(local=convo_server).prefix_tools("convo"),

    # Heavy/rare — kept deferred (discoverable via ToolSearch) to limit prompt size.
    MCP(local=StdioTransport(command="npx", args=["-y", "@playwright/mcp@latest"]),
        id="browser", defer_loading=True)
        .prefix_tools("browser"),
    MCP(local=StreamableHttpTransport(url=WOLFRAM_MCP_URL),
        id="wolfram", defer_loading=True)
        .prefix_tools("wolfram"),
]

agent = Agent(
            name = "jarvis",
            model = "ollama:qwen3:30b",
            instructions = SYSTEM_INSTRUCTIONS,
            retries = 3,
            capabilities = [
                guardrails,
                WebSearch(native=False, local='duckduckgo'),
                WebFetch(local=True),
                ToolSearch(strategy="keywords"),
                *mcp_servers
            ]
    )

@agent.instructions
def current_date() -> str:
    now = datetime.now().astimezone()
    return (
        f"The current date is {now:%A, %Y-%m-%d} ({now:%Z}). "
        "When the user asks about calendar events or dates without specifying a "
        "year or range, assume they mean dates on or after today."
    )


@agent.instructions
def known_memories() -> str:
    block = memories_block()
    return f"What you remember about the user:\n{block}" if block else ""

async def main():
    message_history = []
    MAX_MEMORY_MESSAGES = 17

    # Run the agent in a loop to accept user input
    set_session("terminal")
    async with agent:
        while True:
            user_input = await asyncio.to_thread(input, "> ")
            if user_input.lower() == "exit":
                print("goodbye!", flush=True)
                os._exit(0)
            try:
                reply = ""
                async with agent.run_stream(
                        user_input,
                        message_history= message_history,
                        deps=Deps(),
                    ) as response:
                    async for text in response.stream_text(delta=True):
                        print(text, end='', flush=True)
                        reply += text

                print()

                message_history.extend(response.new_messages())
                await log_turn("user", user_input)
                await log_turn("assistant", reply)
            except Exception as e:
                print(f"\n[error] {type(e).__name__}: {e}")
                continue
            finally:
                if len(message_history) > MAX_MEMORY_MESSAGES:
                    message_history = message_history[-MAX_MEMORY_MESSAGES:]

if __name__ == "__main__":
    asyncio.run(main())
