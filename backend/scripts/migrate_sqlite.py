"""Copy clinic.db to an unused PostgreSQL database. Stop application writes first."""

import asyncio
import os
from contextlib import AsyncExitStack
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import Integer, inspect, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.db.init_db import Base
from app.db.session import build_engine
from app.features.voice.models import VoiceSession


async def copy_clinic(source: AsyncConnection, target: AsyncConnection) -> dict[str, int]:
    """Create and verify all tables in the caller's transaction. Never overwrite data."""
    if target.dialect.name != "postgresql":
        raise ValueError("The destination must be PostgreSQL")
    existing = await target.run_sync(lambda conn: inspect(conn).get_table_names())
    if set(existing).intersection(Base.metadata.tables):
        raise ValueError("Destination already contains clinic tables. No changes made.")

    await target.run_sync(Base.metadata.create_all, checkfirst=False)
    counts = {}
    for table in Base.metadata.sorted_tables:
        # Active calls belong to the running deployment. Older SQLite files
        # also predate this table entirely.
        if table is VoiceSession.__table__:
            continue
        query = select(table)
        rows = (await source.execute(query)).mappings().all()
        if rows:
            await target.execute(table.insert(), [dict(row) for row in rows])
            if isinstance(table.c.id.type, Integer):
                # Explicitly copied IDs don't advance PostgreSQL's serial sequences.
                await target.execute(
                    text("SELECT setval(pg_get_serial_sequence(:name, 'id'), :last_id)"),
                    {"name": table.name, "last_id": max(row.id for row in rows)},
                )
        copied = (await target.execute(query)).mappings().all()
        if {r.id: dict(r) for r in copied} != {r.id: dict(r) for r in rows}:
            raise RuntimeError(f"Verification failed for {table.name}")
        counts[table.name] = len(rows)
    return counts


async def migrate() -> None:
    url = os.getenv("NEON_DATABASE_URL") or dotenv_values(".env").get("NEON_DATABASE_URL")
    if not url or not Path("clinic.db").is_file():
        raise SystemExit("Run from backend with clinic.db and NEON_DATABASE_URL configured.")
    async with AsyncExitStack() as stack:
        source = create_async_engine("sqlite+aiosqlite:///file:clinic.db?mode=ro&uri=true")
        stack.push_async_callback(source.dispose)
        target = build_engine(url)
        stack.push_async_callback(target.dispose)
        reader = await stack.enter_async_context(source.connect())
        await reader.exec_driver_sql("BEGIN")  # one consistent snapshot of the original file
        async with target.begin() as writer:
            counts = await copy_clinic(reader, writer)
    print("Verified and committed", counts)


if __name__ == "__main__":
    asyncio.run(migrate(), loop_factory=asyncio.SelectorEventLoop)
