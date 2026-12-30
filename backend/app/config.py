"""Application configuration loaded from environment / .env."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "Digital Wallet Ledger"
    environment: Literal["development", "test", "production"] = "development"

    # Offline-friendly default for local dev/tests; docker-compose overrides this
    # with postgresql+psycopg://wallet:wallet@postgres:5432/wallet
    database_url: str = "sqlite:///./wallet.db"
    redis_url: str = "redis://localhost:6379/0"

    webhook_secret: str = "dev-webhook-secret-change-me"
    webhook_target_url: str = ""
    webhook_max_attempts: int = 5
    webhook_poll_seconds: float = 5.0
    webhook_worker_enabled: bool = True
    webhook_timeout_seconds: float = 5.0
    replay_window_seconds: int = 300

    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = 120
    rate_limit_window_seconds: int = 60
    rate_limit_redis_timeout_seconds: float = 0.25

    init_db_on_startup: bool = False
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
