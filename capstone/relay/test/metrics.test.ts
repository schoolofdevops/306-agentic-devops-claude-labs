import { test } from "node:test";
import assert from "node:assert/strict";
import type { AddressInfo } from "node:net";
import { Registry } from "prom-client";
import { createMetricsServer, exportBacklog } from "../src/metrics.js";
import { Worker } from "../src/worker.js";
import { loadConfig } from "../src/config.js";
import { MemoryQueue } from "./memory-queue.js";
import type { Job } from "../src/queue.js";

const job = (id: string): Job => ({ id, url: "https://partner.example/h", payload: {}, attempts: 0, createdAt: 0 });

// Keep this test first in the file: the registry is shared by the tests below, and this one needs it untouched.
test("a worker that has delivered nothing already exposes every result at 0, so the canary's error ratio has data", async () => {
  const server = createMetricsServer();
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const text = await (await fetch(`http://127.0.0.1:${(server.address() as AddressInfo).port}/metrics`)).text();
    for (const result of ["delivered", "retried", "rejected", "dead"])
      assert.match(text, new RegExp(`relay_deliveries_total\\{result="${result}"\\} 0\n`));
  } finally {
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});

test("the worker's /metrics tells a delivery, a retry, a partner's 4xx and an exhausted delivery apart", async () => {
  const queue = new MemoryQueue();
  const results = [
    { result: "delivered", status: 200, detail: "" },
    { result: "retry", status: 503, detail: "HTTP 503" },
    { result: "rejected", status: 410, detail: "HTTP 410" },
  ] as const;
  let n = 0;
  const worker = new Worker(queue, loadConfig({ MAX_ATTEMPTS: "1" }), { deliver: async () => results[n++], log: () => {} });
  for (const id of ["a", "b", "c"]) await queue.enqueue(job(id));
  while (await worker.runOnce(0)) {}

  const server = createMetricsServer();
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const text = await (await fetch(`http://127.0.0.1:${(server.address() as AddressInfo).port}/metrics`)).text();
    assert.match(text, /relay_deliveries_total\{result="delivered"\} 1/);
    assert.match(text, /relay_deliveries_total\{result="rejected"\} 1/);
    // MAX_ATTEMPTS=1: the 503 has no retry left, so it is dead, not retried.
    assert.match(text, /relay_deliveries_total\{result="dead"\} 1/);
    assert.match(text, /relay_deliveries_total\{result="retried"\} 0/);
    assert.match(text, /relay_delivery_attempt_duration_seconds_count 3/);
  } finally {
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});

test("with no worker running, the api's backlog gauges show the waiting delivery and its age; empty reads 0", async () => {
  const queue = new MemoryQueue();
  const registry = new Registry();
  exportBacklog(queue, registry, () => 100_000);
  assert.match(await registry.metrics(), /relay_backlog_oldest_age_seconds 0\n/);

  await queue.enqueue({ ...job("a"), createdAt: 40_000 });
  await queue.enqueue({ ...job("b"), createdAt: 90_000 });
  const text = await registry.metrics();
  assert.match(text, /relay_backlog_depth\{state="pending"\} 2/);
  assert.match(text, /relay_backlog_oldest_age_seconds 60\n/);

  queue.healthy = false; // Redis unreadable: the scrape fails, it does not report 0
  await assert.rejects(registry.metrics());
});
