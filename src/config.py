"""Typed configuration settings loaded from environment and `.env`."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application and safety policy configuration for CanaryGate."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- LLM Providers ---
    groq_api_key: str = Field(default="")
    groq_model: str = Field(default="llama-3.3-70b-versatile")
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-2.5-flash")
    openai_api_key: str = Field(default="")
    openai_model: str = Field(default="gpt-4o-mini")
    anthropic_api_key: str = Field(default="")
    anthropic_model: str = Field(default="claude-3-5-haiku-latest")
    llm_provider: str = Field(default="auto")
    ollama_base_url: str = Field(default="http://localhost:11434")
    ollama_model: str = Field(default="qwen2.5-coder:7b")

    # --- Sponsor & Alert Integrations ---
    keenable_api_key: str = Field(default="")
    treg_api_key: str = Field(default="")
    graphify_mode: str = Field(default="auto")
    github_token: str = Field(default="")
    discord_webhook_url: str = Field(default="")
    slack_webhook_url: str = Field(default="")

    # --- Safety & Budget Caps ---
    canarygate_max_steps: int = Field(default=12, ge=1)
    canarygate_max_cost_usd: float = Field(default=0.50, ge=0.0)
    canarygate_max_wall_sec: int = Field(default=180, ge=1)
    canarygate_max_patch_lines: int = Field(default=80, ge=1)
    canarygate_max_modified_files: int = Field(default=4, ge=1)

    # --- Storage Paths ---
    canarygate_traces_dir: str = Field(default="traces")
    canarygate_db_path: str = Field(default="canarygate.db")

    @field_validator(
        "groq_api_key",
        "gemini_api_key",
        "openai_api_key",
        "anthropic_api_key",
        "keenable_api_key",
        "treg_api_key",
        "github_token",
        "discord_webhook_url",
        "slack_webhook_url",
        mode="before",
    )
    @classmethod
    def _strip_optional_str(cls, value: object) -> str:
        if value is None:
            return ""
        return str(value).strip()

    def configured_secrets(self) -> list[str]:
        """Return non-empty secret values (length >= 8) for scrubbing protection."""
        candidates = (
            self.groq_api_key,
            self.gemini_api_key,
            self.openai_api_key,
            self.anthropic_api_key,
            self.keenable_api_key,
            self.treg_api_key,
            self.github_token,
            self.discord_webhook_url,
            self.slack_webhook_url,
        )
        return [val for val in candidates if val and len(val) >= 8]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance loaded from environment / `.env`."""
    return Settings()
