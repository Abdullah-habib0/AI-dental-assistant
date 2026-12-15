"""Keep row locks short. No transaction spans a model or LiveKit request."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.time import utcnow
from app.features.voice.models import VoiceSession


async def purge_expired(session: AsyncSession) -> None:
    await session.execute(delete(VoiceSession).where(VoiceSession.expires_at <= utcnow()))


async def reserve(session: AsyncSession, call_id: str, seconds: int, *, context: bytes | None = None) -> None:
    async with session.begin():
        # Counting rows alone races when two instances see the last free slot.
        # SQLite already takes a write lock with BEGIN IMMEDIATE.
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(text("LOCK TABLE voice_sessions IN EXCLUSIVE MODE"))
        await purge_expired(session)
        count = await session.scalar(select(func.count()).select_from(VoiceSession))
        if count >= settings.voice_max_concurrent_calls:
            raise HTTPException(429, "The receptionist is busy. Please try again shortly.")
        session.add(VoiceSession(id=call_id, expires_at=utcnow() + timedelta(seconds=seconds),
                                 encrypted_context=context))


@asynccontextmanager
async def locked_call(session: AsyncSession, call_id: str, *, starting: bool = False) -> AsyncIterator[VoiceSession]:
    async with session.begin():
        call = await session.get(VoiceSession, call_id, with_for_update=True, populate_existing=True)
        if call is not None and call.expires_at <= utcnow():
            await session.delete(call)
        elif call is not None and call.active != starting:
            yield call
            return
    # Commit expired-row removal before returning an error.
    if starting:
        raise HTTPException(409, "This call is unavailable.")
    raise HTTPException(410, "Call has ended.")


async def finish_turn(session: AsyncSession, call_id: str, turn_id: int, context: bytes) -> None:
    # An interruption, hangup or expiry on a different instance wins even when
    # this instance was unable to cancel its model request.
    async with session.begin():
        saved = await session.scalar(
            update(VoiceSession)
            .where(
                VoiceSession.id == call_id,
                VoiceSession.active.is_(True),
                VoiceSession.latest == turn_id,
                VoiceSession.expires_at > utcnow(),
            )
            .values(encrypted_context=context)
            .returning(VoiceSession.id)
        )
        if saved is None:
            await purge_expired(session)
    if saved is None:
        raise HTTPException(409, "Turn interrupted.")


async def end(session: AsyncSession, call_id: str) -> None:
    async with session.begin():
        await session.execute(delete(VoiceSession).where(VoiceSession.id == call_id))
