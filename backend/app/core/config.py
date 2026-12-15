from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All app settings. Values can be overridden in a .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./clinic.db"

    # Websites allowed to call this API from a browser. Add the deployed frontend's
    # address here (in .env as a JSON list: CORS_ORIGINS=["https://my-site.vercel.app"]).
    cors_origins: list[str] = ["http://localhost:3000"]

    # Shared with the website's server, so the backend can trust the visitor address it
    # passes on (see core/rate_limiting.py). Set the same value in both .env files. Left
    # empty, every visitor coming through the website shares one rate limit.
    frontend_secret: str | None = None

    voice_enabled: bool = False
    voice_service_secret: str = ""
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    voice_max_duration_seconds: int = Field(180, ge=1, le=180)
    voice_max_concurrent_calls: int = Field(1, ge=1, le=10)
    voice_emergency_reply: str = (
        "This could be a medical emergency. Please call your local emergency services immediately."
    )

    # No default on purpose. If this is missing from .env the app refuses to start,
    # which is far better than quietly signing tokens with a key everyone can guess.
    secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 7

    # AI agent, via Groq. The key is optional so the app and tests run without it; only
    # the chat needs it, and it says so clearly if it's missing.
    groq_api_key: str | None = None
    llm_model: str = "openai/gpt-oss-120b"
    safety_model: str = "openai/gpt-oss-20b"  # smaller and faster; it only sorts messages
    agent_max_steps: int = 8  # tool calls allowed for one message, so a confused model can't loop forever

    # The hosted collection supports all three search modes. OpenRouter is an
    # explicit rollback option and the baseline for the retrieval benchmark.
    knowledge_search: Literal["e5", "bm25", "hybrid", "openrouter"] = "hybrid"
    openrouter_api_key: str | None = Field(default=None, repr=False)
    embedding_model: str = "nvidia/nemotron-3.5-embed-1b:free"
    knowledge_dir: str = "./data/knowledge"
    qdrant_url: str | None = None
    qdrant_api_key: str | None = Field(default=None, repr=False)
    qdrant_path: str = "./qdrant_data"
    knowledge_collection: str = "clinic_knowledge_e5_bm25"
    openrouter_collection: str = "clinic_knowledge_nemotron"
    knowledge_max_chunk_tokens: int = Field(400, ge=40, le=400)
    # Cosine, BM25 and rank-fusion scores are on different scales.
    knowledge_min_score: float | None = None

    clinic_name: str = "Bright Smile Dental"
    clinic_phone: str = "+44 20 7946 0123"
    clinic_email: str = "hello@brightsmile.example"
    clinic_address: str = "12 High Street, London W1A 1AA"
    clinic_timezone: str = "Europe/London"
    currency_symbol: str = "£"

    # Opening hours, in clinic local time.
    opening_hour: int = 9
    closing_hour: int = 17
    open_weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)  # Monday=0 ... Sunday=6
    slot_minutes: int = 30


settings = Settings()
