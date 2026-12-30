"""Double-entry invariants, idempotency, insufficient funds and lock ordering."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.ledger import account_lock_statement, ordered_account_ids, verify_balanced_lines
from app.models import IdempotencyKey, JournalEntry, LedgerLine, Transfer
from tests.conftest import create_account


def transfer_payload(source_id: int, destination_id: int, amount: str) -> dict:
    return {
        "source_account_id": source_id,
        "destination_account_id": destination_id,
        "amount": amount,
        "currency": "USD",
        "description": "test transfer",
    }


def test_balanced_double_entry_and_balances(client, db):
    funding = create_account(client, "Funding", "FUNDING", initial_balance="1000.0000")
    source = create_account(client, "Treasury", "TREASURY")
    destination = create_account(client, "Merchant", "MERCHANT")

    topup = client.post(
        "/api/v1/transfers",
        json=transfer_payload(funding["id"], source["id"], "1000.0000"),
        headers={"Idempotency-Key": "seed-topup"},
    )
    assert topup.status_code == 201, topup.text

    response = client.post(
        "/api/v1/transfers",
        json=transfer_payload(source["id"], destination["id"], "123.4567"),
        headers={"Idempotency-Key": "transfer-1"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["amount"] == "123.4567"
    assert body["status"] == "completed"
    assert body["idempotency_key"] == "transfer-1"
    assert body["journal_entry_id"] is not None

    accounts = {row["id"]: row for row in client.get("/api/v1/accounts").json()}
    assert accounts[source["id"]]["balance"] == "876.5433"
    assert accounts[destination["id"]]["balance"] == "123.4567"
    assert accounts[funding["id"]]["balance"] == "0.0000"
    assert isinstance(accounts[source["id"]]["balance"], str)  # never a JSON float

    entries = db.execute(select(JournalEntry)).scalars().all()
    lines = db.execute(select(LedgerLine).order_by(LedgerLine.id)).scalars().all()
    assert len(entries) == 3  # opening balance + topup + transfer
    last_entry = entries[-1]
    entry_lines = [line for line in lines if line.journal_entry_id == last_entry.id]
    assert len(entry_lines) == 2
    assert {(line.account_id, line.direction) for line in entry_lines} == {
        (source["id"], "debit"),
        (destination["id"], "credit"),
    }
    assert all(line.amount == Decimal("123.4567") for line in entry_lines)
    verify_balanced_lines(entry_lines)

    # Every journal entry in the database is balanced.
    for entry in entries:
        verify_balanced_lines([line for line in lines if line.journal_entry_id == entry.id])

    ledger = client.get(f"/api/v1/accounts/{source['id']}/ledger").json()
    assert len(ledger) == 2
    assert ledger[0]["amount"] in {"123.4567", "1000.0000"}


def test_idempotency_replay(client, db):
    funding = create_account(client, "Bank", "BANK", initial_balance="500.0000")
    source = create_account(client, "Sender", "SENDER")
    destination = create_account(client, "Receiver", "RECEIVER")
    assert (
        client.post(
            "/api/v1/transfers",
            json=transfer_payload(funding["id"], source["id"], "500.0000"),
            headers={"Idempotency-Key": "seed"},
        ).status_code
        == 201
    )

    payload = transfer_payload(source["id"], destination["id"], "42.5000")
    first = client.post("/api/v1/transfers", json=payload, headers={"Idempotency-Key": "idem-1"})
    second = client.post("/api/v1/transfers", json=payload, headers={"Idempotency-Key": "idem-1"})

    assert first.status_code == 201
    assert first.headers.get("X-Idempotent-Replay") is None
    assert second.status_code == 200
    assert second.headers.get("X-Idempotent-Replay") == "true"
    assert first.json() == second.json()

    assert len(db.execute(select(Transfer)).scalars().all()) == 2  # seed + one real transfer
    assert len(db.execute(select(IdempotencyKey)).scalars().all()) == 2
    accounts = {row["id"]: row for row in client.get("/api/v1/accounts").json()}
    assert accounts[source["id"]]["balance"] == "457.5000"
    assert accounts[destination["id"]]["balance"] == "42.5000"


def test_failed_transfer_releases_idempotency_reservation(client):
    source = create_account(client, "A", "ACC-A")
    destination = create_account(client, "B", "ACC-B")
    first = client.post(
        "/api/v1/transfers",
        json=transfer_payload(source["id"], destination["id"], "1.0000"),
        headers={"Idempotency-Key": "same-key"},
    )
    assert first.status_code == 409
    assert first.json()["error"]["code"] == "insufficient_funds"

    # After funding, the same key can be used successfully (reservation was rolled back).
    bank = create_account(client, "Funding", "ACC-FUND", initial_balance="10.0000")
    assert (
        client.post(
            "/api/v1/transfers",
            json=transfer_payload(bank["id"], source["id"], "10.0000"),
            headers={"Idempotency-Key": "seed-funding"},
        ).status_code
        == 201
    )
    retry = client.post(
        "/api/v1/transfers",
        json=transfer_payload(source["id"], destination["id"], "1.0000"),
        headers={"Idempotency-Key": "same-key"},
    )
    assert retry.status_code == 201


def test_idempotency_conflict_after_success(client):
    source = create_account(client, "A", "ACC-A", initial_balance="10.0000")
    destination = create_account(client, "B", "ACC-B")
    assert (
        client.post(
            "/api/v1/transfers",
            json=transfer_payload(source["id"], destination["id"], "1.0000"),
            headers={"Idempotency-Key": "used-key"},
        ).status_code
        == 201
    )
    conflict = client.post(
        "/api/v1/transfers",
        json=transfer_payload(source["id"], destination["id"], "2.0000"),
        headers={"Idempotency-Key": "used-key"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"


def test_insufficient_funds_leaves_ledger_untouched(client, db):
    source = create_account(client, "Poor", "POOR")
    destination = create_account(client, "Rich", "RICH")
    response = client.post(
        "/api/v1/transfers",
        json=transfer_payload(source["id"], destination["id"], "0.0001"),
        headers={"Idempotency-Key": "no-funds"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "insufficient_funds"
    assert db.execute(select(JournalEntry)).scalars().all() == []
    assert db.execute(select(LedgerLine)).scalars().all() == []
    assert db.execute(select(Transfer)).scalars().all() == []
    assert db.execute(select(IdempotencyKey)).scalars().all() == []


def test_request_validation(client):
    source = create_account(client, "A", "ACC-1")
    destination = create_account(client, "B", "ACC-2")

    missing_key = client.post(
        "/api/v1/transfers",
        json=transfer_payload(source["id"], destination["id"], "1.00"),
    )
    assert missing_key.status_code == 422

    float_amount = client.post(
        "/api/v1/transfers",
        json=transfer_payload(source["id"], destination["id"], 1.25),
        headers={"Idempotency-Key": "float-key"},
    )
    assert float_amount.status_code == 422

    same_account = client.post(
        "/api/v1/transfers",
        json=transfer_payload(source["id"], source["id"], "1.00"),
        headers={"Idempotency-Key": "self-key"},
    )
    assert same_account.status_code == 422


def test_lock_ordering_is_deterministic_and_uses_for_update():
    assert ordered_account_ids(9, 2, 9, 5) == [2, 5, 9]

    kwargs = {"dialect": postgresql.dialect(), "compile_kwargs": {"literal_binds": True}}
    sql_ab = str(account_lock_statement((10, 3)).compile(**kwargs))
    sql_ba = str(account_lock_statement((3, 10)).compile(**kwargs))
    assert sql_ab == sql_ba
    assert "ORDER BY accounts.id ASC" in sql_ab
    assert "FOR UPDATE" in sql_ab
    assert "accounts.id IN (3, 10)" in sql_ab


def test_transfer_order_independent_of_source_direction(client):
    a = create_account(client, "A", "ORDER-A")
    b = create_account(client, "B", "ORDER-B")
    bank = create_account(client, "Bank", "ORDER-BANK", initial_balance="200.0000")
    for i, (src, dst) in enumerate([(bank, a), (bank, b)]):
        assert (
            client.post(
                "/api/v1/transfers",
                json=transfer_payload(src["id"], dst["id"], "100.0000"),
                headers={"Idempotency-Key": f"seed-{i}"},
            ).status_code
            == 201
        )

    # (a -> b) locks [a.id, b.id]; (b -> a) locks the same ascending order.
    for i, (src, dst, amount) in enumerate([(a, b, "7.1234"), (b, a, "3.0000")]):
        response = client.post(
            "/api/v1/transfers",
            json=transfer_payload(src["id"], dst["id"], amount),
            headers={"Idempotency-Key": f"order-{i}"},
        )
        assert response.status_code == 201, response.text

    balances = {row["id"]: row["balance"] for row in client.get("/api/v1/accounts").json()}
    assert balances[a["id"]] == "95.8766"
    assert balances[b["id"]] == "104.1234"
