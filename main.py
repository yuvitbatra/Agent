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

load_dotenv()
logfire.configure()
logfire.instrument_pydantic_ai()

WOLFRAM_MCP_URL = os.environ.get("WOLFRAM_MCP_URL")
BROWSERBASE_API_KEY = os.environ["BROWSERBASE_API_KEY"]
GCAL_CREDENTIALS = os.environ.get(
    "GOOGLE_OAUTH_CREDENTIALS",
    os.path.join(os.path.dirname(__file__), "gcp-oauth.keys.json"),
)
GOOGLE_CLIENT_ID = os.environ["GOOGLE_OAUTH_CLIENT_ID"]
GOOGLE_CLIENT_SECRET = os.environ["GOOGLE_OAUTH_CLIENT_SECRET"]
ALLOWED_FILE_DIR = os.environ["ALLOWED_FILE_DIR"]
OBSIDIAN_VAULT = os.environ["OBSIDIAN_VAULT"]



mcp_servers = [
    MCP(local=StdioTransport(command="uvx", args=["mcp-server-time"]))
        .prefix_tools("time"),
    MCP(local=StdioTransport(command="npx", args=["-y", "@playwright/mcp@latest"]))
        .prefix_tools("browser"),
    MCP(local=StreamableHttpTransport(url=WOLFRAM_MCP_URL))
        .prefix_tools("wolfram"),
    MCP(f"https://mcp.browserbase.com/mcp?browserbaseApiKey={BROWSERBASE_API_KEY}")
        .prefix_tools("bb"),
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
        ))
        .prefix_tools("files"),
    MCP(local=StdioTransport(
            command="npx",
            args=["-y", "obsidian-mcp", OBSIDIAN_VAULT],
        ))
        .prefix_tools("notes"),
    MCP(local=StdioTransport(
            command="npx",
            args=["-y", "@modelcontextprotocol/server-slack"],
            env={
                "SLACK_BOT_TOKEN": os.environ["SLACK_BOT_TOKEN"],
                "SLACK_TEAM_ID": os.environ["SLACK_TEAM_ID"],
            },
        ))
        .prefix_tools("slack"),


]

agent = Agent(
            name = "jarvis",
            model = "ollama:qwen3",
            instructions = SYSTEM_INSTRUCTIONS,
            retries = 3,
            capabilities = [
                guardrails,
                WebSearch(local='duckduckgo'),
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

async def main():
    message_history = []
    MAX_MEMORY_MESSAGES = 30

    # Run the agent in a loop to accept user input
    async with agent:
        while True:
            user_input = await asyncio.to_thread(input, "> ")
            if user_input.lower() == "exit":
                print("goodbye!", flush=True)
                os._exit(0)
            try:
                async with agent.run_stream(
                        user_input,
                        message_history= message_history,
                        deps=Deps(),
                    ) as response:
                    async for text in response.stream_text(delta=True):
                        print(text, end='', flush=True)

                print()

                message_history.extend(response.new_messages())
            except Exception as e:
                print(f"\n[error] {type(e).__name__}: {e}")
                continue
            finally:
                if len(message_history) > MAX_MEMORY_MESSAGES:
                    message_history = message_history[-MAX_MEMORY_MESSAGES:]

if __name__ == "__main__":
    asyncio.run(main())
