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

    message_history = []
    MAX_MEMORY_MESSAGES = 10

    # Run the agent in a loop to accept user input
    while True:
        user_input = input("> ")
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
