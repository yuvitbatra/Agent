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
    while True:
        user_input = input("> ")
        if user_input.lower() == "exit":
            print("goodbye!")
            break
        async with agent.run_stream(user_input) as response:
            async for text in response.stream_text(delta=True):
                print(text, end=' ', flush=True)
                await asyncio.sleep(0.03) 
        print()

if __name__ == "__main__":
    asyncio.run(main())
