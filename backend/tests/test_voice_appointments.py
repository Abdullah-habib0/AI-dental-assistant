"""Real scheduling, authentication, call storage and tool routing, with a scripted model."""

import jwt
import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import select

from app.agent import tools
from app.agent.graph import build_agent_graph
from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import SessionLocal
from app.features.scheduling import service as scheduling
from app.features.voice.models import VoiceSession
from app.features.voice import service
from tests.conftest import clinic_time, next_monday
from tests.test_agent import (
    ALI_PHONE, appointment_count, book_directly, calls, make_user, monday_at, scheduling_appointment, scripted,
)
from tests.test_voice import API, WEB, WORKER, voice  # noqa: F401


def prepare(hour=10):
    return calls("prepare_booking", service_slug="check-up-and-clean", dentist_slug="mei-tanaka",
                 start_time=monday_at(hour), full_name="Ali Khan", phone=ALI_PHONE)


def model(monkeypatch, *replies, urgent=False):
    async def classify(text):
        return "urgent" if urgent and text == "Yes" else "routine"

    graph = build_agent_graph(scripted(*replies), classify, tools.ALL_TOOLS, voice=True)
    monkeypatch.setattr(service, "get_voice_agent", lambda: graph)


async def dial(client, user=None):
    headers = WEB.copy()
    if user:
        headers["Authorization"] = "Bearer " + create_access_token(user.id)
    token = await client.post(API + "/token", headers=headers)
    assert token.status_code == 200
    claims = jwt.decode(token.json()["token"], settings.livekit_api_secret, algorithms=["HS256"])
    room = claims["video"]["room"]
    assert (await client.post(API + "/start", headers=WORKER, json={"call_id": room})).status_code == 200

    async def say(number, text, played=None):
        data = dict(call_id=room, turn_id=number, text=text, played_turn_id=played)
        result = await client.post(API + "/turn", headers=WORKER, json=data)
        assert result.status_code == 200
        assert "user_id" not in result.json() and "action" not in result.json()
        return result.json()["reply"]

    return say


REQUEST = "Book Monday at ten for Ali Khan, mobile 07700 900123."


@pytest.mark.parametrize("signed_in", [False, True])
async def test_voice_lifecycle(client, monkeypatch, signed_in):
    user = await make_user() if signed_in else None
    phone = None if user else ALI_PHONE
    model(monkeypatch,
          calls("find_available_times", service_slug="check-up-and-clean", first_day=next_monday().isoformat()),
          AIMessage("Ten is free."), prepare(),
          calls("find_my_appointments", phone=phone), AIMessage("You're booked for ten."),
          calls("prepare_reschedule", appointment_id=1, new_start_time=monday_at(14), phone=phone),
          calls("prepare_cancellation", appointment_id=1, phone=phone))
    say = await dial(client, user)
    assert "free" in await say(1, "Any check-ups on Monday?")
    summary = await say(2, REQUEST, 1)
    assert "Ali Khan" in summary and "10:00" in summary and "Shall I book" in summary
    assert await appointment_count() == 0
    booked = await say(3, "Yes, please.", 2)
    assert "booked" in booked and await say(3, "Yes, please.", 2) == booked
    assert await appointment_count() == 1
    async with SessionLocal() as session:
        assert len(await scheduling.get_my_upcoming_appointments(session, user, phone)) == 1
        assert len(await scheduling.get_my_upcoming_appointments(session, None, ALI_PHONE)) == int(not signed_in)
    assert "ten" in await say(4, "When is my appointment?", 3)
    assert "Shall I move" in await say(5, "Move it to two please.", 4)
    assert "moved" in await say(6, "Please move it.", 5)
    assert (await scheduling_appointment(1)).start_time == clinic_time(next_monday(), 14)
    assert "Shall I cancel" in await say(7, "Cancel my appointment.", 6)
    assert "cancelled" in await say(8, "Yes, cancel it.", 7)
    assert await appointment_count() == 0


@pytest.mark.parametrize("played,answer", [(None, "Yes"), (1, "Maybe"), (1, "No"), (1, "Yes, but later")])
async def test_model_cannot_force_confirmation(client, monkeypatch, played, answer):
    model(monkeypatch, prepare(), calls("confirm_action"))
    say = await dial(client)
    await say(1, REQUEST)
    assert "booked" not in await say(2, answer, played)
    assert await appointment_count() == 0


async def test_correction_replaces_summary(client, monkeypatch):
    model(monkeypatch, prepare(), prepare(11))
    say = await dial(client)
    await say(1, REQUEST)
    assert "11:00" in await say(2, "Yes, but make it eleven.", 1)
    assert await appointment_count() == 0
    await say(3, "I confirm.", 2)
    assert (await scheduling_appointment(1)).start_time == clinic_time(next_monday(), 11)


async def test_safety_overrides_spoken_confirmation(client, monkeypatch):
    model(monkeypatch, prepare(), urgent=True)
    say = await dial(client)
    await say(1, REQUEST)
    assert "urgent" in await say(2, "Yes", 1)
    assert await appointment_count() == 0


async def test_guest_must_supply_number_and_cannot_access_account(client, monkeypatch):
    await book_directly(monday_at(10), user=await make_user())
    model(monkeypatch, calls("find_my_appointments", phone=ALI_PHONE),
          calls("prepare_cancellation", appointment_id=1, phone=ALI_PHONE), AIMessage("No match."))
    say = await dial(client)
    assert "mobile" in await say(1, "When is my visit?")
    assert "No match" in await say(2, "zero double seven zero zero nine zero zero one two three", 1)
    assert await appointment_count() == 1


async def test_expired_login_does_not_start_guest_call(client):
    headers = dict(WEB, Authorization="Bearer bad")
    assert (await client.post(API + "/token", headers=headers)).status_code == 401


async def test_changed_visit_cannot_be_cancelled_by_old_yes(client, monkeypatch):
    await book_directly(monday_at(10))
    model(monkeypatch, calls("prepare_cancellation", appointment_id=1, phone=ALI_PHONE))
    say = await dial(client)
    await say(1, f"Cancel my visit. My number is {ALI_PHONE}")
    async with SessionLocal() as session:
        await scheduling.reschedule_appointment(session, 1, clinic_time(next_monday(), 11), phone=ALI_PHONE)
    assert "Nothing was changed" in await say(2, "Yes", 1)
    assert await appointment_count() == 1


async def test_taken_slot_and_retry_do_not_double_book(client, monkeypatch):
    model(monkeypatch, prepare())
    say = await dial(client)
    await say(1, REQUEST)
    await book_directly(monday_at(10))
    reply = await say(2, "Yes", 1)
    assert "Nothing was changed" in reply
    assert await say(2, "Yes", 1) == reply
    assert await appointment_count() == 1


async def test_confirmation_does_not_cross_calls_or_skipped_turns(client, monkeypatch):
    monkeypatch.setattr(settings, "voice_max_concurrent_calls", 2)
    model(monkeypatch, prepare(), calls("confirm_action"), calls("confirm_action"))
    a, b = await dial(client), await dial(client)
    await a(1, REQUEST)
    await b(1, "Yes", 1)
    await a(3, "Yes", 1)
    assert await appointment_count() == 0


async def test_late_confirmation_loses_to_newer_turn(client, monkeypatch):
    model(monkeypatch, prepare())
    say = await dial(client)
    await say(1, REQUEST)
    run = service.run_turn

    async def superseded(*args):
        result = await run(*args)
        async with SessionLocal.begin() as session:
            room = await session.scalar(select(VoiceSession))
            room.latest += 1
        return result

    monkeypatch.setattr(service, "run_turn", superseded)
    async with SessionLocal() as session:
        room_id = await session.scalar(select(VoiceSession.id))
    r = await client.post(API + "/turn", headers=WORKER,
                          json=dict(call_id=room_id, turn_id=2, text="Yes", played_turn_id=1))
    assert r.status_code == 409
    assert await appointment_count() == 0


async def test_model_cannot_claim_a_booking_without_writing(client, monkeypatch):
    model(monkeypatch, AIMessage("Your appointment is confirmed."))
    say = await dial(client)
    assert "haven't changed" in await say(1, REQUEST)
    assert await appointment_count() == 0


async def test_phone_only_never_books_invented_patient(client, monkeypatch):
    invented = prepare()
    invented.tool_calls[0]["args"].update(full_name="John Doe", email="johndoe@example.com")
    model(monkeypatch, invented, calls("confirm_action"))
    say = await dial(client)
    question = await say(1, f"Book Monday at ten. My number is {ALI_PHONE}.")
    assert "full name" in question and "email" in question
    assert "John Doe" not in question and "example.com" not in question
    assert "booked" not in await say(2, "Yes", 1)
    assert await appointment_count() == 0


async def test_invented_email_can_be_skipped(client, monkeypatch):
    invented = prepare()
    invented.tool_calls[0]["args"]["email"] = "johndoe@example.com"
    model(monkeypatch, invented, prepare())
    say = await dial(client)
    question = await say(1, REQUEST)
    assert "leave it blank" in question and "johndoe" not in question
    summary = await say(2, "No email, thanks.", 1)
    assert "Shall I book" in summary and "email" not in summary
    assert "booked" in await say(3, "Yes", 2)
    assert await appointment_count() == 1


async def test_voice_contact_details_across_turns(client, monkeypatch):
    booking = prepare()
    booking.tool_calls[0]["args"]["email"] = "ali@example.com"
    model(monkeypatch, prepare(), booking)
    say = await dial(client)
    assert "full name" in await say(1, f"Monday at ten. My number is {ALI_PHONE}.")
    summary = await say(2, "My name is Ali Khan. Email is ali at example dot com.", 1)
    assert "Ali Khan" in summary and "ali@example.com" in summary
    assert "booked" in await say(3, "Yes", 2)


async def test_stale_summary_is_not_identity_evidence(client, monkeypatch):
    from app.agent import voice_actions

    model(monkeypatch, prepare())
    say = await dial(client)
    # Simulate a summary already issued by a previous backend version.
    monkeypatch.setattr(voice_actions, "check_request", lambda response, *_: response)
    assert "Ali Khan" in await say(1, f"Book Monday at ten. My number is {ALI_PHONE}.")
    assert "full name" in await say(2, "Yes", 1)
    assert await appointment_count() == 0
