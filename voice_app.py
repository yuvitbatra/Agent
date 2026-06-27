"""Fully voice-driven front-end for Jarvis.

Talk to the agent: press Enter to start/stop recording, it transcribes your
speech (Groq Whisper), runs the same `agent` as the terminal/Slack apps, and
speaks the reply back with a natural local voice (Kokoro). Slow tool calls emit
continuous spoken progress, and confirmations for gated actions are asked and
answered entirely by voice.

Prereqs: a running Ollama (for memory embeddings) + Redis, `ffmpeg` on PATH,
`brew install espeak-ng` (Kokoro G2P), and GROQ_API_KEY in the environment.
"""
import os
import re
import wave
import asyncio
import tempfile

from dotenv import load_dotenv
from openai import AsyncOpenAI

from main import agent
from gaurdrails import Deps
from convo_store import set_session, log_turn

load_dotenv()

MIC = os.environ.get("VOICE_MIC_INDEX", "default")        # avfoundation audio device
STT_MODEL = os.environ.get("STT_MODEL", "whisper-large-v3")
TTS_VOICE = os.environ.get("TTS_VOICE", "af_heart")
MAX_MEMORY_MESSAGES = 17
_CHUNK_LIMIT = 20 * 1024 * 1024  # split recordings larger than ~20MB before STT

_stt = AsyncOpenAI(
    base_url="https://api.groq.com/openai/v1",
    api_key=os.environ["GROQ_API_KEY"],
)

_kokoro = None  # lazy KPipeline


# ---------------------------------------------------------------- recording ---
async def record(hint: str = "Press Enter to start talking, Enter again to stop") -> str:
    """Record from the mic via ffmpeg until the user presses Enter twice.
    Returns the path to a 16kHz mono WAV."""
    path = tempfile.mktemp(suffix=".wav")
    await asyncio.to_thread(input, f"{hint} ▶ ")
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-f", "avfoundation", "-i", f":{MIC}",
        "-ar", "16000", "-ac", "1", "-y", path,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await asyncio.to_thread(input, "  ⏺  recording… Enter to stop ")
    try:
        proc.stdin.write(b"q")          # tell ffmpeg to quit and finalize the file
        await proc.stdin.drain()
    except (BrokenPipeError, ConnectionResetError):
        pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=5)
    except asyncio.TimeoutError:
        proc.terminate()
        await proc.wait()
    return path


# --------------------------------------------------------------- transcribe ---
async def _transcribe_one(path: str) -> str:
    with open(path, "rb") as f:
        tr = await _stt.audio.transcriptions.create(model=STT_MODEL, file=f)
    return tr.text.strip()


async def transcribe(path: str) -> str:
    """Transcribe a recording. Splits very long audio into sub-limit chunks so
    there is no practical length cap, then stitches the text back together."""
    if os.path.getsize(path) <= _CHUNK_LIMIT:
        return await _transcribe_one(path)

    seg_dir = tempfile.mkdtemp()
    pattern = os.path.join(seg_dir, "chunk%03d.wav")
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", path,
        "-f", "segment", "-segment_time", "600", "-ar", "16000", "-ac", "1",
        "-y", pattern,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    await proc.wait()
    chunks = sorted(os.path.join(seg_dir, f) for f in os.listdir(seg_dir))
    parts = [await _transcribe_one(c) for c in chunks]
    return " ".join(p for p in parts if p)


# --------------------------------------------------------------------- speak ---
async def speak(text: str) -> None:
    """Speak text aloud with Kokoro (synthesize -> 16-bit WAV -> afplay)."""
    text = (text or "").strip()
    if not text:
        return
    global _kokoro
    if _kokoro is None:
        from kokoro import KPipeline
        _kokoro = KPipeline(lang_code="a")  # American English

    def _synth() -> str:
        import numpy as np
        chunks = [audio for _, _, audio in _kokoro(text, voice=TTS_VOICE)]
        if not chunks:
            return ""
        samples = np.concatenate([np.asarray(c, dtype="float32") for c in chunks])
        pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        path = tempfile.mktemp(suffix=".wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)       # Kokoro outputs 24kHz
            w.writeframes(pcm)
        return path

    path = await asyncio.to_thread(_synth)
    if not path:
        return
    proc = await asyncio.create_subprocess_exec(
        "afplay", path,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    await proc.wait()


# ------------------------------------------------------------- confirmations ---
_YES = ("yes", "yeah", "yep", "sure", "approve", "approved", "go ahead", "do it", "ok", "okay")
_NO = ("no", "nope", "don't", "do not", "deny", "denied", "cancel", "stop")


async def voice_confirm(message: str, destructive: bool) -> bool:
    """Ask the user to approve an action by voice and listen for the answer."""
    await speak(message.replace("`", "") + ". Say yes or no.")
    reply = (await transcribe(await record("Answer by voice"))).lower()
    print(f"  (heard: {reply!r})")
    if any(w in reply for w in _NO):
        await speak("Okay, I won't.")
        return False
    if any(w in reply for w in _YES):
        await speak("Okay, doing it.")
        return True
    # Unclear: default to safe (decline), stricter for destructive actions.
    await speak("I didn't catch a clear yes, so I'll hold off.")
    return False


# ----------------------------------------------------------------- main loop ---
_SENTENCE_END = re.compile(r".*?[.!?。](\s|$)|.+\n", re.DOTALL)


async def main():
    set_session("voice")
    message_history = []
    await speak("Hey, I'm listening.")
    async with agent:
        while True:
            text = await transcribe(await record())
            print(f"> {text}")
            if not text:
                continue
            if text.lower().strip(" .!") in ("exit", "quit", "goodbye"):
                await speak("Goodbye!")
                os._exit(0)
            try:
                reply, buf = "", ""
                async with agent.run_stream(
                    text, message_history=message_history,
                    deps=Deps(progress=speak, confirm=voice_confirm),
                ) as response:
                    async for delta in response.stream_text(delta=True):
                        print(delta, end="", flush=True)
                        reply += delta
                        buf += delta
                        # Speak each complete sentence as it streams in.
                        while (m := _SENTENCE_END.match(buf)):
                            sentence = buf[:m.end()].strip()
                            buf = buf[m.end():]
                            await speak(sentence)
                print()
                if buf.strip():
                    await speak(buf)
                message_history.extend(response.new_messages())
                await log_turn("user", text)
                await log_turn("assistant", reply)
            except Exception as e:
                print(f"\n[error] {type(e).__name__}: {e}")
                await speak("Sorry, something went wrong.")
            finally:
                if len(message_history) > MAX_MEMORY_MESSAGES:
                    message_history = message_history[-MAX_MEMORY_MESSAGES:]


if __name__ == "__main__":
    asyncio.run(main())
