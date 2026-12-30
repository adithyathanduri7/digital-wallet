"""Pydantic v2 request and response schemas.

Output money fields serialize as fixed 4-decimal strings so no IEEE-754 floats ever
appear on the wire.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

MoneyOut = Annotated[
    Decimal,
    PlainSerializer(lambda value: format(value, ".4f"), return_type=str, when_used="json"),
]

MoneyIn = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=4)]


def _reject_float(value: object) -> object:
    if isinstance(value, float):
        raise ValueError("monetary amounts must be decimal strings or integers, never floats")
    return value


class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    account_number: str | None = Field(default=None, min_length=3, max_length=64)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    initial_balance: Decimal = Field(default=Decimal("0.0000"), ge=0, max_digits=20, decimal_places=4)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name cannot be blank")
        return value

    @field_validator("initial_balance", mode="before")
    @classmethod
    def no_floats(cls, value: object) -> object:
        return _reject_float(value)


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    account_number: str
    currency: str
    balance: MoneyOut
    is_active: bool
    is_system: bool
    created_at: datetime


class TransferCreate(BaseModel):
    source_account_id: int = Field(gt=0)
    destination_account_id: int = Field(gt=0)
    amount: MoneyIn
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    description: str | None = Field(default=None, max_length=255)

    @field_validator("amount", mode="before")
    @classmethod
    def no_floats(cls, value: object) -> object:
        return _reject_float(value)


class TransferOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_account_id: int
    destination_account_id: int
    amount: MoneyOut
    currency: str
    status: str
    description: str | None
    idempotency_key: str | None
    journal_entry_id: int | None
    created_at: datetime


class LedgerLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    journal_entry_id: int
    account_id: int
    direction: str
    amount: MoneyOut
    reference: str
    description: str | None
    created_at: datetime


class ReconciliationDiscrepancy(BaseModel):
    account_id: int
    account_number: str
    expected_balance: MoneyOut
    cached_balance: MoneyOut
    difference: MoneyOut


class ReconciliationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    accounts_checked: int
    discrepancy_count: int
    total_discrepancy: MoneyOut
    discrepancies: list[ReconciliationDiscrepancy]
    started_at: datetime
    finished_at: datetime | None


class WebhookEventIn(BaseModel):
    event_id: str = Field(min_length=1, max_length=128)
    event_type: str = Field(min_length=1, max_length=64)
    data: dict = Field(default_factory=dict)


class WebhookVerifyOut(BaseModel):
    valid: bool
    timestamp: int
    reason: str | None = None


class WebhookDeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: str
    event_type: str
    status: str
    attempts: int
    last_status_code: int | None
    last_error: str | None
    created_at: datetime


class HealthOut(BaseModel):
    status: str
    database: str
    redis: str
