"""Domain errors and FastAPI exception handlers."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class WalletError(Exception):
    status_code = 400
    code = "wallet_error"

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class AccountNotFoundError(WalletError):
    status_code = 404
    code = "account_not_found"


class SameAccountTransferError(WalletError):
    status_code = 422
    code = "same_account_transfer"


class CurrencyMismatchError(WalletError):
    status_code = 422
    code = "currency_mismatch"


class InactiveAccountError(WalletError):
    status_code = 409
    code = "inactive_account"


class InsufficientFundsError(WalletError):
    status_code = 409
    code = "insufficient_funds"


class IdempotencyConflictError(WalletError):
    status_code = 409
    code = "idempotency_conflict"


class DuplicateAccountNumberError(WalletError):
    status_code = 409
    code = "duplicate_account_number"


class InvalidSignatureError(WalletError):
    status_code = 401
    code = "invalid_signature"


class SignatureReplayError(WalletError):
    status_code = 401
    code = "signature_expired"


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(WalletError)
    async def handle_wallet_error(_request: Request, exc: WalletError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )
