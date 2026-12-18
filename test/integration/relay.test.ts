// Integration tests: they call the RUNNING relay (api, worker and Redis from compose.yaml) over HTTP.
// RELAY_URL is the api, for example http://127.0.0.1:3001. They are skipped when it is not set.
// The last test stops Redis with `docker compose -p $COMPOSE_PROJECT stop redis`; it is skipped without COMPOSE_PROJECT.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";

const base = process.env.RELAY_URL;
const project = process.env.COMPOSE_PROJECT;
const skip = base ? false : "RELAY_URL is not set";

// Every call has a time limit: an api that hangs is a failure, not a test that never ends.
const call = (path: string, init?: RequestInit) => fetch(`${base}${path}`, { ...init, signal: AbortSignal.timeout(5_000) });
const post = (body: unknown) =>
  call("/deliveries", { method: "POST", headers: { "content-type": "application/json" }, body: typeof body === "string" ? body : JSON.stringify(body) });
const stats = async () => (await (await call("/stats")).json()) as Record<string, number>;
const total = (s: Record<string, number>) => Object.values(s).reduce((a, b) => a + b, 0);

test("a delivery is accepted with 202 and an id", { skip }, async () => {
  const res = await post({ url: "http://relay-api:3000/healthz", payload: { n: 1 } });
  assert.equal(res.status, 202);
  assert.match(((await res.json()) as { id: string }).id, /^[0-9a-f-]{36}$/);
});

test("a delivery is counted and the worker takes it to the end: a target that answers 4xx lands on the dead-letter list", { skip }, async () => {
  const before = await stats();
  // POST /healthz answers 404 in the api itself: not retried, dead at once.
  assert.equal((await post({ url: "http://relay-api:3000/healthz", payload: { n: 2 } })).status, 202);
  const deadline = Date.now() + 20_000;
  let now = await stats();
  while (now.dead <= before.dead && Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 500));
    now = await stats();
  }
  assert.ok(now.dead > before.dead, `dead stayed ${now.dead}: the worker did not take the delivery (${JSON.stringify(now)})`);
});

test("a body that is not JSON, a URL that is not http(s) and a missing URL are refused with 400, and nothing is queued", { skip }, async () => {
  const before = total(await stats());
  assert.equal((await post("not json")).status, 400);
  assert.equal((await post({ url: "ftp://partner.example/x", payload: 1 })).status, 400);
  assert.equal((await post({ payload: 1 })).status, 400);
  assert.equal(total(await stats()), before);
});

test("liveness and readiness answer while Redis is up", { skip }, async () => {
  assert.equal((await call("/healthz")).status, 200);
  assert.equal((await call("/readyz")).status, 200);
});

test("when Redis is down the api says 503 and does not hide it", { skip: skip || (project ? false : "COMPOSE_PROJECT is not set") }, async () => {
  const compose = (...args: string[]) => execFileSync("docker", ["compose", "-p", project!, ...args], { stdio: "inherit" });
  compose("stop", "redis");
  try {
    assert.equal((await call("/readyz")).status, 503);
    assert.equal((await post({ url: "https://partner.example/hooks", payload: 1 })).status, 503);
  } finally {
    compose("start", "redis");
  }
});
