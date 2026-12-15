"""Named LiveKit Cloud worker. Run from the voice_worker directory."""

import asyncio
import logging
import os
from contextlib import suppress

import httpx
from dotenv import load_dotenv
from livekit.agents import AgentServer, AgentSession, AutoSubscribe, JobContext, JobRequest, inference, room_io
from livekit.plugins import silero

from agent import GREETING, Receptionist
from backend_client import Backend, validate_backend

load_dotenv(".env")
logger = logging.getLogger(__name__)
# Keep the first caller out of the cold-start path, including Windows DLL loading.
server = AgentServer(num_idle_processes=1, initialize_process_timeout=60)


def create_session() -> AgentSession:
    return AgentSession(
        vad=silero.VAD.load(),
        turn_handling={
            "turn_detection": inference.TurnDetector(version="v1-mini"),
            "preemptive_generation": {"enabled": False},
            "interruption": {"enabled": True, "mode": "vad", "resume_false_interruption": False},
        },
        stt=inference.STT(model=os.getenv("VOICE_STT_MODEL", "deepgram/nova-3"), language="en"),
        tts=inference.TTS(
            model=os.getenv("VOICE_TTS_MODEL", "cartesia/sonic-3"),
            voice=os.getenv("VOICE_TTS_VOICE", "3d5ce2fb-e56c-42f0-9ed9-4662484063b4"),
        ),
        user_away_timeout=40,
    )


def dispatch_name() -> str:
    # A staged deployment must not compete for calls with the local worker.
    try:
        validate_backend(
            os.getenv("VOICE_API_URL", ""), os.getenv("VOICE_SERVICE_SECRET", ""),
            hosted=os.getenv("VOICE_HOSTED") == "1",
        )
    except ValueError as exc:
        logger.warning("Voice worker in standby. %s", exc)
        return "dental-receptionist-standby"
    return "dental-receptionist"


AGENT_NAME = dispatch_name()


async def handle_request(request: JobRequest) -> None:
    if AGENT_NAME == "dental-receptionist-standby":
        await request.reject(terminate=False)
        return
    await request.accept()


@server.rtc_session(agent_name=AGENT_NAME, on_request=handle_request)
async def entrypoint(ctx: JobContext):
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    backend = Backend(os.environ["VOICE_API_URL"], os.environ["VOICE_SERVICE_SECRET"], ctx.room.name)
    started = False
    session = None

    async def notify(state: str):
        await ctx.room.local_participant.publish_data(state.encode(), topic="dental.state", reliable=True)

    agent = Receptionist(backend, notify)
    try:
        participant = await asyncio.wait_for(ctx.wait_for_participant(), timeout=20)
        duration = await backend.start()
        started = True
        async with asyncio.timeout(duration):
            session = create_session()
            session.on("user_state_changed", agent.user_state)
            session.on("error", agent.provider_error)
            session.on("close", lambda event: agent.stop())
            @ctx.room.on("participant_disconnected")
            def disconnected(remote):
                if remote.identity == participant.identity:
                    agent.stop()

            await session.start(
                room=ctx.room, agent=agent, record=False,
                room_options=room_io.RoomOptions(
                    participant_identity=participant.identity, text_input=False, text_output=False,
                ),
            )
            session.say(GREETING, allow_interruptions=True)
            await agent.finished.wait()
    except TimeoutError:
        agent.stop("ended")
    except httpx.HTTPStatusError as exc:
        agent.stop("quota" if exc.response.status_code == 429 else "error")
    except Exception as exc:
        logger.warning("Voice session failed (%s)", type(exc).__name__)
        agent.stop("error")
    finally:
        agent.stop()
        if ctx.room.isconnected():
            with suppress(Exception):
                await asyncio.wait_for(notify(agent.reason), timeout=1)
        if session:
            with suppress(Exception):
                await asyncio.wait_for(session.aclose(), timeout=4)
            logger.info("Voice usage %s", session.usage.model_usage)
        with suppress(httpx.HTTPError):
            await backend.close(started)
        if started:
            with suppress(Exception):
                await ctx.delete_room()
        ctx.shutdown()
