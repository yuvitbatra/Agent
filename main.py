import asyncio

from dotenv import load_dotenv
from pydantic_ai import Agent

from prompts import SYSTEM_INSTRUCTIONS

async def main():
    load_dotenv()

    agent = Agent(
        name = "Laksh",
        model = "ollama:qwen3",
        instructions = SYSTEM_INSTRUCTIONS
    )

    async with agent.run_stream('Why is the sky blue?') as response:
        async for text in response.stream_text(delta=True):
            print(text, end=' ', flush=True)
            await asyncio.sleep(0.03) 

if __name__ == "__main__":
    asyncio.run(main())
