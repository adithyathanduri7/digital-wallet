# Digital Wallet & Double-Entry Ledger

[![CI](https://github.com/adithyathanduri7/digital-wallet/actions/workflows/ci.yml/badge.svg)](https://github.com/adithyathanduri7/digital-wallet/actions/workflows/ci.yml)

A double-entry digital wallet built with FastAPI, SQLAlchemy, and React.
Create accounts, move money with idempotent transfers, verify balances with reconciliation,
and browse the ledger from a simple dashboard.

**Author:** Thanduri Adithya ([@adithyathanduri7](https://github.com/adithyathanduri7))

**Project showcase:** https://adithyathanduri7.github.io/digital-wallet/ (static overview with architecture and verified API output; the full app runs locally as described below)

## Contents

- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Getting Started](#getting-started)
- [API reference](#api-reference)
- [Project Structure](#project-structure)
- [Design](#design)
- [Tools by aspect](#tools-by-aspect)
- [Troubleshooting](#troubleshooting)
- [Roadmap](#roadmap)
- [Author](#author)
- [Contributing](#contributing)

## Overview

I built this as a hands-on project to get money handling right: account creation,
decimal-only balances, idempotent transfers, append-only journal entries, balance
reconciliation, signed webhooks, and rate limiting — plus a small React dashboard to
see everything happen.

Every movement of money is recorded as a balanced `JournalEntry` with two `LedgerLine`
rows (one debit, one credit, equal `Numeric(20,4)` amounts). `accounts.balance` is a
cached convenience value that reconciliation can always verify against the ledger.

The code is split into two folders — `backend/` for the Python API and `frontend/` for
the React UI — so each side is easy to find and work on.

## Features

| Feature | Description |
| --- | --- |
| Account management | Create and list accounts with ISO-4217 currencies and 4-decimal balances; opening balances create a balanced entry against a system funding account. |
| Double-entry ledger | Every transfer writes one balanced `JournalEntry` and two `LedgerLine` rows; debit sum always equals credit sum. |
| Idempotent transfers | `Idempotency-Key` header + SHA-256 request hash caches responses; replays return `200` with `X-Idempotent-Replay: true`, conflicting payloads return `409`. |
| Deadlock-free locking | Source and destination accounts are locked with `SELECT ... FOR UPDATE` in ascending ID order inside one transaction. |
| No floating-point money | `Numeric(20,4)` in the database, Pydantic `Decimal` validation (floats rejected), JSON serialized as fixed 4-decimal strings. |
| Reconciliation | Recomputes balances from `ledger_lines`, persists run history and any discrepancies. |
| Rate limiting | Redis Lua sliding-window limiter with an automatic in-memory fallback when Redis is offline. |
| Signed webhooks | HMAC-SHA256 `X-Signature` / `X-Timestamp` verification with replay window, plus durable outbound delivery with exponential-backoff retries. |
| Observability | `/health`, Prometheus text `/metrics`, `X-Request-ID`, and `X-Process-Time-Ms` on every response. |
| Interactive docs | FastAPI Swagger UI at `/docs` and OpenAPI schema at `/openapi.json`. |
| Separated layers | Backend code, migrations, and tests live apart from the React/Vite frontend. |

## Architecture

```text
digital-wallet/
├── backend/    →  FastAPI app, SQLAlchemy models, Alembic migrations, tests
└── frontend/   →  React + TypeScript dashboard (Vite, Tailwind, TanStack Query, Recharts)
```

| Layer | Contents | Responsibility |
| --- | --- | --- |
| `backend/` | `app/`, `migrations/`, `tests/`, `requirements.txt`, `pyproject.toml`, `Dockerfile` | API routes, ledger invariants, rate limiter, webhooks, reconciliation, database migrations |
| `frontend/` | `src/`, `index.html`, `package.json`, `vite.config.ts`, `tailwind.config.js`, `Dockerfile` | Accounts, transfers, ledger explorer, reconciliation dashboard; proxies `/api` to `:8000` |

The React app calls the FastAPI backend over HTTP; there is no separate backend framework
or Node.js requirement to run the API itself.

### Money flow

```mermaid
flowchart LR
  UI["React + Vite dashboard<br/>TanStack Query · Recharts"] -->|HTTP /api/v1| API["FastAPI app<br/>request-id · rate limit · CORS"]
  API --> LEDGER["ledger.py<br/>Decimal-only double-entry<br/>SELECT ... FOR UPDATE (id ASC)"]
  API --> RECON["reconciliation.py"]
  API --> SEC["security.py<br/>HMAC-SHA256 + replay window"]
  API --> WH["webhooks.py<br/>signed dispatcher + backoff"]
  LEDGER --> DB[("PostgreSQL 16 (or SQLite offline)")]
  RECON --> DB
  WH --> DB
  API --> REDIS[("Redis 7<br/>Lua sliding-window limiter")]
  REDIS -. offline fallback .-> MEM["in-memory limiter"]
  WH -->|X-Signature| TARGET["Webhook receiver"]
```

### Money invariants

| Invariant | Enforcement |
| --- | --- |
| No floating-point money | `Numeric(20,4, asdecimal=True)` in DB; Pydantic `Decimal` inputs (floats rejected); `Decimal` arithmetic in Python; JSON money serialized as fixed 4-dp strings |
| Balanced entries | `verify_balanced_lines()` checks `sum(debits) == sum(credits) > 0` before commit |
| Non-negative balances | `CHECK (balance >= 0 OR is_system = true)` — opening balances debit a system funding account so all entries stay balanced |
| No deadlocks | `SELECT ... FOR UPDATE ORDER BY accounts.id ASC` — both accounts locked in deterministic ascending ID order |
| Exactly-once transfers | `Idempotency-Key` header + unique `idempotency_keys.key` storing SHA-256 request hash and cached JSON response |
| Atomicity | Balance update, journal entry, ledger lines, transfer row, webhook delivery row, and idempotency response commit in one DB transaction; any failure rolls back everything |

## Tech Stack

| Area | Technology |
| --- | --- |
| Language | Python 3.11+ (3.14 verified locally) · TypeScript 5 |
| API framework | FastAPI + Uvicorn (`uvicorn[standard]`) |
| Data access | SQLAlchemy 2.0 (`Mapped`, `select`), Alembic migrations |
| Database | SQLite (offline default) · PostgreSQL 16 via `psycopg[binary]` 3 (production) |
| Rate limiting | Redis 7 Lua sliding-window ZSET + in-memory fallback |
| Validation & settings | Pydantic v2, pydantic-settings, python-dotenv |
| Frontend | React 18, Vite 6, Tailwind CSS 3, TanStack Query 5, Recharts 2 |
| Testing & linting | pytest, pytest-cov, FastAPI `TestClient`, Ruff, `tsc --noEmit` |
| Containers | Docker + Docker Compose, nginx:alpine static frontend proxy |

## Getting Started

### Prerequisites

- Python 3.11+ and Git
- Node.js 20 LTS (optional — only for the React dashboard)
- PostgreSQL 16 and Redis 7 (optional — SQLite and in-memory fallback work offline)

### 1. Clone the repository

```bash
git clone https://github.com/adithyathanduri7/digital-wallet.git
cd digital-wallet
```

### 2. Create and activate a virtual environment

Windows (PowerShell):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

> If `Activate.ps1` is blocked by PowerShell's execution policy, don't activate it — just
> call `.\.venv\Scripts\python.exe` directly as shown below.

macOS / Linux:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Start the API

SQLite tables are created automatically on startup, so no database setup is needed:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --reload-dir app
```

macOS / Linux:

```bash
uvicorn app.main:app --reload --reload-dir app
```

- Interactive docs: <http://127.0.0.1:8000/docs>
- Health: <http://127.0.0.1:8000/health>
- Metrics: <http://127.0.0.1:8000/metrics>

`--reload-dir app` limits auto-reload to `app/` so writes inside `.venv` never cause restart loops.

### 4. Try a transfer in Swagger

1. `POST /api/v1/accounts` → `{"name":"Alice","account_number":"ACCT-ALICE","currency":"USD","initial_balance":"100.0000"}` → note the returned `id`.
2. `POST /api/v1/accounts` → `{"name":"Bob","account_number":"ACCT-BOB","currency":"USD"}` → note the returned `id`.
3. `POST /api/v1/transfers` with header `Idempotency-Key: test-1` → `{"source_account_id":2,"destination_account_id":3,"amount":"25.5000","currency":"USD"}`.
4. `GET /api/v1/accounts` → Alice `74.5000`, Bob `25.5000`. Calling the transfer again with the same key returns `200` + `X-Idempotent-Replay: true` without debiting twice.

### 5. Run the frontend (optional)

```bash
cd frontend
npm install
npm run dev    # proxies /api to http://localhost:8000
```

Open <http://localhost:5173>.

### 6. Run the test suite

```bash
cd backend
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
python -m alembic upgrade head
```

## API reference

All JSON money values are **strings** with exactly four decimals (e.g. `"12.3400"`).

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | DB and rate-limiter backend health |
| `GET` | `/metrics` | Prometheus text-format counters |
| `POST` | `/api/v1/accounts` | Create account (`name`, optional `account_number`, `currency`, `initial_balance`) |
| `GET` | `/api/v1/accounts` | List accounts with cached balances |
| `POST` | `/api/v1/transfers` | **Requires `Idempotency-Key`** header; creates a balanced debit/credit transfer |
| `GET` | `/api/v1/transfers` | Latest 100 transfers |
| `GET` | `/api/v1/accounts/{id}/ledger` | Ledger lines for an account, newest first |
| `POST` | `/api/v1/reconciliation` | Recompute balances from `ledger_lines`, persist discrepancies |
| `GET` | `/api/v1/reconciliation` | Reconciliation run history |
| `POST` | `/api/v1/webhooks/verify` | Verify `X-Signature` + `X-Timestamp` over the raw body |
| `POST` | `/api/v1/webhooks/events` | Receive a signed event (`event_id`, `event_type`, `data`), deduplicated by `event_id` |
| `GET` | `/api/v1/webhooks/deliveries` | Outbound delivery / retry state |

### Headers & errors

- `X-Request-ID`: echoed from request or generated; included in responses.
- `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `Retry-After`: sliding-window limiter (Redis Lua or in-memory fallback).
- `X-Idempotent-Replay: true`: response served from `idempotency_keys` without re-executing the transfer.
- Errors return `{"error": {"code": "...", "message": "..."}}` with codes such as `insufficient_funds` (409), `idempotency_conflict` (409), `account_not_found` (404), `invalid_signature` (401), `signature_expired` (401), `rate_limit_exceeded` (429).

### Webhook signing

`X-Signature: v1=<hex(HMAC_SHA256(secret, f"{timestamp}.{raw_body}"))>` and
`X-Timestamp: <unix_seconds>`. Verification uses `hmac.compare_digest` and rejects
timestamps outside `REPLAY_WINDOW_SECONDS` (default 300). Outbound deliveries retry with
exponential backoff (`2^attempt` seconds) up to `WEBHOOK_MAX_ATTEMPTS`.

## Project Structure

```text
digital-wallet/
│
├── backend/                          # ── BACKEND ──────────────────
│   ├── requirements.txt              # Python dependencies
│   ├── pyproject.toml                # Ruff + pytest configuration
│   ├── alembic.ini                   # Alembic configuration
│   ├── Dockerfile
│   │
│   ├── app/                          # FastAPI application
│   │   ├── config.py                 # pydantic-settings (env / .env)
│   │   ├── db.py                     # Engine, SessionLocal, Base, SQLite PRAGMAs
│   │   ├── models.py                 # Account, JournalEntry, LedgerLine, Transfer, ...
│   │   ├── schemas.py                # Pydantic v2 request/response models
│   │   ├── errors.py                 # Structured error responses
│   │   ├── ledger.py                 # Double-entry transfer + FOR UPDATE + idempotency
│   │   ├── reconciliation.py         # Balance recomputation and discrepancy checks
│   │   ├── rate_limit.py             # Redis Lua sliding window + memory fallback
│   │   ├── security.py               # HMAC signing/verification
│   │   ├── webhooks.py               # Signed delivery dispatcher + retries
│   │   ├── metrics.py                # Prometheus counters
│   │   └── main.py                   # Routes, middleware, lifespan
│   │
│   ├── migrations/                   # Alembic env + 0001_initial
│   └── tests/                        # 20 pytest tests (ledger, locks, rate limit, HMAC, reconciliation)
│
├── frontend/                         # ── FRONTEND ─────────────────
│   ├── index.html
│   ├── package.json
│   ├── vite.config.ts
│   ├── tailwind.config.js
│   ├── tsconfig.json
│   ├── Dockerfile
│   ├── nginx.conf
│   └── src/
│       ├── main.tsx
│       ├── App.tsx
│       ├── api.ts                    # Typed API client + idempotency key generator
│       ├── types.ts
│       ├── index.css
│       └── components/
│           ├── AccountsPanel.tsx
│           ├── TransfersPanel.tsx
│           ├── LedgerPanel.tsx
│           ├── ReconciliationPanel.tsx
│           └── Panel.tsx
├── .github/workflows/ci.yml      Pytest, Ruff, and compileall on push / PR
├── .gitignore
└── README.md
```

## Design

I kept the dashboard simple: a dark sidebar, neutral surfaces, fixed-4-decimal money
values, and Recharts views of balances and ledger activity. TanStack Query handles
caching and refreshes the data after each mutation.

## Tools by aspect

| Aspect | Tool / technology | Role in this project |
| --- | --- | --- |
| Language / runtime | Python 3.11+ · TypeScript 5 | Backend services, tests, Alembic migrations; frontend UI |
| API framework | FastAPI + Uvicorn (standard) | Async ASGI HTTP routes, Pydantic validation, OpenAPI docs, lifespan worker |
| ORM / data access | SQLAlchemy 2.0 (`Mapped`, `select`) | Declarative models, typed sessions, `with_for_update()`, unit-of-work transactions |
| Migrations | Alembic 1.14 | `migrations/versions/0001_initial.py`, `env.py` bound to `Base.metadata` and `Settings` |
| Database | PostgreSQL 16 (`psycopg[binary]` 3), SQLite | Durable `Numeric(20,4)` ledger, FK/check constraints, row-level `FOR UPDATE` locks; SQLite offline default |
| Cache / rate limiting | Redis 7 (`redis` 5) | Atomic Lua sliding-window ZSET limiter; automatic in-memory fallback offline |
| Sync / locking | `SELECT ... FOR UPDATE ORDER BY accounts.id ASC` + DB transactions | Deadlock-free deterministic lock acquisition; single-transaction atomic commit/rollback |
| Idempotency | `Idempotency-Key` + unique `idempotency_keys` table + SHA-256 request hash | Replay cached responses, reject conflicting payloads, rollback reservation on business failure |
| Security / signing | `hmac` + `hashlib.sha256` + `hmac.compare_digest` | `X-Signature` / `X-Timestamp` HMAC webhook signing, constant-time verification, replay window |
| Validation / settings | Pydantic v2 + pydantic-settings + python-dotenv | Decimal-only input validation, `.env` configuration, fixed 4-dp string serialization |
| Testing | pytest + pytest-cov + FastAPI `TestClient` + httpx `MockTransport` | Invariant, idempotency, lock-order SQL, rate-limit, HMAC, reconciliation, webhook tests |
| Linting / types | Ruff (E, F, I, UP, B) + TypeScript strict (`tsc --noEmit`) | Backend lint/format gate and frontend static type checking |
| Frontend | React 18 + TypeScript + Vite 6 + Tailwind CSS 3 + TanStack Query 5 + Recharts 2 | Dashboard for accounts, transfers, ledger, reconciliation with live charts |
| Observability | Prometheus text `/metrics` counters + `X-Request-ID` + `X-Process-Time-Ms` + `/health` | Request, transfer, reconciliation and webhook counters; per-request tracing header |
| Containerization | Docker + Docker Compose (nginx:alpine static frontend proxy) | Reproducible postgres/redis/backend/frontend stack, healthchecks, named volume |

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `ModuleNotFoundError: No module named 'fastapi'` | Install dependencies: `.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt` and always run via `.\.venv\Scripts\python.exe -m ...`. |
| `Activate.ps1 cannot be loaded because running scripts is disabled` | PowerShell execution policy is Restricted. Skip activation and call `.\.venv\Scripts\python.exe` directly. |
| `OSError: [WinError 4551] An Application Control policy has blocked this file` (`psycopg_binary`) | Windows blocked the PostgreSQL binary DLL. Keep the SQLite default `DATABASE_URL=sqlite:///./wallet.db`; PostgreSQL runs in Docker/Linux. |
| `cd : Cannot find path ...\backend\backend` | You are already inside `backend/`; don't `cd backend` a second time. |
| Repeated `WatchFiles detected changes in '.venv\...'` restarts | Use `--reload-dir app` so Uvicorn watches only `app/`. |
| `422 For 'Idempotency-Key': Required field is not provided` | Set the `Idempotency-Key` header when calling `POST /api/v1/transfers`. |
| `409 duplicate_account_number` | That `account_number` already exists — use a new one or call `GET /api/v1/accounts`. |
| `422 same_account_transfer` | Source and destination account IDs must differ. |
| `422` on `amount` | Send money as a decimal string like `"25.5000"` or an integer, never a JSON float. |
| `ModuleNotFoundError: No module named 'app'` | Run `python -m pytest` / `python -m uvicorn` from inside `backend/`. |

## Roadmap

- Multi-currency FX conversion with locked exchange rates
- Double-entry journal export and audit trail search
- Scheduled and batch payouts
- Role-based API keys and per-tenant ledger isolation
- WebSocket / SSE live balance updates
- Deployment guide (Render / Railway / Fly.io)

## Author

**Thanduri Adithya** — [@adithyathanduri7](https://github.com/adithyathanduri7)

Built as a personal learning project to explore ledger correctness, database locking,
idempotency, and full-stack API design.

## Contributing

This is my personal project, and I'm happy to get suggestions or bug reports. Open an
issue if something breaks or if there's a feature you'd like to see. If you want to
contribute code, fork the repo, make your change on a branch, and send a pull request —
please run `python -m pytest` and `python -m ruff check .` from `backend/` first.
