# k6 load test — concurrent transfers

Generates `ACCOUNT_COUNT` funded accounts in `setup()` and then hammers
`POST /api/v1/transfers` with a unique `Idempotency-Key` per `(VU, iteration)`.

## Run

```bash
# Against docker compose
BASE_URL=http://localhost:8000 k6 run k6/transfer.js

# Against a local uvicorn server with a lighter profile
BASE_URL=http://localhost:8000 ACCOUNT_COUNT=10 k6 run --vus 10 --duration 30s k6/transfer.js
```

Environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `BASE_URL` | `http://localhost:8000` | API base URL |
| `ACCOUNT_COUNT` | `20` | Number of accounts created in `setup()` |

## Thresholds

- `http_req_duration` p95 < 500 ms
- `http_req_failed` rate < 1 %
- `checks` rate > 99 %

## Notes

- Raising `RATE_LIMIT_PER_MINUTE` in `.env` is recommended for high-VU runs; 429 responses
  are honoured with `Retry-After` backoff rather than counted as application errors
  (they still affect `checks`).
- Every transfer creates a balanced journal entry and a durable webhook delivery row,
  so sustained runs also exercise the reconciliation and webhook tables.
- Run `POST /api/v1/reconciliation` afterwards: `discrepancy_count` must be `0` even
  under concurrent load (account rows are locked in ascending ID order with
  `SELECT ... FOR UPDATE`).
