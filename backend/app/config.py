"""Application configuration loaded from environment / .env."""

import os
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

    def model_post_init(self, __context: object) -> None:
        # Serverless filesystems are read-only except /tmp. Fall back to a writable
        # SQLite database when the environment supplies no real database URL.
        db = (self.database_url or "").strip()
        upper = db.upper()
        placeholder = any(token in upper for token in ("@HOST", "<", "YOUR_", "EXAMPLE.COM"))
        read_only_cwd = not os.access(os.getcwd(), os.W_OK)
        if db in {"", "sqlite:///./wallet.db"} and (os.environ.get("VERCEL") or read_only_cwd):
            placeholder = True
        if placeholder:
            self.database_url = "sqlite:////tmp/wallet.db"
            self.init_db_on_startup = True

        # Normalize common hosted Postgres URLs to the SQLAlchemy psycopg v3 driver.
        if self.database_url.startswith("postgres://"):
            self.database_url = self.database_url.replace("postgres://", "postgresql+psycopg://", 1)
        elif self.database_url.startswith("postgresql://") and "+" not in self.database_url.split("://", 1)[0]:
            self.database_url = self.database_url.replace("postgresql://", "postgresql+psycopg://", 1)

    @property
    def allowed_origins(self) -> list[str]:
        origins = [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
        if not origins:
            return ["*"]
        return origins

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
