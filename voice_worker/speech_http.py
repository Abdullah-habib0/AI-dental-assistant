"""One Cartesia HTTP request per utterance. Run directly to save a sample WAV."""

import argparse
import asyncio
import io
import os
import wave
from pathlib import Path

import httpx
from dotenv import load_dotenv

RECEPTIONIST = "ef191366-f52f-447a-a398-ed8c0f2943a1"
PATIENT = "e39b9fc0-23f5-4616-962a-da99c8ccb1dc"
RATE = 44100


async def synthesize(text: str, voice: str) -> bytes:
    key = os.environ["CARTESIA_API_KEY"].strip()
    if not key or not text.strip():
        raise ValueError("Cartesia requires an API key and speech text")
    async with httpx.AsyncClient(timeout=httpx.Timeout(25, connect=5)) as client:
        response = await client.post(
            "https://api.cartesia.ai/tts/bytes",
            headers={"Authorization": f"Bearer {key}", "Cartesia-Version": "2026-08-14"},
            json={
                "model_id": "sonic-3.6",
                "transcript": text,
                "voice": voice,
                "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": RATE},
                "generation_config": {"speed": 1, "volume": 1},
            },
        )
        response.raise_for_status()
        return response.content


def pcm(data: bytes) -> bytes:
    with wave.open(io.BytesIO(data)) as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
            raise ValueError("Unexpected Cartesia audio format")
        samples = wav.readframes(wav.getnframes())
        if not samples or len(samples) % 2:
            raise ValueError("Invalid Cartesia audio")
        return samples


if __name__ == "__main__":
    load_dotenv(Path(__file__).with_name(".env"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["patient", "receptionist"])
    parser.add_argument("text")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    voice_id = PATIENT if args.role == "patient" else RECEPTIONIST
    data = asyncio.run(synthesize(args.text, voice_id))
    pcm(data)
    args.output.write_bytes(data)
