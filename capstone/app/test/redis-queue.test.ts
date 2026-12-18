import { test } from "node:test";
import assert from "node:assert/strict";
import { RedisQueue } from "../src/queue.js";

const url = process.env.REDIS_URL;
const opts = { skip: url ? false : "REDIS_URL is not set" };

test("RedisQueue: enqueue, take, retry, promote, bury and recover", opts, async () => {
  const prefix = `relay-test-${process.pid}-${Date.now()}`;
  const q = await new RedisQueue(url!, prefix, "w1").connect();
  try {
    await q.enqueue({ id: "a", url: "https://x.example/", payload: 1, attempts: 0, createdAt: 0 });
    await q.enqueue({ id: "b", url: "https://x.example/", payload: 2, attempts: 0, createdAt: 0 });
    const a = await q.take(1);
    assert.equal(a?.id, "a", "first in, first out");
    assert.deepEqual(await q.counts(), { pending: 1, processing: 1, retrying: 0, dead: 0 });
    await q.retry({ ...a!, attempts: 1 }, 1000);
    assert.deepEqual(await q.counts(), { pending: 1, processing: 0, retrying: 1, dead: 0 });
    assert.equal(await q.promoteDue(999), 0);
    assert.equal(await q.promoteDue(1000), 1);
    const b = await q.take(1);
    await q.bury(b!);
    assert.deepEqual(await q.counts(), { pending: 1, processing: 0, retrying: 0, dead: 1 });
    await q.take(1);
    const again = await new RedisQueue(url!, prefix, "w1").connect();
    assert.equal(await again.recover(), 1, "a restarted worker puts back the job it held");
    await again.close();
    assert.deepEqual(await q.counts(), { pending: 1, processing: 0, retrying: 0, dead: 1 });
  } finally {
    await q.close();
  }
});
