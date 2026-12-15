"""Short-lived voice state for the single-process demo. No transcript is written to disk."""

import asyncio
import re
import secrets
from dataclasses import dataclass, field
from datetime import timedelta

from fastapi import HTTPException
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from app.agent.graph import run_turn
from app.agent.llm import get_voice_agent
from app.agent.voice_prompts import UNAVAILABLE
from app.core.config import settings
from app.features.chat.service import for_agent

JOIN_SECONDS = 60
MAX_TURNS = 30
_GOODBYE = re.compile(r"(?:please )?(?:goodbye|bye|hang up|end (?:the |this )?call)[.!? ]*", re.I)


@dataclass
class Call:
    expiry: asyncio.TimerHandle
    active: bool = False
    history: list[BaseMessage] = field(default_factory=list)
    latest: int = 0
    pending: asyncio.Task | None = None
    last_text: str = ""
    last_reply: dict | None = None


_calls: dict[str, Call] = {}


def end(call_id: str) -> None:
    call = _calls.pop(call_id, None)
    if call:
        call.expiry.cancel()
        if call.pending:
            call.pending.cancel()


def _reserve() -> str:
    if len(_calls) >= settings.voice_max_concurrent_calls:
        raise HTTPException(429, "The receptionist is busy. Please try again shortly.")
    call_id = "dental-" + secrets.token_hex(16)
    _calls[call_id] = Call(asyncio.get_running_loop().call_later(JOIN_SECONDS, end, call_id))
    return call_id


def browser_token() -> dict:
    from livekit import api

    room = _reserve()
    try:
        token = (
            api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
            .with_identity("caller-" + secrets.token_hex(16))
            .with_ttl(timedelta(seconds=JOIN_SECONDS))
            .with_grants(api.VideoGrants(
                room_join=True, room=room, can_publish_sources=["microphone"],
                can_publish_data=False, can_update_own_metadata=False,
            ))
            .with_room_config(api.RoomConfiguration(
                agents=[api.RoomAgentDispatch(agent_name="dental-receptionist")],
                empty_timeout=JOIN_SECONDS, max_participants=2,
            ))
            .to_jwt()
        )
    except Exception:
        end(room)
        raise
    return {"url": settings.livekit_url, "token": token, "max_seconds": settings.voice_max_duration_seconds}


def start(call_id: str) -> dict:
    call = _calls.get(call_id)
    if not call or call.active:
        raise HTTPException(409, "This call is unavailable.")
    call.active = True
    call.expiry.cancel()
    duration = settings.voice_max_duration_seconds
    call.expiry = asyncio.get_running_loop().call_later(duration, end, call_id)
    return {"call_id": call_id, "max_seconds": duration}


async def turn(call_id: str, turn_id: int, text: str, played_turn_id: int | None) -> dict:
    call = _calls.get(call_id)
    if not call or not call.active:
        raise HTTPException(410, "Call has ended.")
    if turn_id <= call.latest:
        if turn_id == call.latest and call.last_text == text and call.last_reply:
            return call.last_reply
        raise HTTPException(409, "Duplicate or stale turn.")
    if turn_id > MAX_TURNS:
        raise HTTPException(429, "Call turn limit reached.")

    # A new utterance supersedes in-flight work. Only remember answers heard in full.
    if call.pending:
        call.pending.cancel()
    if call.last_reply and played_turn_id == call.latest:
        call.history.append(AIMessage(call.last_reply["reply"]))
    call.latest = turn_id
    call.last_text = text
    call.last_reply = None
    history = for_agent(call.history.copy())
    call.history.append(HumanMessage(text))
    task = asyncio.create_task(run_turn(get_voice_agent(), history, text, None))
    call.pending = task
    try:
        result = await task
    except asyncio.CancelledError:
        if task.cancelled() and not asyncio.current_task().cancelling():
            raise HTTPException(409, "Turn interrupted.") from None
        raise
    finally:
        if call.pending is task:
            call.pending = None

    if _calls.get(call_id) is not call or call.latest != turn_id:
        raise HTTPException(409, "Turn interrupted.")
    goodbye = result.urgency == "routine" and bool(_GOODBYE.fullmatch(text))
    reply = UNAVAILABLE if result.failure else result.reply
    if goodbye:
        reply = "Thank you for calling. Goodbye."
    call.last_reply = {
        "call_id": call_id, "turn_id": turn_id, "reply": reply,
        "urgency": result.urgency, "requires_human": result.urgency != "routine",
        "end_call": goodbye or bool(result.failure),
    }
    return call.last_reply
