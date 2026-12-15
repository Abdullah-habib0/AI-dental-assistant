import io
import os
import unittest
import wave
from unittest.mock import AsyncMock, patch

import httpx

from agent import Receptionist
from speech_http import RATE, RECEPTIONIST, pcm


class AudioTests(unittest.IsolatedAsyncioTestCase):
    @patch.dict(os.environ, CARTESIA_API_KEY="test", VOICE_TTS_VOICE=RECEPTIONIST)
    async def test_one_post_and_exact_pcm(self):
        audio = io.BytesIO()
        samples = b"\x01\x00" * 907
        with wave.open(audio, "wb") as wav:
            wav.setparams((1, 2, RATE, 0, "NONE", ""))
            wav.writeframes(samples)
        response = httpx.Response(200, content=audio.getvalue(), request=httpx.Request("POST", "https://test"))
        with patch.object(httpx.AsyncClient, "post", AsyncMock(return_value=response)) as post:
            agent = Receptionist(AsyncMock(), AsyncMock())
            frames = [frame async for frame in agent.audio("Welcome")]
        post.assert_awaited_once()
        self.assertEqual(post.call_args.args, ("https://api.cartesia.ai/tts/bytes",))
        self.assertEqual(post.call_args.kwargs["json"], {
            "model_id": "sonic-3.6", "voice": RECEPTIONIST, "transcript": "Welcome",
            "generation_config": {"speed": 1, "volume": 1},
            "output_format": {"encoding": "pcm_s16le", "container": "wav", "sample_rate": RATE},
        })
        self.assertEqual([f.samples_per_channel for f in frames], [882, 25])
        self.assertEqual(b"".join(bytes(f.data) for f in frames), samples)

    async def test_quota_stops_playback(self):
        response = httpx.Response(429, request=httpx.Request("POST", "https://test"))
        with patch.dict(os.environ, CARTESIA_API_KEY="test"), patch.object(
            httpx.AsyncClient, "post", AsyncMock(return_value=response)
        ):
            agent = Receptionist(AsyncMock(), AsyncMock())
            self.assertEqual([frame async for frame in agent.audio("Hello")], [])
            self.assertEqual(agent.reason, "quota")

    def test_invalid_audio(self):
        with self.assertRaises(wave.Error):
            pcm(b"invalid audio")
