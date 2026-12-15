import hmac

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limiting import RateLimit
from app.db.session import get_session
from app.features.auth.dependencies import OptionalUser
from app.features.voice import service

token_limit = RateLimit(3, 60)


def available() -> None:
    if not (
        settings.voice_enabled and settings.groq_api_key and settings.frontend_secret
        and settings.livekit_url.startswith("wss://") and settings.livekit_api_key
        and settings.livekit_api_secret and settings.livekit_api_secret.isascii()
        and settings.livekit_api_secret.strip("*") and len(settings.voice_service_secret) >= 32
        and settings.voice_service_secret != settings.frontend_secret
    ):
        raise HTTPException(503, "Voice is unavailable. Please use text chat.")


def worker(request: Request) -> None:
    actual = request.headers.get("authorization", "").encode()
    expected = f"Bearer {settings.voice_service_secret}".encode()
    if not hmac.compare_digest(actual, expected):
        raise HTTPException(401, "Worker authentication required.")


router = APIRouter(prefix="/voice", tags=["voice"], dependencies=[Depends(available)])


class CallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    call_id: str = Field(pattern=r"^dental-[0-9a-f]{32}$")


class TurnRequest(CallRequest):
    turn_id: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=2000)
    played_turn_id: int | None = Field(default=None, gt=0)


@router.post("/token", dependencies=[Depends(token_limit)])
async def token(request: Request, response: Response, user: OptionalUser, session: AsyncSession = Depends(get_session)):
    sent = request.headers.get("x-frontend-secret", "").encode()
    if not hmac.compare_digest(sent, (settings.frontend_secret or "").encode()):
        raise HTTPException(401, "Website authentication required.")
    if "authorization" in request.headers and user is None:
        raise HTTPException(401, "Sign in again before starting a call.")
    response.headers["Cache-Control"] = "no-store"
    return await service.browser_token(session, user)


@router.post("/start", dependencies=[Depends(worker)])
async def start(data: CallRequest, session: AsyncSession = Depends(get_session)):
    return await service.start(session, data.call_id)


@router.post("/turn", dependencies=[Depends(worker)])
async def turn(data: TurnRequest, session: AsyncSession = Depends(get_session)):
    return await service.turn(session, data.call_id, data.turn_id, data.text, data.played_turn_id)


@router.post("/end", dependencies=[Depends(worker)], status_code=204)
async def end(data: CallRequest, session: AsyncSession = Depends(get_session)):
    await service.end(session, data.call_id)
