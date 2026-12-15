import asyncio
import time
from datetime import timedelta

import jwt
import pytest
from langchain_core.messages import AIMessage

from app.agent import llm
from app.agent.graph import TurnResult, build_agent_graph, run_turn
from app.agent.tools import ALL_TOOLS, search_clinic_documents
from app.agent.voice_prompts import UNAVAILABLE
from app.core.config import settings
from app.core.time import utcnow
from app.db.session import SessionLocal
from app.features.voice import routes, service
from app.features.voice.models import VoiceSession
from tests.test_agent import FakeModel, scripted

API = "/api/v1/voice"
WEB = {"X-Frontend-Secret": "website-test-secret"}
WORKER = {"Authorization": "Bearer " + "w" * 40}


@pytest.fixture(autouse=True)
def voice(monkeypatch):
    monkeypatch.setattr(settings, "voice_enabled", True)
    monkeypatch.setattr(settings, "frontend_secret", WEB["X-Frontend-Secret"])
    monkeypatch.setattr(settings, "voice_service_secret", "w" * 40)
    monkeypatch.setattr(settings, "livekit_url", "wss://example.invalid")
    monkeypatch.setattr(settings, "livekit_api_key", "test")
    monkeypatch.setattr(settings, "livekit_api_secret", "s" * 40)
    monkeypatch.setattr(settings, "groq_api_key", "test")
    routes.token_limit.reset()
    yield
    llm.get_voice_agent.cache_clear()


@pytest.mark.parametrize("key,value", [("voice_enabled", False), ("livekit_api_key", ""),
                                       ("livekit_api_secret", "•" * 32), ("livekit_api_secret", "*" * 32),
                                       ("voice_service_secret", ""), ("groq_api_key", None)])
async def test_voice_unavailable_keeps_public_api_working(client, monkeypatch, key, value):
    monkeypatch.setattr(settings, key, value)
    assert (await client.post(API + "/token", headers=WEB)).status_code == 503
    assert (await client.get("/api/v1/services")).status_code == 200


async def join(client):
    response = await client.post(API + "/token", headers=WEB)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    claims = jwt.decode(response.json()["token"], settings.livekit_api_secret, algorithms=["HS256"])
    assert 0 < claims["exp"] - time.time() <= 60
    assert claims["video"]["canPublishSources"] == ["microphone"]
    assert not claims["video"]["canPublishData"]
    assert claims["roomConfig"]["agents"][0]["agentName"] == "dental-receptionist"
    call = {"call_id": claims["video"]["room"]}
    assert (await client.post(API + "/start", headers=WORKER, json=call)).status_code == 200
    return call


async def test_worker_authentication_and_cleanup(client):
    assert (await client.post(API + "/token")).status_code == 401
    call = await join(client)
    assert (await client.post(API + "/token", headers=WEB)).status_code == 429
    for path in ("/start", "/turn", "/end"):
        assert (await client.post(API + path, headers=WEB, json=call)).status_code == 401
    assert (await client.post(API + "/start", headers=WORKER, json=call)).status_code == 409
    for _ in range(2):
        assert (await client.post(API + "/end", headers=WORKER, json=call)).status_code == 204
    async with SessionLocal() as session:
        assert await session.get(VoiceSession, call["call_id"]) is None


async def test_abandoned_call_expires_and_releases_capacity(client, monkeypatch):
    monkeypatch.setattr(settings, "voice_max_duration_seconds", 1)
    call = await join(client)
    await asyncio.sleep(1.1)
    late = dict(call, turn_id=1, text="late")
    assert (await client.post(API + "/turn", headers=WORKER, json=late)).status_code == 410
    async with SessionLocal() as session:
        assert await session.get(VoiceSession, call["call_id"]) is None
    assert (await join(client)) != call


async def test_voice_token_rate_limited_even_after_disconnect(client):
    for _ in range(3):
        call = await join(client)
        assert (await client.post(API + "/end", headers=WORKER, json=call)).status_code == 204
    assert (await client.post(API + "/token", headers=WEB)).status_code == 429


async def test_concurrent_reservations_and_starts(client):
    requests = [client.post(API + "/token", headers=WEB) for _ in range(2)]
    winner, busy = sorted(await asyncio.gather(*requests), key=lambda r: r.status_code)
    assert (winner.status_code, busy.status_code) == (200, 429)
    claims = jwt.decode(winner.json()["token"], settings.livekit_api_secret, algorithms=["HS256"])
    call = {"call_id": claims["video"]["room"]}
    starts = [client.post(API + "/start", headers=WORKER, json=call) for _ in range(2)]
    assert sorted(r.status_code for r in await asyncio.gather(*starts)) == [200, 409]


async def test_expired_reservation_is_replaced(client):
    token = (await client.post(API + "/token", headers=WEB)).json()["token"]
    room = jwt.decode(token, settings.livekit_api_secret, algorithms=["HS256"])["video"]["room"]
    async with SessionLocal.begin() as session:
        reservation = await session.get(VoiceSession, room)
        reservation.expires_at = utcnow() - timedelta(seconds=1)
    await join(client)
    async with SessionLocal() as session:
        assert await session.get(VoiceSession, room) is None
    late = await client.post(API + "/start", headers=WORKER, json={"call_id": room})
    assert late.status_code == 409


async def test_context_is_encrypted_and_bounded(client, monkeypatch):
    async def answer(graph, history, message, user):
        return TurnResult("private response", [], "routine")

    monkeypatch.setattr(service, "get_voice_agent", lambda: None)
    monkeypatch.setattr(service, "run_turn", answer)
    call = await join(client)
    for n in range(1, service.CONTEXT_TURNS + 2):
        data = dict(call, turn_id=n, text=f"private question {n}", played_turn_id=n - 1 or None)
        assert (await client.post(API + "/turn", headers=WORKER, json=data)).status_code == 200
    async with SessionLocal() as session:
        row = await session.get(VoiceSession, call["call_id"])
        assert b"private" not in row.encrypted_context
        context = service.Context.open(service._cipher(row.id), row.encrypted_context)
        assert len(context.turns) == service.CONTEXT_TURNS
        assert context.turns[0] == ["private question 2", "private response"]
    monkeypatch.setattr(settings, "secret_key", "wrong-deployment-key")
    assert (await client.post(API + "/turn", headers=WORKER, json=data)).status_code == 410


async def test_deduplication_interruptions_and_isolation(client, monkeypatch):
    monkeypatch.setattr(settings, "voice_max_concurrent_calls", 2)
    seen = []

    async def answer(graph, history, message, user):
        seen.append([m.content for m in history])
        return TurnResult("answer " + message, [], "routine")

    monkeypatch.setattr(service, "get_voice_agent", lambda: None)
    monkeypatch.setattr(service, "run_turn", answer)
    a, b = await join(client), await join(client)

    async def send(call, number, text, played=None):
        data = dict(call, turn_id=number, text=text, played_turn_id=played)
        return await client.post(API + "/turn", headers=WORKER, json=data)

    assert (await send(a, 1, "   ")).status_code == 422
    assert (await send(a, 1, "one")).json()["reply"] == "answer one"
    assert (await send(a, 1, "one")).status_code == 200
    assert (await send(a, 1, "different")).status_code == 409
    await send(a, 2, "two")
    await send(b, 1, "hello")
    assert (await send(a, 3, "goodbye", 2)).json()["end_call"]
    assert seen == [[], ["one"], [], ["one", "two", "answer two"]]
    assert (await client.post(API + "/end", headers=WORKER, json=a)).status_code == 204
    assert (await send(a, 4, "late")).status_code == 410


async def test_new_speech_supersedes_slow_answer(client, monkeypatch):
    started = asyncio.Event()

    async def answer(graph, history, message, user):
        if message == "slow":
            started.set()
            await asyncio.sleep(10)
        return TurnResult(message, [], "routine")

    monkeypatch.setattr(service, "run_turn", answer)
    monkeypatch.setattr(service, "get_voice_agent", lambda: None)
    call = await join(client)
    slow = asyncio.create_task(client.post(API + "/turn", headers=WORKER, json=dict(call, turn_id=1, text="slow")))
    await asyncio.wait_for(started.wait(), 2)
    fast = await client.post(API + "/turn", headers=WORKER, json=dict(call, turn_id=2, text="fast"))
    assert fast.json()["reply"] == "fast"
    assert (await slow).status_code == 409


@pytest.mark.parametrize("action", ["hangup", "new_turn"])
async def test_other_instance_invalidates_pending_reply(action, client, monkeypatch):
    started, release = asyncio.Event(), asyncio.Event()

    async def answer(graph, history, message, user):
        if message == "slow":
            started.set()
            await release.wait()
        return TurnResult(message, [], "routine")

    # Simulate another instance that cannot cancel this process's task.
    monkeypatch.setattr(service, "_cancel_local", lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "get_voice_agent", lambda: None)
    monkeypatch.setattr(service, "run_turn", answer)
    call = await join(client)
    first = dict(call, turn_id=1, text="slow")
    second = dict(call, turn_id=2, text="second")
    slow = asyncio.create_task(client.post(API + "/turn", headers=WORKER, json=first))
    await asyncio.wait_for(started.wait(), 2)
    try:
        assert (await client.post(API + "/turn", headers=WORKER, json=first)).status_code == 409
        if action == "hangup":
            assert (await client.post(API + "/end", headers=WORKER, json=call)).status_code == 204
        else:
            assert (await client.post(API + "/turn", headers=WORKER, json=second)).status_code == 200
    finally:
        release.set()
    assert (await slow).status_code == 409
    followup = await client.post(API + "/turn", headers=WORKER, json=second)
    if action == "hangup":
        assert followup.status_code == 410
    else:
        assert followup.json()["reply"] == "second"


@pytest.mark.parametrize("level", ["emergency", "urgent", "unavailable"])
async def test_safety_before_voice_model(level):
    async def classify(text):
        if level == "unavailable":
            raise RuntimeError("offline")
        return level

    graph = build_agent_graph(scripted(), classify, [search_clinic_documents], voice=True)
    result = await run_turn(graph, [], "test", None)
    assert result.urgency == level
    assert "local" in result.reply
    if level == "unavailable":
        assert result.reply == UNAVAILABLE


async def test_voice_graph_can_prepare_but_cannot_bypass_spoken_confirmation(monkeypatch):
    bound = []

    class Spy(FakeModel):
        def bind_tools(self, tools, **kwargs):
            bound.extend(tool.name for tool in tools)
            return self

        async def _agenerate(self, messages, **kwargs):
            assert "fictional dental clinic" in messages[0].content
            assert "299.00" in messages[0].content
            assert "prepare_booking" in messages[0].content
            return await super()._agenerate(messages, **kwargs)

    async def routine(text):
        return "routine"

    monkeypatch.setattr(llm, "make_classifier", lambda model: routine)
    monkeypatch.setattr(llm, "make_chat_model", lambda name: Spy(messages=iter([AIMessage("Hello")])))
    result = await run_turn(llm.get_voice_agent(), [], "hi", None)
    assert set(bound) == {tool.name for tool in ALL_TOOLS} - {"confirm_action"}
    assert result.reply == "Hello"
