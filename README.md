# Digital Wallet & Double-Entry Ledger

A production-shaped, runnable double-entry wallet: FastAPI + SQLAlchemy 2.0 + Alembic +
PostgreSQL + Redis, with idempotent transfers, deadlock-free row locking, HMAC-SHA256
webhooks, balance reconciliation, Prometheus metrics, a k6 load test, and a React dashboard.

Every movement of money is recorded as a balanced `JournalEntry` with two `LedgerLine`
rows (one debit, one credit, equal `Numeric(20,4)` amounts). Cached `accounts.balance`
is a materialized convenience value that can always be verified by reconciliation.

## Architecture

```mermaid
flowchart LR
  UI["React + Vite dashboard<br/>TanStack Query · Recharts"] -->|HTTP /api/v1| API["FastAPI app<br/>middleware: request-id, rate limit, CORS"]
  K6["k6 load generator"] -->|Idempotency-Key| API
  API --> LEDGER["ledger.py<br/>Decimal-only double-entry<br/>SELECT ... FOR UPDATE (id ASC)"]
  API --> RECON["reconciliation.py"]
  API --> SEC["security.py<br/>HMAC-SHA256 + replay window"]
  API --> WH["webhooks.py<br/>signed dispatcher + backoff"]
  LEDGER --> PG[("PostgreSQL 16")]
  RECON --> PG
  WH --> PG
  API --> REDIS[("Redis 7<br/>Lua sliding-window limiter")]
  REDIS -. offline fallback .-> MEM["in-memory limiter"]
  WH -->|X-Signature| TARGET["Webhook receiver"]
```

### Money invariants

| Invariant | Enforcement |
| --- | --- |
| No floating-point money | `Numeric(20,4, asdecimal=True)` in DB; Pydantic `Decimal` inputs (floats rejected); `Decimal` arithmetic in Python; JSON money serialized as fixed 4-dp strings |
| Balanced entries | `verify_balanced_lines()` checks `sum(debits) == sum(credits) > 0` before commit |
| Non-negative account balances | `CHECK (balance >= 0 OR is_system = true)` — opening balances debit a system funding account so all entries stay balanced |
| No deadlocks | `SELECT ... FOR UPDATE ORDER BY accounts.id ASC` — both source and destination are locked in deterministic ascending ID order |
| Exactly-once transfers | `Idempotency-Key` header + unique `idempotency_keys.key` storing SHA-256 request hash and cached JSON response; replay returns `200` with `X-Idempotent-Replay: true` |
| Atomicity | Entire transfer (balance update, journal entry, ledger lines, transfer row, webhook delivery row, idempotency response) commits in one DB transaction; any failure rolls back everything including the idempotency reservation |

## Quickstart

### Docker Compose (recommended)

```bash
cp .env.example .env
docker compose up --build -d
```

- Dashboard: <http://localhost:5173>
- API docs (Swagger): <http://localhost:8000/docs>
- Health: <http://localhost:8000/health>
- Metrics: <http://localhost:8000/metrics>

Backend applies `alembic upgrade head` on container start.

### Local development (offline-capable)

```bash
cd backend
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Runs without Postgres/Redis using SQLite + in-memory rate limiter:
DATABASE_URL=sqlite:///./wallet.db INIT_DB_ON_STARTUP=true WEBHOOK_WORKER_ENABLED=false \
  uvicorn app.main:app --reload --reload-dir app --port 8000

# Tests & lint:
pytest --cov=app
ruff check . && ruff format --check .

# Alembic (PostgreSQL or SQLite):
alembic upgrade head
```

Frontend:

```bash
cd frontend
npm install
npm run dev    # proxies /api to localhost:8000
```

Load test:

```bash
BASE_URL=http://localhost:8000 k6 run k6/transfer.js
```

## API reference

All JSON money values are **strings** with exactly four decimals (e.g. `"12.3400"`).

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | DB and rate-limiter backend health |
| `GET` | `/metrics` | Prometheus text-format counters |
| `POST` | `/api/v1/accounts` | Create account (`name`, optional `account_number`, `currency`, `initial_balance`); positive opening balance creates a balanced journal entry against the system funding account |
| `GET` | `/api/v1/accounts` | List accounts with cached balances |
| `POST` | `/api/v1/transfers` | **Requires `Idempotency-Key`** header; creates a balanced debit/credit transfer |
| `GET` | `/api/v1/transfers` | Latest 100 transfers |
| `GET` | `/api/v1/accounts/{id}/ledger` | Ledger lines for an account, newest first |
| `POST` | `/api/v1/reconciliation` | Recompute balances from `ledger_lines`, persist discrepancies |
| `GET` | `/api/v1/reconciliation` | Reconciliation run history |
| `POST` | `/api/v1/webhooks/verify` | Verify `X-Signature` + `X-Timestamp` over the raw body |
| `POST` | `/api/v1/webhooks/events` | Receive a signed event (`event_id`, `event_type`, `data`), deduplicated by `event_id` |
| `GET` | `/api/v1/webhooks/deliveries` | Outbound delivery / retry state |

Example:

```bash
curl -X POST http://localhost:8000/api/v1/accounts \
  -H 'Content-Type: application/json' \
  -d '{"name":"Alice","initial_balance":"250.0000"}'

curl -X POST http://localhost:8000/api/v1/transfers \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: 7b7e99c2-4d9a-4f1e-9a1e-000000000001' \
  -d '{"source_account_id":1,"destination_account_id":2,"amount":"42.5000","currency":"USD"}'
```

### Headers & errors

- `X-Request-ID`: echoed from request or generated; included in responses.
- `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `Retry-After`: sliding-window limiter via Redis Lua script (in-memory fallback if Redis is unreachable).
- `X-Idempotent-Replay: true`: response served from `idempotency_keys` without re-executing the transfer.
- Errors return `{"error": {"code": "...", "message": "..."}}` with codes such as `insufficient_funds` (409), `idempotency_conflict` (409), `account_not_found` (404), `invalid_signature` (401), `signature_expired` (401), `rate_limit_exceeded` (429).

### Webhook signing

`X-Signature: v1=<hex(HMAC_SHA256(secret, f"{timestamp}.{raw_body}"))>` and
`X-Timestamp: <unix_seconds>`. Verification uses `hmac.compare_digest` and rejects
timestamps older/newer than `REPLAY_WINDOW_SECONDS` (default 300). Outbound deliveries
retry with exponential backoff (`2^attempt` seconds) up to `WEBHOOK_MAX_ATTEMPTS`.

## Tools by aspect

| Aspect | Tool / technology | Role in this project |
| --- | --- | --- |
| Language / runtime | Python 3.11–3.12 | Backend services, tests, Alembic migrations; Node 20 for frontend build |
| API framework | FastAPI 0.115 + Uvicorn (standard) | Async ASGI HTTP routes, Pydantic validation, OpenAPI docs, lifespan worker |
| ORM / data access | SQLAlchemy 2.0 (`Mapped`, `select`) | Declarative models, typed sessions, `with_for_update()`, unit-of-work transactions |
| Migrations | Alembic 1.14 | `migrations/versions/0001_initial.py`, `env.py` bound to `Base.metadata` and `Settings` |
| Database | PostgreSQL 16 (`psycopg[binary]` 3) | Durable `Numeric(20,4)` ledger, FK/check constraints, row-level `FOR UPDATE` locks |
| Cache / rate limiting | Redis 7 (`redis` 5) | Atomic Lua sliding-window ZSET limiter; automatic in-memory fallback offline |
| Sync / locking | `SELECT ... FOR UPDATE ORDER BY accounts.id ASC` + DB transactions | Deadlock-free deterministic lock acquisition; single-transaction atomic commit/rollback |
| Idempotency | `Idempotency-Key` + unique `idempotency_keys` table + SHA-256 request hash | Replay cached responses, reject conflicting payloads, rollback reservation on business failure |
| Security / signing | `hmac` + `hashlib.sha256` + `hmac.compare_digest` | `X-Signature` / `X-Timestamp` HMAC webhook signing, constant-time verification, replay window |
| Validation / settings | Pydantic v2 + pydantic-settings + python-dotenv | Decimal-only input validation, `.env` configuration, fixed 4-dp string serialization |
| Testing | pytest + pytest-cov + FastAPI `TestClient` + httpx `MockTransport` | Invariant, idempotency, lock-order SQL, rate-limit, HMAC, reconciliation, webhook tests |
| Load testing | k6 | `k6/transfer.js` account seeding, concurrent transfers, p95 latency / error-rate thresholds |
| Linting / types | Ruff (E, F, I, UP, B) + TypeScript strict (`tsc --noEmit`) | Backend lint/format gate and frontend static type checking |
| Frontend | React 18 + TypeScript + Vite 6 + Tailwind CSS 3 + TanStack Query 5 + Recharts 2 | Dashboard for accounts, transfers, ledger, reconciliation with live charts |
| Observability | Prometheus text `/metrics` counters + `X-Request-ID` + `X-Process-Time-Ms` + `/health` | Request, transfer, reconciliation and webhook counters; per-request tracing header |
| CI/CD | GitHub Actions | `lint`, `test` (with coverage), `build` (Alembic, frontend, compose validation) |
| Containerization | Docker + Docker Compose (nginx:alpine static frontend proxy) | Reproducible postgres/redis/backend/frontend stack, healthchecks, named volume |

## Testing & SQLite caveat

`tests/conftest.py` uses a temporary SQLite database so `pytest` runs with zero external
services. SQLite does not support row-level `FOR UPDATE`; SQLAlchemy's SQLite dialect
silently omits the clause. The PostgreSQL lock clause and deterministic ordering are
therefore verified directly by compiling the lock statement against the PostgreSQL
dialect in `tests/test_ledger.py::test_lock_ordering_is_deterministic_and_uses_for_update`.
Run against PostgreSQL for true concurrency coverage (e.g. with `k6/transfer.js`).

The SQLite engine also enables explicit `BEGIN` and `PRAGMA foreign_keys=ON` so that
SAVEPOINT-based idempotency reservations and FK constraints behave identically to PostgreSQL.
