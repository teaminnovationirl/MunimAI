"""Application configuration via pydantic-settings (Section 6)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Typed application settings loaded from environment and .env."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    demo_mode: bool = True
    app_base_url: str = "http://localhost:8000"
    secret_key: str = "dev-munimai-secret-key-change-in-prod"
    database_url: str = "postgresql+psycopg://munim:munim@localhost:5433/munim"

    sandbox_base_url: str = "http://localhost:8000/sandbox"
    sandbox_api_key: str = "dev-sandbox-key"

    demo_admin_token: str = ""
    demo_accountant_password: str = ""
    demo_admin_password: str = ""
    demo_seed_stage: Literal["start", "mid_month", "month_end"] = "month_end"

    quality_blur_min: float = 80.0
    business_tz: str = "Asia/Kolkata"

    llm_mode: Literal["mock", "live", "record", "replay", "replay_then_live"] = "mock"
    llm_daily_budget_paise: int = 50000
    llm_provider: str = ""
    llm_api_key: str = ""
    llm_model_vision: str = ""
    llm_model_text: str = ""
    llm_timeout_s: float = 45.0
    llm_max_retries: int = 2
    llm_cassette_dir: str = "data/llm_cassettes"
    # Comma-separated purposes allowed to call the live provider; every other purpose stays on the
    # deterministic mock. Default: only bill reading goes live (judges' own photos).
    llm_live_purposes: str = "extract_invoice"

    @property
    def llm_live_purpose_set(self) -> frozenset[str]:
        return frozenset(p.strip() for p in self.llm_live_purposes.split(",") if p.strip())

    embeddings_provider: str = "none"
    embeddings_model: str = ""
    embeddings_dim: str = ""

    speech_provider: Literal["mock", "bhashini", "sarvam"] = "mock"
    bhashini_user_id: str = ""
    bhashini_ulca_api_key: str = ""
    bhashini_inference_api_key: str = ""
    bhashini_pipeline_id: str = ""
    sarvam_api_key: str = ""

    channels_enabled: str = "web_sim"
    whatsapp_graph_version: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_allowed_recipients: str = ""

    upload_max_bytes: int = 10485760
    worker_enabled: bool = True
    worker_poll_interval_ms: int = 1000
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173"

    @model_validator(mode="after")
    def _validate_demo_requirements(self) -> Settings:
        if self.demo_mode and self.app_env != "test":
            missing = [
                name
                for name, val in (
                    ("DEMO_ADMIN_TOKEN", self.demo_admin_token),
                    ("DEMO_ACCOUNTANT_PASSWORD", self.demo_accountant_password),
                    ("DEMO_ADMIN_PASSWORD", self.demo_admin_password),
                )
                if not val
            ]
            if missing:
                raise ValueError(f"DEMO_MODE=true requires env vars: {', '.join(missing)}")
        return self

    @property
    def enabled_channels_set(self) -> set[str]:
        return {part.strip().lower() for part in self.channels_enabled.split(",") if part.strip()}

    @property
    def allowed_whatsapp_numbers(self) -> set[str]:
        return {
            part.strip() for part in self.whatsapp_allowed_recipients.split(",") if part.strip()
        }

    @property
    def cors_origin_list(self) -> list[str]:
        return [part.strip() for part in self.cors_origins.split(",") if part.strip()]

    def resolve_path(self, rel_or_abs: str | Path) -> Path:
        p = Path(rel_or_abs)
        if p.is_absolute():
            return p
        return PROJECT_ROOT / p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


def clear_settings_cache() -> None:
    """Reset cached settings (used in tests)."""
    get_settings.cache_clear()


__all__ = ["PROJECT_ROOT", "Field", "Settings", "clear_settings_cache", "get_settings"]
