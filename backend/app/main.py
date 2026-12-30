"""FastAPI application: wallet accounts, transfers, ledger, reconciliation, webhooks."""

import asyncio
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Base, engine, get_db
from app.errors import WalletError, register_error_handlers
from app.ledger import create_account, execute_transfer, get_account_ledger
from app.metrics import metrics
from app.models import Account, Transfer, WebhookDelivery
from app.rate_limit import rate_limiter
from app.reconciliation import list_reconciliation_runs, run_reconciliation
from app.schemas import (
    AccountCreate,
    AccountOut,
    HealthOut,
    LedgerLineOut,
    ReconciliationRunOut,
    TransferCreate,
    TransferOut,
    WebhookDeliveryOut,
    WebhookEventIn,
    WebhookVerifyOut,
)
from app.security import verify_signature
from app.webhooks import list_deliveries, webhook_dispatcher


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.init_db_on_startup or settings.is_sqlite:
        # SQLite local dev auto-creates schema; PostgreSQL uses Alembic migrations.
        Base.metadata.create_all(bind=engine)
    stop_event = asyncio.Event()
    worker = None
    if settings.webhook_worker_enabled:
        worker = asyncio.create_task(webhook_dispatcher.run_forever(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if worker is not None:
            await worker


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Double-entry digital wallet, ledger and reconciliation API",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
    )
    register_error_handlers(app)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = request_id
        started = time.perf_counter()

        if settings.rate_limit_enabled and request.url.path.startswith("/api/v1"):
            forwarded = request.headers.get("X-Forwarded-For")
            client_id = (
                forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")
            )
            decision = rate_limiter.check(client_id)
            rate_headers = {
                "X-RateLimit-Limit": str(decision.limit),
                "X-RateLimit-Remaining": str(decision.remaining),
            }
            if not decision.allowed:
                rate_headers["Retry-After"] = str(decision.retry_after)
                metrics.inc("wallet_http_requests_total", method=request.method, status="429")
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": {
                            "code": "rate_limit_exceeded",
                            "message": f"Rate limit of {decision.limit} requests/min exceeded",
                        }
                    },
                    headers={"X-Request-ID": request_id, **rate_headers},
                )
        else:
            rate_headers = {}

        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        for name, value in rate_headers.items():
            response.headers[name] = value
        normalized = "/".join(
            "{id}" if segment.isdigit() else segment for segment in request.url.path.strip("/").split("/")
        )
        metrics.inc(
            "wallet_http_requests_total",
            method=request.method,
            path=normalized,
            status=str(response.status_code),
        )
        return response

    @app.get("/health", response_model=HealthOut, tags=["ops"])
    def health(db: Session = Depends(get_db)) -> HealthOut:
        try:
            db.execute(text("SELECT 1"))
            database = "ok"
        except Exception:
            database = "unavailable"
        return HealthOut(
            status="ok" if database == "ok" else "degraded",
            database=database,
            redis=rate_limiter.backend,
        )

    @app.get("/metrics", tags=["ops"])
    def prometheus_metrics() -> PlainTextResponse:
        return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4")

    @app.post(
        "/api/v1/accounts",
        response_model=AccountOut,
        status_code=201,
        tags=["accounts"],
        responses={409: {"description": "Duplicate account number"}},
    )
    def create_account_route(payload: AccountCreate, db: Session = Depends(get_db)) -> AccountOut:
        return create_account(db, payload)

    @app.get("/api/v1/accounts", response_model=list[AccountOut], tags=["accounts"])
    def list_accounts(db: Session = Depends(get_db)) -> list[AccountOut]:
        accounts = db.execute(select(Account).order_by(Account.id.asc())).scalars().all()
        return [AccountOut.model_validate(account) for account in accounts]

    @app.post(
        "/api/v1/transfers",
        tags=["transfers"],
        responses={
            200: {"model": TransferOut, "description": "Idempotent replay of an existing transfer"},
            201: {"model": TransferOut, "description": "Transfer created"},
            409: {"description": "Idempotency key reused with a different request payload"},
        },
    )
    def create_transfer_route(
        payload: TransferCreate,
        idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=128),
        db: Session = Depends(get_db),
    ) -> JSONResponse:
        result = execute_transfer(db, payload, idempotency_key)
        metrics.inc(
            "wallet_transfers_total",
            result="replayed" if result.replayed else "completed",
        )
        headers = {"X-Idempotent-Replay": "true"} if result.replayed else {}
        return JSONResponse(status_code=result.status_code, content=result.data, headers=headers)

    @app.get("/api/v1/transfers", response_model=list[TransferOut], tags=["transfers"])
    def list_transfers(db: Session = Depends(get_db)) -> list[TransferOut]:
        transfers = db.execute(select(Transfer).order_by(Transfer.id.desc()).limit(100)).scalars().all()
        return [TransferOut.model_validate(transfer) for transfer in transfers]

    @app.get(
        "/api/v1/accounts/{account_id}/ledger",
        response_model=list[LedgerLineOut],
        tags=["ledger"],
    )
    def account_ledger(account_id: int, db: Session = Depends(get_db)) -> list[LedgerLineOut]:
        return get_account_ledger(db, account_id)

    @app.post(
        "/api/v1/reconciliation",
        response_model=ReconciliationRunOut,
        status_code=201,
        tags=["reconciliation"],
    )
    def create_reconciliation(db: Session = Depends(get_db)) -> ReconciliationRunOut:
        return run_reconciliation(db)

    @app.get(
        "/api/v1/reconciliation",
        response_model=list[ReconciliationRunOut],
        tags=["reconciliation"],
    )
    def get_reconciliation_runs(db: Session = Depends(get_db)) -> list[ReconciliationRunOut]:
        return list_reconciliation_runs(db)

    @app.post("/api/v1/webhooks/verify", response_model=WebhookVerifyOut, tags=["webhooks"])
    async def verify_webhook(request: Request) -> WebhookVerifyOut:
        body = await request.body()
        ts = verify_signature(
            body,
            request.headers.get("X-Signature"),
            request.headers.get("X-Timestamp"),
        )
        return WebhookVerifyOut(valid=True, timestamp=ts)

    @app.post("/api/v1/webhooks/events", tags=["webhooks"])
    async def receive_webhook_event(request: Request, db: Session = Depends(get_db)) -> JSONResponse:
        body = await request.body()
        verify_signature(
            body,
            request.headers.get("X-Signature"),
            request.headers.get("X-Timestamp"),
        )
        try:
            parsed = WebhookEventIn.model_validate_json(body)
        except Exception as exc:
            raise WalletError("Invalid webhook event JSON", status_code=422) from exc

        try:
            with db.begin_nested():
                delivery = WebhookDelivery(
                    event_id=parsed.event_id,
                    event_type=parsed.event_type,
                    target_url="inbound",
                    payload=parsed.data,
                    status="verified",
                    delivered_at=None,
                )
                db.add(delivery)
                db.flush()
            db.commit()
            return JSONResponse(
                status_code=202, content=WebhookDeliveryOut.model_validate(delivery).model_dump(mode="json")
            )
        except IntegrityError:
            existing = db.execute(
                select(WebhookDelivery).where(WebhookDelivery.event_id == parsed.event_id)
            ).scalar_one()
            return JSONResponse(
                status_code=200,
                content=WebhookDeliveryOut.model_validate(existing).model_dump(mode="json"),
                headers={"X-Idempotent-Replay": "true"},
            )

    @app.get(
        "/api/v1/webhooks/deliveries",
        response_model=list[WebhookDeliveryOut],
        tags=["webhooks"],
    )
    def get_webhook_deliveries(db: Session = Depends(get_db)) -> list[WebhookDeliveryOut]:
        return list_deliveries(db)

    return app


app = create_app()
