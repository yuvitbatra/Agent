import os
import re
import uuid
import asyncio
from slack_bolt.async_app import AsyncApp
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler

from main import agent
from gaurdrails import Deps
from convo_store import set_session, log_turn

app = AsyncApp(token=os.environ["SLACK_BOT_TOKEN"])

histories = {}        # channel -> message_history
pending = {}          # confirmation id -> Future
seen = set()          # de-dupe event ids


def make_confirm(channel):
    async def confirm(message, destructive):
        cid = str(uuid.uuid4())
        fut = asyncio.get_running_loop().create_future()
        pending[cid] = fut
        await app.client.chat_postMessage(
            channel=channel, text=message,
            blocks=[
                {"type": "section", "text": {"type": "mrkdwn", "text": message}},
                {"type": "actions", "elements": [
                    {"type": "button", "action_id": "approve", "value": cid,
                     "style": "primary", "text": {"type": "plain_text", "text": "Approve"}},
                    {"type": "button", "action_id": "deny", "value": cid,
                     "style": "danger", "text": {"type": "plain_text", "text": "Deny"}},
                ]},
            ],
        )
        try:
            return await asyncio.wait_for(fut, timeout=120)
        except asyncio.TimeoutError:
            return False
        finally:
            pending.pop(cid, None)
    return confirm


async def resolve(approved, body):
    cid = body["actions"][0]["value"]
    fut = pending.get(cid)
    if fut and not fut.done():
        fut.set_result(approved)

    # Edit the original message: drop the buttons, show the outcome.
    original = body["message"]["blocks"][0]   # the section block with the prompt
    status = (
        f"Approved by <@{body['user']['id']}>" if approved
        else f" Denied by <@{body['user']['id']}>"
    )
    await app.client.chat_update(
        channel=body["channel"]["id"],
        ts=body["message"]["ts"],
        text=status,
        blocks=[
            original,
            {"type": "context", "elements": [{"type": "mrkdwn", "text": status}]},
        ],
    )


@app.action("approve")
async def on_approve(ack, body):
    await ack()
    await resolve(True, body)


@app.action("deny")
async def on_deny(ack, body):
    await ack()
    await resolve(False, body)


async def handle(event, say):
    # de-dupe Slack retries
    key = event.get("client_msg_id") or event.get("ts")
    if key in seen:
        return
    seen.add(key)

    text = re.sub(r"<@[^>]+>", "", event.get("text", "")).strip()
    if not text:
        return

    channel = event["channel"]
    set_session(channel)

    # Immediate feedback so the user isn't staring at silence while tools run.
    placeholder = await say(text="_…thinking_")

    history = histories.get(channel, [])
    result = await agent.run(
        text, message_history=history,
        deps=Deps(confirm=make_confirm(channel)),
    )
    histories[channel] = (history + result.new_messages())[-12:]
    await log_turn("user", text)
    await log_turn("assistant", result.output)
    await app.client.chat_update(
        channel=channel, ts=placeholder["ts"], text=result.output,
    )


@app.event("app_mention")
async def on_mention(event, say):
    await handle(event, say)


@app.event("message")
async def on_message(event, say):
    if event.get("channel_type") == "im" and not event.get("bot_id"):
        await handle(event, say)


async def main():
    async with agent:
        handler = AsyncSocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
        await handler.start_async()


if __name__ == "__main__":
    asyncio.run(main())
