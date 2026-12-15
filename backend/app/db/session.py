from collections.abc import AsyncGenerator

from sqlalchemy import event, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings


def _configure_sqlite(dbapi_connection, _record) -> None:
    """Runs once every time a new connection to the database file is opened."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")  # readers don't block the writer
    cursor.execute("PRAGMA busy_timeout=5000")  # wait 5s for a lock instead of failing
    cursor.execute("PRAGMA foreign_keys=ON")  # SQLite ignores foreign keys unless asked
    cursor.close()

    # Stop the driver opening transactions by itself, so we can open them ourselves below.
    dbapi_connection.isolation_level = None


def _begin_immediate(conn) -> None:
    """Take the write lock at the START of a transaction, not halfway through.

    This is what stops two people booking the same slot at the same moment.
    """
    conn.exec_driver_sql("BEGIN IMMEDIATE")


def build_engine(database_url: str) -> AsyncEngine:
    url = make_url(database_url)
    if url.get_backend_name() in {"postgres", "postgresql"}:
        # Psycopg accepts Neon's sslmode and channel_binding parameters directly.
        return create_async_engine(
            url.set(drivername="postgresql+psycopg"),
            pool_pre_ping=True,
            hide_parameters=True,
        )
    if url.get_backend_name() != "sqlite":
        raise ValueError("DATABASE_URL must point to PostgreSQL or SQLite")
    db = create_async_engine(url.set(drivername="sqlite+aiosqlite"))
    event.listen(db.sync_engine, "connect", _configure_sqlite)
    event.listen(db.sync_engine, "begin", _begin_immediate)
    return db


engine = build_engine(settings.database_url)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Gives each request its own session, and closes it afterwards."""
    async with SessionLocal() as session:
        yield session
