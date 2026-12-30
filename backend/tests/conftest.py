"""Test fixtures.

SQLite is used for tests so the suite runs completely offline. SQLAlchemy's SQLite
dialect ignores ``FOR UPDATE`` (it does not support row-level locking); the
PostgreSQL lock clause and deterministic ordering are asserted separately via
compiled-SQL unit tests in ``test_ledger.py``.
"""

import os
import tempfile
from pathlib import Path

TEST_DB = Path(tempfile.gettempdir()) / "opencode" / "digital-wallet-test.db"
TEST_DB.parent.mkdir(parents=True, exist_ok=True)

os.environ.update(
    {
        "DATABASE_URL": f"sqlite:///{TEST_DB.as_posix()}",
        "REDIS_URL": "redis://127.0.0.1:6399/0",  # unreachable -> in-memory fallback
        "WEBHOOK_SECRET": "test-webhook-secret",
        "WEBHOOK_TARGET_URL": "",
        "WEBHOOK_WORKER_ENABLED": "false",
        "INIT_DB_ON_STARTUP": "true",
        "RATE_LIMIT_PER_MINUTE": "1000",
        "RATE_LIMIT_REDIS_TIMEOUT_SECONDS": "0.05",
    }
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.rate_limit import rate_limiter  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    rate_limiter.reset()
    yield


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db() -> Session:
    with SessionLocal() as session:
        yield session


def create_account(
    client: TestClient,
    name: str,
    account_number: str | None = None,
    *,
    initial_balance: str | None = None,
) -> dict:
    payload = {"name": name}
    if account_number:
        payload["account_number"] = account_number
    if initial_balance is not None:
        payload["initial_balance"] = initial_balance
    response = client.post("/api/v1/accounts", json=payload)
    assert response.status_code == 201, response.text
    return response.json()
