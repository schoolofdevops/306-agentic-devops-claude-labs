# Northstar Commerce

A small online shop made of two services:

| Service | Language | Port | What it does |
|---|---|---|---|
| `orders-api` | Python 3.12 or 3.13, FastAPI | 8080 | takes orders, stores them in PostgreSQL, serves a small web dashboard |
| `inventory-api` | Go 1.25, chi | 8081 | product catalogue and stock; has a test hook to inject latency and errors |

`orders-api` calls `inventory-api` to check and reserve stock, and needs a PostgreSQL 16 database.

This repository holds the application only. There is no container, deployment, pipeline, infrastructure or
monitoring code yet.

## Run it on your machine

You need Python 3.12 or 3.13, Go 1.25 and a PostgreSQL 16 database you can reach.

```bash
# inventory-api
cd inventory-api
go run ./cmd/server            # listens on :8081

# orders-api, in a second terminal
cd orders-api
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=postgresql+asyncpg://orders:orders@localhost:5432/orders
python -m src.migrate          # creates or updates the database schema
uvicorn src.main:app --port 8080
```

Open http://localhost:8080 for the dashboard.

## Configuration

`orders-api` reads environment variables: `DATABASE_URL`, `INVENTORY_API_URL`, `INVENTORY_API_KEY`,
`RETRY_COUNT`, `RETRY_DELAY_MS`, `TIMEOUT_MS`, `APP_VERSION`, `LOG_LEVEL`, `PORT`.
`inventory-api` reads `PORT`, `DATA_PATH`, `APP_VERSION` and the `FAULT_*` variables.

## Health

- `GET /healthz`: the process is up.
- `GET /readyz` (orders-api): ready only when the database schema is migrated and inventory-api answers.

## Tests

```bash
cd orders-api && python -m pytest -q
cd inventory-api && go test ./...
```

## Database changes

SQL files in `orders-api/migrations/` are applied in order by `python -m src.migrate`, once each. The service
will not report ready until the schema is at the version it needs.

## Test hook in inventory-api

`POST /admin/faults` with `{"enabled": true, "error_rate": 0.3}` makes inventory-api fail a share of requests;
`DELETE /admin/faults` turns it off. It is there for testing how orders-api behaves when its dependency fails.

## Known limits

- **inventory-api with more than 1 replica**: stock is in-memory data loaded from `DATA_PATH`, so each pod has its own copy and a reservation on one pod is not seen by the other. Prod runs 2 replicas (see `deploy/charts/inventory-api/values-prod.yaml`); this is accepted for now. Removing the limit needs shared storage for stock.
