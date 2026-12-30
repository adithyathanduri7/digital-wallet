"""Reconcile cached account balances against the authoritative ledger lines."""

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ledger import ZERO, quantize_money
from app.metrics import metrics
from app.models import Account, LedgerLine, ReconciliationRun
from app.schemas import ReconciliationDiscrepancy, ReconciliationRunOut


def run_reconciliation(db: Session) -> ReconciliationRunOut:
    """Recompute every balance from ledger_lines and persist any discrepancies.

    Summation is done in Python with Decimal to guarantee identical Decimal-only
    behaviour on both PostgreSQL and the SQLite test fallback.
    """
    expected: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for account_id, direction, amount in db.execute(
        select(LedgerLine.account_id, LedgerLine.direction, LedgerLine.amount)
    ).all():
        value = quantize_money(amount)
        expected[account_id] += value if direction == "credit" else -value

    accounts = db.execute(select(Account).order_by(Account.id.asc())).scalars().all()
    discrepancies: list[dict] = []
    total_discrepancy = ZERO

    for account in accounts:
        computed = quantize_money(expected.get(account.id, ZERO))
        cached = quantize_money(account.balance)
        difference = quantize_money(computed - cached)
        if difference != ZERO:
            discrepancies.append(
                ReconciliationDiscrepancy(
                    account_id=account.id,
                    account_number=account.account_number,
                    expected_balance=computed,
                    cached_balance=cached,
                    difference=difference,
                ).model_dump(mode="json")
            )
            total_discrepancy = quantize_money(total_discrepancy + abs(difference))

    run = ReconciliationRun(
        status="completed",
        accounts_checked=len(accounts),
        discrepancy_count=len(discrepancies),
        total_discrepancy=total_discrepancy,
        discrepancies=discrepancies,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    metrics.inc("wallet_reconciliation_runs_total", status=run.status)
    return ReconciliationRunOut.model_validate(run)


def list_reconciliation_runs(db: Session, limit: int = 50) -> list[ReconciliationRunOut]:
    runs = db.execute(select(ReconciliationRun).order_by(ReconciliationRun.id.desc()).limit(limit)).scalars().all()
    return [ReconciliationRunOut.model_validate(run) for run in runs]
