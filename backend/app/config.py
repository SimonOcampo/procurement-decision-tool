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


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
