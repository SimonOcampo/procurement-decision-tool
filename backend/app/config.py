from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _csv_values(value: str) -> list[str]:
    """Return a trimmed list from a comma-separated setting."""
    return [item.strip() for item in value.split(",") if item.strip()]


class Settings(BaseSettings):
    """Application settings loaded from environment variables and backend/.env."""

    database_url: str = "postgresql://postgres:postgres@localhost:5433/procurement_db"
    log_level: str = "INFO"
    frontend_origins: str = (
        "http://localhost:3000,"
        "http://localhost:5173,"
        "http://127.0.0.1:3000,"
        "http://127.0.0.1:5173"
    )
    email_from: str = "procurement-decision-tool@example.com"
    email_recipients: str = "procurement-team@example.com"
    weekly_summary_recipients: str = "stakeholders@example.com"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_use_tls: bool = False
    smtp_use_starttls: bool = True
    smtp_timeout_seconds: float = 10.0
    scheduler_timezone: str = "America/New_York"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.1-flash-lite-preview"
    gemini_timeout_seconds: float = 3.0
    gemini_message_timeout_seconds: float = 2.0
    pricing_provider: str = "dummyjson"
    serpapi_api_key: str | None = None
    pricing_lookup_timeout_seconds: float = 1.5
    pricing_cache_ttl_seconds: int = 3600

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        """Return configured frontend origins for CORS."""
        return _csv_values(self.frontend_origins)

    @property
    def submission_email_recipients(self) -> list[str]:
        """Return configured recipients for individual submission notifications."""
        return _csv_values(self.email_recipients)

    @property
    def summary_email_recipients(self) -> list[str]:
        """Return configured recipients for weekly summary notifications."""
        return _csv_values(self.weekly_summary_recipients)

    @property
    def active_gemini_api_key(self) -> str | None:
        """Return a usable Gemini API key, ignoring empty example values."""
        if self.gemini_api_key is None:
            return None

        key = self.gemini_api_key.strip()
        if not key or key == "your-gemini-api-key":
            return None

        return key

    @property
    def active_pricing_provider(self) -> str:
        """Return the configured pricing provider, falling back to DummyJSON."""
        provider = self.pricing_provider.strip().lower()
        if provider in {"dummyjson", "serpapi"}:
            return provider
        return "dummyjson"

    @property
    def active_serpapi_api_key(self) -> str | None:
        """Return a usable SerpApi API key, ignoring empty example values."""
        if self.serpapi_api_key is None:
            return None

        key = self.serpapi_api_key.strip()
        if not key or key == "your-serpapi-api-key":
            return None

        return key


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
