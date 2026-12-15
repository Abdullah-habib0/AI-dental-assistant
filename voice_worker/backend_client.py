"""Authenticated voice API. Only finalized utterances leave the speech pipeline."""

from urllib.parse import urlsplit

import httpx


def validate_backend(origin: str, secret: str, *, hosted: bool = False) -> None:
    url = urlsplit(origin)
    if not url.hostname or url.username is not None or url.query or url.fragment or url.path.strip("/"):
        raise ValueError("VOICE_API_URL must be the backend origin")
    local = url.hostname in {"localhost", "127.0.0.1", "::1"}
    if hosted and local:
        raise ValueError("The cloud worker needs a hosted backend")
    if url.scheme != "https" and not (url.scheme == "http" and local):
        raise ValueError("VOICE_API_URL requires HTTPS outside local development")
    if len(secret.strip()) < 32:
        raise ValueError("Set VOICE_SERVICE_SECRET on the worker and backend")


class Backend:
    def __init__(self, origin: str, secret: str, room: str):
        validate_backend(origin, secret)
        self.room = room
        self.client = httpx.AsyncClient(
            base_url=origin.rstrip("/") + "/api/v1/voice/",
            headers={"Authorization": f"Bearer {secret}"},
            timeout=httpx.Timeout(25, connect=5),
        )

    async def start(self) -> int:
        response = await self.client.post("start", json={"call_id": self.room}, timeout=8)
        response.raise_for_status()
        return min(180, response.json()["max_seconds"])

    async def turn(self, number: int, text: str, played: int | None) -> dict:
        response = await self.client.post("turn", json={
            "call_id": self.room, "turn_id": number, "text": text, "played_turn_id": played,
        })
        response.raise_for_status()
        data = response.json()
        if data["call_id"] != self.room or data["turn_id"] != number or not data["reply"].strip():
            raise ValueError("Unexpected voice response")
        return data

    async def close(self, started: bool):
        try:
            if started:
                await self.client.post("end", json={"call_id": self.room}, timeout=3)
        finally:
            await self.client.aclose()
