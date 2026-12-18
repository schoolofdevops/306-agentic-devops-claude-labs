import { test } from "node:test";
import assert from "node:assert/strict";
import net from "node:net";
import type { AddressInfo } from "node:net";
import { RedisQueue } from "../src/queue.js";

const url = process.env.REDIS_URL;
const opts = { skip: url ? false : "REDIS_URL is not set" };

// A TCP proxy between the queue and Redis, so the test can take Redis away without touching Redis itself.
async function proxyTo(redisUrl: string) {
  const target = new URL(redisUrl);
  const sockets = new Set<net.Socket>();
  const server = net.createServer((client) => {
    const upstream = net.connect(Number(target.port || 6379), target.hostname);
    for (const s of [client, upstream]) {
      sockets.add(s);
      s.on("error", () => {});
      s.on("close", () => sockets.delete(s));
    }
    client.pipe(upstream);
    upstream.pipe(client);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  return {
    url: `redis://127.0.0.1:${(server.address() as AddressInfo).port}`,
    // Redis goes away: open connections drop and new ones are refused.
    async kill() {
      for (const s of sockets) s.destroy();
      await new Promise<void>((resolve) => server.close(() => resolve()));
    },
  };
}

async function settles(p: Promise<unknown>, ms: number): Promise<"resolved" | "rejected" | "hung"> {
  let timer: NodeJS.Timeout;
  const hung = new Promise<"hung">((resolve) => (timer = setTimeout(() => resolve("hung"), ms)));
  const outcome = p.then(() => "resolved" as const, () => "rejected" as const);
  try {
    return await Promise.race([outcome, hung]);
  } finally {
    clearTimeout(timer!);
  }
}

const job = { id: "x", url: "https://x.example/", payload: 1, attempts: 0, createdAt: 0 };

test("RedisQueue with failFast: when Redis goes away, ping and enqueue fail within a second instead of waiting for it", opts, async () => {
  const proxy = await proxyTo(url!);
  const q = await new RedisQueue(proxy.url, `relay-test-${process.pid}-${Date.now()}`, "api", { failFast: true }).connect();
  try {
    await q.ping();
    await proxy.kill();
    assert.equal(await settles(q.ping(), 1000), "rejected", "ping must fail, not wait for Redis to come back");
    assert.equal(await settles(q.enqueue(job), 1000), "rejected", "enqueue must fail, not wait for Redis to come back");
  } finally {
    await settles(q.close(), 1000); // close() waits for Redis too when the offline queue is on
  }
});
