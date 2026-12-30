"""Double-entry transfer service.

Invariants enforced here:
  * Every transfer creates one JournalEntry with exactly two LedgerLines of equal
    amount: one debit on the source account, one credit on the destination account.
  * Account rows are locked with ``SELECT ... FOR UPDATE ORDER BY id ASC`` so
    concurrent transfers touching the same pair always acquire locks in the same
    deterministic order (no AB-BA deadlocks).
  * All arithmetic uses Decimal; amounts are quantised to 4 decimal places.
  * Idempotency-Key reserves a unique row inside a SAVEPOINT; replaying the same
    key with the same request hash returns the cached response without moving money.
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.errors import (
    AccountNotFoundError,
    CurrencyMismatchError,
    DuplicateAccountNumberError,
    IdempotencyConflictError,
    InactiveAccountError,
    InsufficientFundsError,
    SameAccountTransferError,
    WalletError,
)
from app.models import (
    Account,
    IdempotencyKey,
    JournalEntry,
    LedgerLine,
    Transfer,
    WebhookDelivery,
)
from app.schemas import AccountCreate, AccountOut, LedgerLineOut, TransferCreate, TransferOut

CENT = Decimal("0.0001")
ZERO = Decimal("0.0000")


def quantize_money(amount: Decimal | str | int) -> Decimal:
    try:
        value = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    except (InvalidOperation, ValueError) as exc:
        raise WalletError("Invalid monetary amount") from exc
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def ordered_account_ids(*account_ids: int) -> list[int]:
    """Deterministic ascending lock order for every account set in a transaction."""
    return sorted(set(account_ids))


def account_lock_statement(account_ids: Sequence[int]):
    """Build the deterministic, deadlock-free SELECT ... FOR UPDATE statement."""
    ordered = ordered_account_ids(*account_ids)
    return select(Account).where(Account.id.in_(ordered)).order_by(Account.id.asc()).with_for_update()


def lock_accounts(db: Session, account_ids: Sequence[int]) -> dict[int, Account]:
    """Lock rows in ascending primary-key order using SELECT ... FOR UPDATE."""
    stmt = account_lock_statement(account_ids)
    accounts = {account.id: account for account in db.execute(stmt).scalars().all()}
    missing = [account_id for account_id in ordered_account_ids(*account_ids) if account_id not in accounts]
    if missing:
        raise AccountNotFoundError(f"Account(s) not found: {', '.join(map(str, missing))}")
    return accounts


def verify_balanced_lines(lines: Sequence[LedgerLine]) -> None:
    debits = sum((line.amount for line in lines if line.direction == "debit"), ZERO)
    credits = sum((line.amount for line in lines if line.direction == "credit"), ZERO)
    if debits != credits or debits <= ZERO:
        raise WalletError("Journal entry is not balanced (debits must equal credits)")


def _canonical_request_hash(payload: TransferCreate) -> str:
    canonical = json.dumps(payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _ensure_external_funding_account(db: Session, currency: str) -> Account:
    """System clearing account that makes opening balances true double-entry."""
    funding = (
        db.execute(select(Account).where(Account.is_system.is_(True)).order_by(Account.id.asc())).scalars().first()
    )
    if funding is None:
        funding = Account(
            name="External Funding",
            account_number="SYS-EXTERNAL-FUNDING",
            currency=currency,
            is_system=True,
            balance=ZERO,
        )
        db.add(funding)
        db.flush()
    if funding.currency != currency:
        raise CurrencyMismatchError(f"External funding account uses {funding.currency}, cannot fund {currency}")
    return funding


def create_account(db: Session, payload: AccountCreate) -> AccountOut:
    """Create an account; a positive initial_balance is booked as a balanced opening entry."""
    account_number = payload.account_number or f"ACCT-{uuid.uuid4().hex[:10].upper()}"
    opening = quantize_money(payload.initial_balance)
    account = Account(
        name=payload.name,
        account_number=account_number,
        currency=payload.currency,
        balance=ZERO,
    )
    try:
        db.add(account)
        db.flush()
        if opening > ZERO:
            funding = _ensure_external_funding_account(db, payload.currency)
            funding.balance = quantize_money(funding.balance - opening)
            account.balance = quantize_money(account.balance + opening)
            entry = JournalEntry(
                reference=f"opening:{account_number}"[:128],
                description="Opening balance",
            )
            db.add(entry)
            db.flush()
            lines = [
                LedgerLine(
                    journal_entry_id=entry.id,
                    account_id=funding.id,
                    direction="debit",
                    amount=opening,
                ),
                LedgerLine(
                    journal_entry_id=entry.id,
                    account_id=account.id,
                    direction="credit",
                    amount=opening,
                ),
            ]
            db.add_all(lines)
            db.flush()
            verify_balanced_lines(lines)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateAccountNumberError(f"Account number '{account_number}' already exists") from exc
    except Exception:
        db.rollback()
        raise
    db.refresh(account)
    return AccountOut.model_validate(account)


@dataclass(frozen=True)
class TransferResult:
    status_code: int
    data: dict
    replayed: bool


def _reserve_idempotency_key(db: Session, key: str, request_hash: str) -> tuple[IdempotencyKey, bool]:
    """Reserve the key in a SAVEPOINT; return (row, created_now)."""
    try:
        with db.begin_nested():
            row = IdempotencyKey(key=key, request_hash=request_hash)
            db.add(row)
            db.flush()
        return row, True
    except IntegrityError:
        row = db.execute(select(IdempotencyKey).where(IdempotencyKey.key == key)).scalar_one()
        return row, False


def execute_transfer(db: Session, payload: TransferCreate, idempotency_key: str) -> TransferResult:
    """Execute a balanced, idempotent, deadlock-free transfer."""
    key = idempotency_key.strip()
    if not key:
        raise WalletError("Idempotency-Key header cannot be blank", status_code=400)

    if payload.source_account_id == payload.destination_account_id:
        raise SameAccountTransferError("Source and destination accounts must differ")

    amount = quantize_money(payload.amount)
    request_hash = _canonical_request_hash(payload)

    try:
        reservation, created = _reserve_idempotency_key(db, key, request_hash)
        if not created:
            if reservation.request_hash != request_hash:
                raise IdempotencyConflictError("Idempotency-Key was already used with a different request body")
            if reservation.response is None or reservation.status_code is None:
                raise IdempotencyConflictError(
                    "A request with this Idempotency-Key is still in progress; retry shortly"
                )
            return TransferResult(
                status_code=200,
                data=reservation.response,
                replayed=True,
            )

        # Lock in ascending ID order regardless of which account is source/destination.
        accounts = lock_accounts(db, (payload.source_account_id, payload.destination_account_id))
        source = accounts[payload.source_account_id]
        destination = accounts[payload.destination_account_id]

        if not source.is_active or not destination.is_active:
            raise InactiveAccountError("Cannot transfer using an inactive account")
        if source.currency != payload.currency or destination.currency != payload.currency:
            raise CurrencyMismatchError(f"Currency {payload.currency} does not match account currency")
        if source.balance < amount:
            raise InsufficientFundsError(f"Insufficient funds: available {source.balance:.4f}, requested {amount:.4f}")

        source.balance = quantize_money(source.balance - amount)
        destination.balance = quantize_money(destination.balance + amount)

        reference = f"transfer:{key}"[:128]
        entry = JournalEntry(
            reference=reference,
            description=payload.description,
        )
        db.add(entry)
        db.flush()

        lines = [
            LedgerLine(
                journal_entry_id=entry.id,
                account_id=source.id,
                direction="debit",
                amount=amount,
            ),
            LedgerLine(
                journal_entry_id=entry.id,
                account_id=destination.id,
                direction="credit",
                amount=amount,
            ),
        ]
        db.add_all(lines)
        db.flush()
        verify_balanced_lines(lines)

        transfer = Transfer(
            source_account_id=source.id,
            destination_account_id=destination.id,
            amount=amount,
            currency=payload.currency,
            description=payload.description,
            status="completed",
            idempotency_key=key,
            journal_entry_id=entry.id,
        )
        db.add(transfer)
        db.flush()

        event_payload = {
            "transfer_id": transfer.id,
            "source_account_id": source.id,
            "destination_account_id": destination.id,
            "amount": format(amount, ".4f"),
            "currency": payload.currency,
            "status": transfer.status,
            "journal_entry_id": entry.id,
        }
        db.add(
            WebhookDelivery(
                event_id=f"transfer:{transfer.id}",
                event_type="transfer.completed",
                target_url=settings.webhook_target_url,
                payload=event_payload,
                status="pending",
            )
        )

        response = TransferOut.model_validate(transfer).model_dump(mode="json")
        reservation.status_code = 201
        reservation.response = response
        db.commit()
        return TransferResult(status_code=201, data=response, replayed=False)
    except Exception:
        db.rollback()
        raise


def get_account_ledger(db: Session, account_id: int) -> list[LedgerLineOut]:
    if db.get(Account, account_id) is None:
        raise AccountNotFoundError(f"Account {account_id} not found")
    rows = db.execute(
        select(LedgerLine, JournalEntry)
        .join(JournalEntry, LedgerLine.journal_entry_id == JournalEntry.id)
        .where(LedgerLine.account_id == account_id)
        .order_by(LedgerLine.created_at.desc(), LedgerLine.id.desc())
    ).all()
    return [
        LedgerLineOut(
            id=line.id,
            journal_entry_id=line.journal_entry_id,
            account_id=line.account_id,
            direction=line.direction,
            amount=line.amount,
            reference=entry.reference,
            description=entry.description,
            created_at=line.created_at,
        )
        for line, entry in rows
    ]
