"""Optional PostgreSQL integration check. Everything runs in a rolled-back schema."""

import asyncio
import os
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.session import build_engine, engine as sqlite_engine
from app.features.auth import service as auth
from app.features.auth.schemas import RegisterRequest
from app.features.chat.models import Conversation, Message
from app.features.clinic.models import Faq
from app.features.scheduling import service as scheduling
from app.features.scheduling.models import Patient
from scripts.migrate_sqlite import copy_clinic
from tests.conftest import clinic_time, next_monday


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="requires TEST_POSTGRES_URL")
def test_postgres_migration_and_booking():
    asyncio.run(_check_postgres(), loop_factory=asyncio.SelectorEventLoop)


async def _check_postgres():
    db = build_engine(os.environ["TEST_POSTGRES_URL"])
    schema = "clinic_test_" + uuid4().hex
    try:
        async with db.connect() as conn:
            # DDL and data live in one outer transaction. Closing without a commit
            # rolls back the schema, even if a service commits its own savepoint.
            await conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
            await conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
            assert await conn.scalar(text("SELECT current_schema()")) == schema
            async with sqlite_engine.connect() as source:
                counts = await copy_clinic(source, conn)
                assert counts["services"] > 0
                with pytest.raises(ValueError, match="already contains"):
                    await copy_clinic(source, conn)

            sessions = async_sessionmaker(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            )
            async with sessions() as session:
                user, _, token = await auth.register(session, RegisterRequest(
                    email="demo@example.com", full_name="Demo", password="fictional-password",
                ))
                session.expunge(user)  # auth resolves the user in a separate request session
                assert await auth.refresh(session, token)
                await auth.logout(session, token)
                details = scheduling.PatientDetails("Demo", "07700 900123")
                args = ("check-up-and-clean", "mei-tanaka")
                start = clinic_time(next_monday(), 10)
                later = clinic_time(next_monday(), 11)
                guest = await scheduling.book_appointment(session, *args, start, details)
                guest_id = guest.id
                with pytest.raises(scheduling.SlotTaken):
                    await scheduling.book_appointment(session, *args, start, details, user)
                await scheduling.book_appointment(session, *args, later, details, user)
                await scheduling.cancel_appointment(session, guest_id, phone=details.phone)
                await scheduling.book_appointment(session, *args, start, details)
                async with session.begin():
                    patients = (await session.scalars(select(Patient))).all()
                    assert len(patients) == 2
                    assert {p.user_id for p in patients} == {user.id, None}
                    faq = Faq(category="Demo", question="New?", answer="Yes")
                    session.add(faq)
                    session.add(Conversation(id="demo", user_id=user.id, title="Demo"))
                    await session.flush()
                    assert faq.id > counts["faqs"]
                    session.add(Message(
                        conversation_id="demo", position=0, role="human",
                        content="Hi", payload={"text": "Hi"},
                    ))
                    await session.flush()
                    assert await session.scalar(select(Message.payload)) == {"text": "Hi"}
    finally:
        await db.dispose()
