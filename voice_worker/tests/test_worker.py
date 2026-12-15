import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import httpx
from livekit.agents import llm

from agent import Receptionist
from backend_client import Backend
from main import create_session, dispatch_name, entrypoint, handle_request


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.backend = AsyncMock()
        self.session = MagicMock()
        self.speech = SimpleNamespace(interrupted=False, wait_for_playout=AsyncMock())
        self.session.say.return_value = self.speech
        self.notify = AsyncMock()
        self.agent = Receptionist(self.backend, self.notify)
        self.agent._activity = SimpleNamespace(session=self.session)

    async def submit(self, text):
        message = llm.ChatMessage(role="user", content=[text])
        await self.agent.on_user_turn_completed(llm.ChatContext.empty(), message)
        return self.agent.pending

    async def test_empty_transcript(self):
        self.assertIsNone(await self.submit("  "))
        self.backend.turn.assert_not_called()

    async def test_only_complete_playback_acknowledged(self):
        self.backend.turn.return_value = {"reply": "**Hello**", "end_call": False}
        await (await self.submit("hello"))
        self.session.say.assert_called_once_with("Hello", audio=ANY, allow_interruptions=True)
        self.speech.interrupted = True
        await (await self.submit("second"))
        self.backend.turn.assert_awaited_with(2, "second", 1)
        self.assertEqual(self.agent.played, 1)

    async def test_interrupt_during_generation_discards_stale_reply(self):
        ready = asyncio.Event()

        async def slow(*args):
            ready.set()
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                return {"reply": "stale", "end_call": False}

        self.backend.turn.side_effect = slow
        task = await self.submit("first")
        await asyncio.wait_for(ready.wait(), 2)
        self.agent.user_state(SimpleNamespace(new_state="speaking"))
        await task
        self.session.interrupt.assert_called_once()
        self.session.say.assert_not_called()

    async def test_limit_and_silence_end_call(self):
        response = httpx.Response(429, request=httpx.Request("POST", "https://example.invalid"))
        self.backend.turn.side_effect = httpx.HTTPStatusError(
            "limit", request=response.request, response=response,
        )
        await (await self.submit("hello"))
        self.assertEqual(self.agent.reason, "quota")
        self.assertTrue(self.agent.finished.is_set())
        self.agent.user_state(SimpleNamespace(new_state="away"))
        self.assertEqual(self.agent.reason, "quota")

    async def test_goodbye_ends_after_playback(self):
        self.backend.turn.return_value = {"reply": "Goodbye.", "end_call": True}
        await (await self.submit("goodbye"))
        self.speech.wait_for_playout.assert_awaited_once()
        self.assertTrue(self.agent.finished.is_set())

    async def test_remote_backend_requires_https(self):
        with self.assertRaises(ValueError):
            Backend("http://example.invalid", "a" * 40, "room")

    @patch.dict(os.environ, VOICE_HOSTED="1", VOICE_API_URL="", VOICE_SERVICE_SECRET="")
    async def test_standby_rejects_before_connecting(self):
        request = AsyncMock()
        with patch("main.AGENT_NAME", dispatch_name()):
            await handle_request(request)
        request.reject.assert_awaited_once_with(terminate=False)
        request.accept.assert_not_awaited()

    @patch.dict(os.environ, VOICE_HOSTED="1", VOICE_API_URL="https://example.invalid", VOICE_SERVICE_SECRET="")
    async def test_hosted_dispatch_requires_https_and_secret(self):
        self.assertEqual(dispatch_name(), "dental-receptionist-standby")
        os.environ["VOICE_SERVICE_SECRET"] = "w" * 40
        request = AsyncMock()
        with patch("main.AGENT_NAME", dispatch_name()):
            self.assertEqual(dispatch_name(), "dental-receptionist")
            await handle_request(request)
        request.accept.assert_awaited_once()
        for url in ("http://example.invalid", "http://127.0.0.1:8000", "https://localhost"):
            os.environ["VOICE_API_URL"] = url
            self.assertEqual(dispatch_name(), "dental-receptionist-standby")
        os.environ.update(VOICE_HOSTED="0", VOICE_API_URL="http://127.0.0.1:8000")
        self.assertEqual(dispatch_name(), "dental-receptionist")

    @patch.dict(os.environ, VOICE_API_URL="https://example.invalid", VOICE_SERVICE_SECRET="w" * 40)
    @patch("main.Backend")
    @patch("main.create_session")
    async def test_disconnect_releases_call_and_deletes_room(self, create, backend):
        ctx = MagicMock()
        ctx.connect = AsyncMock()
        ctx.delete_room = AsyncMock()
        ctx.room.local_participant.publish_data = AsyncMock()
        participant = SimpleNamespace(identity="test-caller")
        ctx.wait_for_participant = AsyncMock(return_value=participant)
        backend.return_value.start = AsyncMock(return_value=180)
        backend.return_value.close = AsyncMock()
        session = create.return_value
        session.start = AsyncMock()
        session.aclose = AsyncMock()
        callbacks = {}

        def register(name):
            def save(callback):
                callbacks[name] = callback
                return callback
            return save

        ctx.room.on.side_effect = register
        session.say.side_effect = lambda *args, **kwargs: callbacks["participant_disconnected"](participant)
        await asyncio.wait_for(entrypoint(ctx), 2)
        options = session.start.call_args.kwargs
        self.assertFalse(options["record"])
        self.assertFalse(options["room_options"].text_input)
        self.assertFalse(options["room_options"].text_output)
        self.assertEqual(options["room_options"].participant_identity, "test-caller")
        session.aclose.assert_awaited_once()
        backend.return_value.close.assert_awaited_once_with(True)
        ctx.delete_room.assert_awaited_once()
        ctx.shutdown.assert_called_once()

    @patch.dict(os.environ, LIVEKIT_API_KEY="test", LIVEKIT_API_SECRET="s" * 40,
                LIVEKIT_URL="wss://example.invalid")
    async def test_installed_sdk_configuration(self):
        session = create_session()
        self.assertEqual(session.options.turn_handling["turn_detection"].model, "turn-detector-v1-mini")
        self.assertFalse(session.options.preemptive_generation["enabled"])
        await session.aclose()
