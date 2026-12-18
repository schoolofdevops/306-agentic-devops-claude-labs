# relay

A webhook relay. Other services hand it a delivery (a target URL and a JSON payload) over HTTP; it queues the
delivery in Redis and a separate worker process posts it to the target, retrying with a growing delay when the target
fails, and keeping what still fails after the last attempt on a dead-letter list.

Two processes from one code base:

| Process | Start | What it does |
|---|---|---|
| api | `npm run start:api` | `POST /deliveries` queues a delivery and answers `202 {"id": ...}`; `GET /healthz`, `GET /readyz` (checks Redis), `GET /stats` (queue counts) |
| worker | `npm run start:worker` | takes deliveries from the queue and posts them; no HTTP server |

```bash
npm ci
npm test                      # builds (TypeScript to dist/) and runs the unit tests
REDIS_URL=redis://localhost:6379 npm test   # also runs the Redis queue test
npm run build && npm run start:api
```

```bash
curl -X POST localhost:3000/deliveries -H 'content-type: application/json' \
  -d '{"url": "https://partner.example/hooks/orders", "payload": {"order": 17}}'
```

## Settings (environment)

| Variable | Default | Used by |
|---|---|---|
| `PORT` | `3000` | api |
| `REDIS_URL` | `redis://localhost:6379` | both |
| `RELAY_QUEUE` | `relay` | both: the prefix of the Redis keys |
| `RELAY_ALLOWED_HOSTS` | (empty: any host) | api: comma-separated target hosts it accepts |
| `RELAY_SIGNING_SECRET` | (unset: no signature) | worker: signs each body, header `x-relay-signature: sha256=<hmac>` |
| `MAX_ATTEMPTS` | `5` | worker |
| `BACKOFF_BASE_MS`, `BACKOFF_MAX_MS` | `1000`, `60000` | worker: the delay doubles after each failed attempt, up to the maximum |
| `DELIVERY_TIMEOUT_MS` | `10000` | worker: one attempt's time limit |
| `WORKER_ID` | the host name | worker: names the list holding the delivery it is working on |

A 2xx answer is a delivery. A 5xx, 408, 429, a timeout or a refused connection is tried again; any other 4xx goes to
the dead-letter list at once. On SIGTERM the worker finishes the delivery it holds and exits. A worker that is killed
mid-delivery leaves it in `relay:processing:<WORKER_ID>`, and puts it back on the queue when a worker with the same id
starts.

Redis keys: `relay:pending` (list), `relay:processing:<worker>` (list), `relay:retry` (sorted set, by due time),
`relay:dead` (list).
