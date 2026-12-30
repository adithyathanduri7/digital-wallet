"""Reconciliation reports and signed webhook delivery retries."""

from decimal import Decimal

import httpx
from sqlalchemy import select

from app.config import settings
from app.models import Account, WebhookDelivery
from app.security import verify_signature
from app.webhooks import WebhookDispatcher
from tests.conftest import create_account


def _transfer(client, source: dict, destination: dict, amount: str, key: str):
    response = client.post(
        "/api/v1/transfers",
        json={
            "source_account_id": source["id"],
            "destination_account_id": destination["id"],
            "amount": amount,
        },
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_reconciliation_clean_ledger(client):
    bank = create_account(client, "Bank", "RECON-BANK", initial_balance="250.1234")
    alice = create_account(client, "Alice", "RECON-ALICE")
    _transfer(client, bank, alice, "250.1234", "recon-seed")
    _transfer(client, alice, bank, "50.0000", "recon-back")

    response = client.post("/api/v1/reconciliation")
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "completed"
    assert run["accounts_checked"] == 3  # bank, alice, system external funding
    assert run["discrepancy_count"] == 0
    assert run["total_discrepancy"] == "0.0000"
    assert run["discrepancies"] == []
    assert len(client.get("/api/v1/reconciliation").json()) == 1


def test_reconciliation_detects_cached_balance_drift(client, db):
    bank = create_account(client, "Bank", "DRIFT-BANK", initial_balance="100.0000")
    alice = create_account(client, "Alice", "DRIFT-ALICE")
    _transfer(client, bank, alice, "100.0000", "drift-seed")

    # Corrupt the cached balance directly (simulating a lost cache update).
    account = db.get(Account, alice["id"])
    account.balance = Decimal("99.5000")
    db.commit()

    run = client.post("/api/v1/reconciliation").json()
    assert run["discrepancy_count"] == 1
    assert run["total_discrepancy"] == "0.5000"
    discrepancy = run["discrepancies"][0]
    assert discrepancy["account_id"] == alice["id"]
    assert discrepancy["expected_balance"] == "100.0000"
    assert discrepancy["cached_balance"] == "99.5000"
    assert discrepancy["difference"] == "0.5000"

    history = client.get("/api/v1/reconciliation").json()
    assert history[0]["id"] == run["id"]
    assert history[0]["discrepancy_count"] == 1


def test_webhook_dispatcher_signs_and_retries(client, db, monkeypatch):
    monkeypatch.setattr(settings, "webhook_target_url", "https://hooks.example.test/wallet")
    source = create_account(client, "A", "WH-A", initial_balance="12.0000")
    destination = create_account(client, "B", "WH-B")
    _transfer(client, source, destination, "12.0000", "wh-transfer")

    deliveries = client.get("/api/v1/webhooks/deliveries").json()
    assert len(deliveries) == 1
    assert deliveries[0]["event_type"] == "transfer.completed"
    assert deliveries[0]["status"] == "pending"

    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"ok": True})

    import asyncio

    async def run_delivery() -> int:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as async_client:
            return await WebhookDispatcher().deliver_due(async_client)

    assert asyncio.run(run_delivery()) == 1

    assert len(sent) == 1
    verify_signature(
        sent[0].content,
        sent[0].headers.get("X-Signature"),
        sent[0].headers.get("X-Timestamp"),
        secret=settings.webhook_secret,
    )
    db.expire_all()
    delivery = db.execute(select(WebhookDelivery).where(WebhookDelivery.event_id == "transfer:1")).scalar_one()
    assert delivery.status == "delivered"
    assert delivery.attempts == 1
    assert delivery.delivered_at is not None


def test_webhook_dispatcher_backoff_on_failure(client, db, monkeypatch):
    monkeypatch.setattr(settings, "webhook_target_url", "https://hooks.example.test/wallet")
    source = create_account(client, "A", "WH2-A", initial_balance="5.0000")
    destination = create_account(client, "B", "WH2-B")
    _transfer(client, source, destination, "5.0000", "wh2-transfer")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    import asyncio

    async def run_delivery() -> int:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as async_client:
            return await WebhookDispatcher().deliver_due(async_client)

    assert asyncio.run(run_delivery()) == 1

    db.expire_all()
    delivery = db.execute(select(WebhookDelivery).where(WebhookDelivery.event_id == "transfer:1")).scalar_one()
    assert delivery.status == "pending"
    assert delivery.attempts == 1
    assert delivery.next_retry_at is not None
    assert delivery.last_status_code == 503
