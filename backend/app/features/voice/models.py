from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class VoiceSession(Base):
    """Temporary reservation and conversation state shared by all API instances."""

    __tablename__ = "voice_sessions"

    id: Mapped[str] = mapped_column(String(39), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(index=True)
    active: Mapped[bool] = mapped_column(default=False)
    latest: Mapped[int] = mapped_column(default=0)
    encrypted_context: Mapped[bytes | None]
