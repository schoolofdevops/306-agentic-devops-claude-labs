import { test } from "node:test";
import assert from "node:assert/strict";
import type { AddressInfo } from "node:net";
import { createApi } from "../src/api.js";
import { loadConfig } from "../src/config.js";
import { MemoryQueue } from "./memory-queue.js";

async function withApi(queue: MemoryQueue, env: Record<string, string>, fn: (base: string) => Promise<void>) {
  const server = createApi(queue, loadConfig(env));
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  try {
    await fn(`http://127.0.0.1:${port}`);
  } finally {
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
}

const post = (base: string, body: unknown) =>
  fetch(`${base}/deliveries`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });

test("a valid delivery is queued and answered with 202 and its id", async () => {
  const queue = new MemoryQueue();
  await withApi(queue, {}, async (base) => {
    const res = await post(base, { url: "https://partner.example/hooks", payload: { order: 17 } });
    assert.equal(res.status, 202);
    const body = (await res.json()) as { id: string };
    assert.match(body.id, /^[0-9a-f-]{36}$/);
    assert.equal(queue.pending.length, 1);
    assert.equal(queue.pending[0].url, "https://partner.example/hooks");
    assert.deepEqual(queue.pending[0].payload, { order: 17 });
    assert.equal(queue.pending[0].attempts, 0);
  });
});

test("a delivery without a valid http(s) url is refused with 400", async () => {
  const queue = new MemoryQueue();
  await withApi(queue, {}, async (base) => {
    for (const body of [{ payload: {} }, { url: "ftp://x.example/a", payload: {} }, { url: "not a url", payload: {} }]) {
      const res = await post(base, body);
      assert.equal(res.status, 400, JSON.stringify(body));
    }
    assert.equal(queue.pending.length, 0);
  });
});

test("a body that is not JSON is refused with 400", async () => {
  const queue = new MemoryQueue();
  await withApi(queue, {}, async (base) => {
    const res = await fetch(`${base}/deliveries`, { method: "POST", body: "{nope" });
    assert.equal(res.status, 400);
  });
});

test("a target outside RELAY_ALLOWED_HOSTS is refused with 403", async () => {
  const queue = new MemoryQueue();
  await withApi(queue, { RELAY_ALLOWED_HOSTS: "partner.example, hooks.example" }, async (base) => {
    assert.equal((await post(base, { url: "https://evil.example/x", payload: {} })).status, 403);
    assert.equal((await post(base, { url: "https://hooks.example/x", payload: {} })).status, 202);
    assert.equal(queue.pending.length, 1);
  });
});

test("a queue that cannot be reached gives 503, and readyz says so", async () => {
  const queue = new MemoryQueue();
  queue.healthy = false;
  queue.enqueue = async () => {
    throw new Error("connection refused");
  };
  await withApi(queue, {}, async (base) => {
    assert.equal((await post(base, { url: "https://partner.example/hooks", payload: {} })).status, 503);
    assert.equal((await fetch(`${base}/readyz`)).status, 503);
    assert.equal((await fetch(`${base}/healthz`)).status, 200);
  });
});

test("stats reports the queue counts", async () => {
  const queue = new MemoryQueue();
  await withApi(queue, {}, async (base) => {
    await post(base, { url: "https://partner.example/hooks", payload: {} });
    const res = await fetch(`${base}/stats`);
    assert.equal(res.status, 200);
    assert.deepEqual(await res.json(), { pending: 1, processing: 0, retrying: 0, dead: 0 });
  });
});

test("an unknown route is 404", async () => {
  await withApi(new MemoryQueue(), {}, async (base) => {
    assert.equal((await fetch(`${base}/nope`)).status, 404);
  });
});

test("/metrics counts a success and a refusal under their route template and status", async () => {
  const count = (text: string, status: string) =>
    Number(text.match(new RegExp(`http_requests_total\\{method="POST",route="/deliveries",status="${status}"\\} (\\d+)`))?.[1]);
  await withApi(new MemoryQueue(), {}, async (base) => {
    const before = await (await fetch(`${base}/metrics`)).text();
    await post(base, { url: "https://partner.example/hooks", payload: {} });
    await post(base, { url: "not a url", payload: {} });
    const after = await (await fetch(`${base}/metrics`)).text();
    assert.equal(count(after, "202") - count(before, "202"), 1);
    assert.equal(count(after, "400") - count(before, "400"), 1);
    assert.ok(count(after, "503") >= 0, "the 503 series exists at 0 before the first error");
    assert.match(after, /http_request_duration_seconds_count\{method="POST",route="\/deliveries"\}/);
  });
});
