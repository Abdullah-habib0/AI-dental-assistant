"""Run from backend with python -m scripts.migrate_voice_sessions."""

import asyncio

from app.db.session import engine
from app.features.voice.models import VoiceSession


async def migrate() -> None:
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda db: VoiceSession.__table__.create(db, checkfirst=True))
            # Verify existing tables too, without reading any conversation data.
            await conn.execute(VoiceSession.__table__.select().limit(0))
        print("voice_sessions ready on", engine.dialect.name)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(migrate(), loop_factory=asyncio.SelectorEventLoop)
