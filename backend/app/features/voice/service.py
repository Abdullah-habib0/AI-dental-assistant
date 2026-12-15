"""Shared voice sessions. Only live model tasks are local to a server process."""

import asyncio
import base64
import hmac
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, messages_from_dict, messages_to_dict
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import run_turn
from app.agent.llm import get_voice_agent
from app.agent.tools import apply_action, pending_action
from app.agent.voice_actions import explicit_yes
from app.agent.voice_prompts import UNAVAILABLE
from app.core.config import settings
from app.core.time import utcnow
from app.features.auth.models import User
from app.features.clinic import service as clinic
from app.features.scheduling import service as scheduling
from app.features.voice import repository

JOIN_SECONDS = 60
MAX_TURNS = 30
_GOODBYE = re.compile(r"(?:please )?(?:goodbye|bye|hang up|end (?:the |this )?call)[.!? ]*", re.I)
CONTEXT_TURNS = 8


@dataclass
class Context:
    # Each entry is [caller text, reply heard in full]. The latest response
    # stays separate until the worker acknowledges its playback.
    turns: list[list[str]] = field(default_factory=list)
    response: dict | None = None
    user_id: int | None = None
    # Tool calls and their paired results for the two most recent turns.
    traces: list[list[dict]] = field(default_factory=list)

    def history(self) -> list:
        history = []
        offset = len(self.turns) - len(self.traces)
        for i, (question, *answers) in enumerate(self.turns):
            history.append(HumanMessage(question))
            if answers:
                if i >= offset:
                    history.extend(messages_from_dict(self.traces[i - offset]))
                history.append(AIMessage(answers[0]))
        return history

    def remember_tools(self, messages: list) -> None:
        # Drop provider metadata and model reasoning. Keep the tool artifacts
        # that identify checked appointments, never expose them to the browser.
        trace = []
        for message in messages:
            if isinstance(message, AIMessage) and message.tool_calls:
                trace.append(AIMessage("", tool_calls=message.tool_calls))
            elif isinstance(message, ToolMessage):
                trace.append(ToolMessage(
                    message.text, name=message.name, tool_call_id=message.tool_call_id,
                    artifact=message.artifact,
                ))
        self.traces[-1] = messages_to_dict(trace)

    def seal(self, cipher: Fernet) -> bytes:
        return cipher.encrypt(json.dumps(vars(self)).encode())

    @classmethod
    def open(cls, cipher: Fernet, payload: bytes | None) -> "Context":
        if payload is None:
            return cls()
        try:
            return cls(**json.loads(cipher.decrypt(payload)))
        except InvalidToken:
            raise HTTPException(410, "Call has ended.") from None


def _cipher(call_id: str) -> Fernet:
    # Domain-separated key per room. All instances already share SECRET_KEY.
    key = hmac.digest(settings.secret_key.encode(), b"voice-context-v1:" + call_id.encode(), "sha256")
    return Fernet(base64.urlsafe_b64encode(key))


# Best-effort cancellation saves model work on the same event loop. Correctness
# across workers comes from the database's conditional write in finish_turn.
_inflight: dict[tuple[str, int], asyncio.Task] = {}


def _cancel_local(call_id: str, before: int = MAX_TURNS + 1) -> None:
    for (room, number), task in list(_inflight.items()):
        if room == call_id and number < before:
            task.get_loop().call_soon_threadsafe(task.cancel)


async def end(session: AsyncSession, call_id: str) -> None:
    await repository.end(session, call_id)
    _cancel_local(call_id)


async def browser_token(session: AsyncSession, user: User | None = None) -> dict:
    from livekit import api

    room = "dental-" + secrets.token_hex(16)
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
    identity = Context(user_id=user.id).seal(_cipher(room)) if user else None
    await repository.reserve(session, room, JOIN_SECONDS, context=identity)
    return {"url": settings.livekit_url, "token": token, "max_seconds": settings.voice_max_duration_seconds}


async def start(session: AsyncSession, call_id: str) -> dict:
    duration = settings.voice_max_duration_seconds
    async with repository.locked_call(session, call_id, starting=True) as call:
        call.active = True
        call.expires_at = utcnow() + timedelta(seconds=duration)
    return {"call_id": call_id, "max_seconds": duration}


async def turn(session: AsyncSession, call_id: str, turn_id: int, text: str, played_turn_id: int | None) -> dict:
    cipher = _cipher(call_id)
    async with repository.locked_call(session, call_id) as call:
        context = Context.open(cipher, call.encrypted_context)
        if turn_id <= call.latest:
            if turn_id == call.latest and context.response and context.turns[-1][0] == text:
                return context.response
            raise HTTPException(409, "Duplicate or stale turn.")
        if turn_id > MAX_TURNS:
            raise HTTPException(429, "Call turn limit reached.")

        user = await session.get(User, context.user_id) if context.user_id is not None else None
        if context.user_id is not None and user is None:
            raise HTTPException(401, "Call identity is unavailable.")
        if context.response and played_turn_id == call.latest and turn_id == call.latest + 1:
            context.turns[-1].append(context.response["reply"])
        elif context.traces:
            context.traces[-1] = []
        history = context.history()
        context.response = None
        context.turns.append([text])
        context.turns = context.turns[-CONTEXT_TURNS:]
        context.traces = [*context.traces[-1:], []]
        call.latest = turn_id
        call.encrypted_context = context.seal(cipher)
        expires_at = call.expires_at

    _cancel_local(call_id, before=turn_id)
    task = asyncio.create_task(run_turn(get_voice_agent(), history, text, user))
    _inflight[call_id, turn_id] = task
    try:
        async with asyncio.timeout((expires_at - utcnow()).total_seconds()):
            result = await task
    except TimeoutError:
        async with session.begin():
            await repository.purge_expired(session)
        raise HTTPException(409, "Turn interrupted.") from None
    except asyncio.CancelledError:
        if task.cancelled() and not asyncio.current_task().cancelling():
            raise HTTPException(409, "Turn interrupted.") from None
        raise
    finally:
        _inflight.pop((call_id, turn_id), None)

    goodbye = result.urgency == "routine" and bool(_GOODBYE.fullmatch(text))
    reply = UNAVAILABLE if result.failure else result.reply
    if goodbye:
        reply = "Thank you for calling. Goodbye."
    response = {
        "call_id": call_id, "turn_id": turn_id, "reply": reply,
        "urgency": result.urgency, "requires_human": result.urgency != "routine",
        "end_call": goodbye or bool(result.failure),
    }
    context.response = response
    if result.voice_action:
        action, _ = pending_action([*history, HumanMessage(text)])
        if (result.urgency != "routine" or result.failure or not action or action != result.voice_action
                or not explicit_yes(text, action["action"])):
            raise HTTPException(409, "That change is no longer waiting for confirmation.")
        async with repository.locked_call(session, call_id) as call:
            if call.latest != turn_id:
                raise HTTPException(409, "Turn interrupted.")
            response["reply"] = await _commit_appointment(session, action, user)
            if call.expires_at <= utcnow():
                raise HTTPException(409, "Call expired.")
            call.encrypted_context = context.seal(cipher)
        return response
    if not result.failure and result.urgency == "routine":
        context.remember_tools(result.new_messages)
    await repository.finish_turn(session, call_id, turn_id, context.seal(cipher))
    return response


async def _commit_appointment(session: AsyncSession, action: dict, user: User | None) -> str:
    # The scheduling service owns a transaction. Use a savepoint so its write
    # and the cached spoken result commit or roll back together under the call lock.
    try:
        async with AsyncSession(bind=await session.connection(), expire_on_commit=False,
                                join_transaction_mode="create_savepoint") as booking:
            _, appointment = await apply_action(booking, action, user)
    except (clinic.NotFound, scheduling.SchedulingError) as exc:
        return f"{exc} Nothing was changed. Would you like to try another time?"
    if action["action"] == "cancel":
        return "Your appointment has been cancelled. Is there anything else I can help with?"
    local = appointment.start_time.replace(tzinfo=UTC).astimezone(ZoneInfo(settings.clinic_timezone))
    verb = "booked" if action["action"] == "book" else "moved"
    return f"You're all set. Your appointment is {verb} for {local:%A, %B %d at %I:%M %p}."
