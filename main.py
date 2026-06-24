import asyncio
import logfire

from dotenv import load_dotenv
from pydantic_ai import Agent
from pydantic_ai.capabilities import (
    Thinking, WebSearch, WebFetch,
    )

from prompts import SYSTEM_INSTRUCTIONS

load_dotenv()
logfire.configure()
logfire.instrument_pydantic_ai()

agent = Agent(
            model = "ollama:qwen3",
            instructions = SYSTEM_INSTRUCTIONS,
            capabilities = [
                Thinking(effort="medium"),
                WebSearch(local='duckduckgo'),
                WebFetch(local=True),
            ]
    )

async def main():
    message_history = []
    MAX_MEMORY_MESSAGES = 10

    # Run the agent in a loop to accept user input
    while True:
        user_input = await asyncio.to_thread(input, "> ")
        if user_input.lower() == "exit":
            print("goodbye!")
            break
        async with agent.run_stream(
                user_input,
                message_history= message_history
            ) as response:
            async for text in response.stream_text(delta=True):
                print(text, end='', flush=True)
                await asyncio.sleep(0.03)  

        print()

        message_history.extend(response.new_messages())

        if len(message_history) > MAX_MEMORY_MESSAGES:
            message_history = message_history[-MAX_MEMORY_MESSAGES:]

if __name__ == "__main__":
    asyncio.run(main())
