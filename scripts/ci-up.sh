#!/usr/bin/env bash
# Start postgres, inventory-api and orders-api from the CI images on the host network, migrate, wait until ready.
set -euo pipefail
docker run -d --name postgres --network host -e POSTGRES_USER=orders -e POSTGRES_PASSWORD=orders \
  -e POSTGRES_DB=orders postgres:16-alpine >/dev/null
for i in $(seq 1 30); do docker exec postgres pg_isready -U orders >/dev/null 2>&1 && break; sleep 1; done
docker run -d --name inventory-api --network host northstar/inventory-api:ci >/dev/null
DB="postgresql+asyncpg://orders:orders@127.0.0.1:5432/orders"
docker run --rm --network host -e DATABASE_URL="$DB" northstar/orders-api:ci python -m src.migrate
docker run -d --name orders-api --network host -e DATABASE_URL="$DB" -e INVENTORY_API_URL=http://127.0.0.1:8081 \
  northstar/orders-api:ci >/dev/null
for i in $(seq 1 60); do
  [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/readyz)" = "200" ] && { echo "application ready"; exit 0; }
  sleep 1
done
echo "application did not become ready"; docker logs orders-api; exit 1
