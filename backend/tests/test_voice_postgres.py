"""Optional cross-process test. Only a unique test schema receives writes."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.graph import TurnResult
from app.core.config import settings
from app.db.session import build_engine
from app.features.voice import repository, service
from app.features.voice.models import VoiceSession


def isolated_engine(schema):
    assert schema.startswith("voice_test_") and schema.isidentifier()
    db = build_engine(os.environ["TEST_POSTGRES_URL"])
    assert db.dialect.name == "postgresql"

    @event.listens_for(db.sync_engine, "begin")
    def use_test_schema(conn):
        conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")

    return db


async def other_process(schema, room):
    db = isolated_engine(schema)
    sessions = async_sessionmaker(db, expire_on_commit=False)

    async def answer(graph, history, message, user):
        assert not history
        return TurnResult("first answer", [], "routine")

    service.get_voice_agent = lambda: None
    service.run_turn = answer
    try:
        async with sessions() as session:
            assert (await service.start(session, room))["call_id"] == room
            reply = await service.turn(session, room, 1, "first question", None)
            assert reply["reply"] == "first answer"
    finally:
        await db.dispose()


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="requires TEST_POSTGRES_URL")
def test_process_handoff(monkeypatch):
    monkeypatch.setattr(settings, "voice_max_concurrent_calls", 1)
    monkeypatch.setattr(service, "get_voice_agent", lambda: None)

    async def answer(graph, history, message, user):
        assert [m.content for m in history] == ["first question", "first answer"]
        return TurnResult("second answer", [], "routine")

    monkeypatch.setattr(service, "run_turn", answer)
    asyncio.run(check_handoff(), loop_factory=asyncio.SelectorEventLoop)


async def check_handoff():
    schema = "voice_test_" + uuid4().hex
    db = isolated_engine(schema)
    sessions = async_sessionmaker(db, expire_on_commit=False)

    async def reserve():
        room = "dental-" + uuid4().hex
        async with sessions() as session:
            try:
                await repository.reserve(session, room, service.JOIN_SECONDS)
            except HTTPException as exc:
                assert exc.status_code == 429
                return None
        return room

    try:
        async with db.begin() as conn:
            await conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
            await conn.run_sync(VoiceSession.__table__.create)
        try:
            rooms = await asyncio.gather(reserve(), reserve())
            assert rooms.count(None) == 1
            room = next(r for r in rooms if r)
            # A separate interpreter must be able to start a reserved call.
            subprocess.run(
                [sys.executable, "-m", "tests.test_voice_postgres", schema, room],
                cwd=Path(__file__).resolve().parents[1], check=True, timeout=80,
            )
            async with sessions() as session:
                cached = await service.turn(session, room, 1, "first question", None)
                assert cached["reply"] == "first answer"
                reply = await service.turn(session, room, 2, "follow-up", 1)
                assert reply["reply"] == "second answer"
                await service.end(session, room)
                assert await session.get(VoiceSession, room) is None
        finally:
            async with db.begin() as conn:
                await conn.exec_driver_sql(f"DROP TABLE {schema}.voice_sessions")
                await conn.exec_driver_sql(f"DROP SCHEMA {schema}")
    finally:
        await db.dispose()


if __name__ == "__main__":
    asyncio.run(other_process(*sys.argv[1:]), loop_factory=asyncio.SelectorEventLoop)
