"""Environment-backed runtime settings."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEFAULT_INDIAN_WATCHLIST = [
    "^NSEI",
    "^BSESN",
    "RELIANCE.NS",
    "TCS.NS",
    "HDFCBANK.NS",
    "INFY.NS",
]


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_csv(value: str | None, fallback: list[str]) -> list[str]:
    if not value:
        return list(fallback)
    items = [item.strip().upper() for item in value.split(",") if item.strip()]
    return items or list(fallback)


@dataclass(frozen=True)
class Settings:
    app_host: str = field(default_factory=lambda: os.getenv("APP_HOST", "0.0.0.0"))
    app_port: int = field(
        default_factory=lambda: int(os.getenv("PORT") or os.getenv("APP_PORT", "8000"))
    )
    public_base_url: str = field(
        default_factory=lambda: os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    )
    db_path: Path = field(
        default_factory=lambda: Path(os.getenv("DB_PATH", str(BASE_DIR / "data" / "assistant.db")))
    )
    briefings_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("BRIEFINGS_DIR", str(BASE_DIR / "data" / "briefings"))
        )
    )
    assistant_name: str = field(
        default_factory=lambda: os.getenv("ASSISTANT_NAME", "Preet")
    )
    timezone: str = field(default_factory=lambda: os.getenv("TIMEZONE", "Asia/Kolkata"))
    default_language: str = field(default_factory=lambda: os.getenv("DEFAULT_LANGUAGE", "hi-IN"))
    briefing_voice: str = field(
        default_factory=lambda: os.getenv("BRIEFING_VOICE", "hi-IN-SwaraNeural")
    )
    briefing_rate: str = field(
        default_factory=lambda: os.getenv("BRIEFING_RATE", "-4%")
    )
    briefing_pitch: str = field(
        default_factory=lambda: os.getenv("BRIEFING_PITCH", "+2Hz")
    )
    twilio_say_voice: str = field(
        default_factory=lambda: os.getenv("TWILIO_SAY_VOICE", "Polly.Aditi")
    )
    webhook_secret: str = field(default_factory=lambda: os.getenv("WEBHOOK_SECRET", ""))
    twilio_account_sid: str = field(default_factory=lambda: os.getenv("TWILIO_ACCOUNT_SID", ""))
    twilio_auth_token: str = field(default_factory=lambda: os.getenv("TWILIO_AUTH_TOKEN", ""))
    twilio_phone_number: str = field(default_factory=lambda: os.getenv("TWILIO_PHONE_NUMBER", ""))
    user_phone_number: str = field(default_factory=lambda: os.getenv("USER_PHONE_NUMBER", ""))
    verify_twilio_signature: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("VERIFY_TWILIO_SIGNATURE"), False)
    )
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    default_watchlist: list[str] = field(
        default_factory=lambda: _parse_csv(os.getenv("DEFAULT_WATCHLIST"), DEFAULT_INDIAN_WATCHLIST)
    )


def get_settings() -> Settings:
    """Build a fresh Settings snapshot from current environment variables."""
    return Settings()
