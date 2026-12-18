import { test } from "node:test";
import assert from "node:assert/strict";
import { Worker } from "../src/worker.js";
import { loadConfig } from "../src/config.js";
import type { Job } from "../src/queue.js";
import type { Outcome } from "../src/deliver.js";
import { MemoryQueue } from "./memory-queue.js";

const job = (id: string): Job => ({ id, url: "https://partner.example/hooks", payload: {}, attempts: 0, createdAt: 0 });

function setup(outcomes: Outcome["result"][], env: Record<string, string> = {}) {
  const queue = new MemoryQueue();
  const calls: Job[] = [];
  let now = 1_000_000;
  const worker = new Worker(queue, loadConfig({ MAX_ATTEMPTS: "3", BACKOFF_BASE_MS: "1000", ...env }), {
    deliver: async (j) => {
      calls.push({ ...j });
      return { result: outcomes.shift() ?? "delivered", status: 0, detail: "" };
    },
    now: () => now,
    log: () => {},
  });
  return { queue, worker, calls, advance: (ms: number) => (now += ms) };
}

test("a delivered job leaves the queue", async () => {
  const { queue, worker, calls } = setup(["delivered"]);
  await queue.enqueue(job("a"));
  assert.equal(await worker.runOnce(), true);
  assert.equal(calls.length, 1);
  assert.deepEqual(await queue.counts(), { pending: 0, processing: 0, retrying: 0, dead: 0 });
});

test("an empty queue does nothing", async () => {
  const { worker } = setup([]);
  assert.equal(await worker.runOnce(), false);
});

test("a failed attempt is retried later with a growing delay", async () => {
  const { queue, worker, calls, advance } = setup(["retry", "retry", "delivered"]);
  await queue.enqueue(job("a"));
  await worker.runOnce();
  assert.equal(queue.retrying[0].at, 1_000_000 + 1000);
  assert.equal(queue.retrying[0].job.attempts, 1);
  assert.equal(await worker.runOnce(), false, "not due yet");
  advance(1000);
  await worker.runOnce();
  assert.equal(queue.retrying[0].at, 1_001_000 + 2000);
  advance(2000);
  await worker.runOnce();
  assert.equal(calls.length, 3);
  assert.deepEqual(await queue.counts(), { pending: 0, processing: 0, retrying: 0, dead: 0 });
});

test("after MAX_ATTEMPTS failures the job goes to the dead-letter list", async () => {
  const { queue, worker, advance } = setup(["retry", "retry", "retry"]);
  await queue.enqueue(job("a"));
  for (let i = 0; i < 3; i++) {
    await worker.runOnce();
    advance(60_000);
  }
  assert.equal(queue.dead.length, 1);
  assert.equal(queue.dead[0].attempts, 3);
  assert.equal(queue.retrying.length, 0);
});

test("a rejected job goes to the dead-letter list at once", async () => {
  const { queue, worker, calls } = setup(["rejected"]);
  await queue.enqueue(job("a"));
  await worker.runOnce();
  assert.equal(calls.length, 1);
  assert.equal(queue.dead.length, 1);
});

test("the backoff is capped", async () => {
  const { queue, worker, advance } = setup(Array(8).fill("retry"), { MAX_ATTEMPTS: "10", BACKOFF_MAX_MS: "5000" });
  await queue.enqueue(job("a"));
  for (let i = 0; i < 6; i++) {
    await worker.runOnce();
    advance(60_000);
  }
  await worker.runOnce();
  const r = queue.retrying[0];
  assert.ok(r.at - (1_000_000 + 6 * 60_000) <= 5000, `delay ${r.at}`);
});

test("stop() lets the job in progress finish, then run() returns", async () => {
  const queue = new MemoryQueue();
  let release!: () => void;
  const gate = new Promise<void>((r) => (release = r));
  const done: string[] = [];
  const worker = new Worker(queue, loadConfig({}), {
    deliver: async (j) => {
      await gate;
      done.push(j.id);
      return { result: "delivered", status: 200, detail: "" };
    },
    log: () => {},
    idleMs: 5,
  });
  await queue.enqueue(job("a"));
  await queue.enqueue(job("b"));
  const running = worker.run();
  await new Promise((r) => setTimeout(r, 20));
  worker.stop();
  release();
  await running;
  assert.deepEqual(done, ["a"]);
  assert.equal(queue.pending.length, 1, "the second job stays queued");
  assert.equal(queue.processing.length, 0);
});
