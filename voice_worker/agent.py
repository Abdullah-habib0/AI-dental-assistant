import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable

import httpx
from livekit import rtc
from livekit.agents import Agent, llm

from backend_client import Backend
from speech_http import RATE, RECEPTIONIST, pcm, synthesize

logger = logging.getLogger(__name__)
GREETING = "Hi, I'm the AI receptionist at Bright Smile Dental. How can I help you today?"


def spoken(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(?m)^\s*(?:#+|[-*])\s+", "", text)
    return " ".join(text.translate(str.maketrans("", "", "*_`")).split())


class Receptionist(Agent):
    def __init__(self, backend: Backend, notify: Callable[[str], Awaitable[None]]):
        super().__init__(instructions="Speak only replies supplied by the dental backend.")
        self.backend = backend
        self.notify = notify
        self.number = 0
        self.played: int | None = None
        self.pending: asyncio.Task | None = None
        self.finished = asyncio.Event()
        self.reason = "ended"

    async def audio(self, text: str):
        try:
            data = await synthesize(text, os.getenv("VOICE_TTS_VOICE") or RECEPTIONIST)
            samples = pcm(data)
            # LiveKit accepts raw PCM. Keep frames short for barge-in.
            size = RATE // 50 * 2
            for offset in range(0, len(samples), size):
                block = samples[offset:offset + size]
                yield rtc.AudioFrame(block, RATE, 1, len(block) // 2)
        except httpx.HTTPStatusError as exc:
            logger.warning("Cartesia returned HTTP %d", exc.response.status_code)
            self.stop("quota" if exc.response.status_code in (402, 429) else "error")
        except Exception as exc:
            logger.warning("Cartesia playback failed (%s)", type(exc).__name__)
            self.stop("error")

    def say(self, text: str):
        return self.session.say(text, audio=self.audio(text), allow_interruptions=True)

    def stop(self, reason: str = "ended"):
        if not self.finished.is_set():
            self.reason = reason
            self.finished.set()
        self.cancel_pending()

    def cancel_pending(self):
        if self.pending and self.pending is not asyncio.current_task():
            self.pending.cancel()
        self.pending = None

    def user_state(self, event):
        if event.new_state == "speaking":
            self.cancel_pending()
            self.session.interrupt()
        elif event.new_state == "away":
            self.stop("silence")

    def provider_error(self, event):
        error = event.error
        if getattr(getattr(error, "error", None), "status_code", None) in (402, 429):
            self.stop("quota")
        elif not getattr(error, "recoverable", False):
            self.stop("error")

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage):
        text = (new_message.text_content or "").strip()
        if not text or self.finished.is_set():
            return
        self.cancel_pending()
        self.number += 1
        self.pending = asyncio.create_task(self.respond(self.number, text))

    async def respond(self, number: int, text: str):
        try:
            await self.notify("thinking")
            result = await self.backend.turn(number, text, self.played)
            if self.pending is not asyncio.current_task() or self.finished.is_set():
                return
            speech = self.say(spoken(result["reply"]))
            await speech.wait_for_playout()
            if not speech.interrupted and self.pending is asyncio.current_task():
                self.played = number
                if result["end_call"]:
                    self.stop()
                else:
                    await self.notify("listening")
        except httpx.HTTPStatusError as exc:
            self.stop("quota" if exc.response.status_code == 429 else "error")
        except Exception as exc:
            logger.warning("Voice response failed (%s)", type(exc).__name__)
            self.stop("error")
