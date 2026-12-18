import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer, type IncomingMessage } from "node:http";
import type { AddressInfo } from "node:net";
import { createHmac } from "node:crypto";
import { deliver } from "../src/deliver.js";
import type { Job } from "../src/queue.js";

type Seen = { headers: IncomingMessage["headers"]; body: string };

async function withTarget(status: number | "hang", fn: (url: string, seen: Seen[]) => Promise<void>) {
  const seen: Seen[] = [];
  const server = createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      seen.push({ headers: req.headers, body });
      if (status === "hang") return;
      res.writeHead(status).end();
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  try {
    await fn(`http://127.0.0.1:${port}/hook`, seen);
  } finally {
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
}

const job = (url: string): Job => ({ id: "4f1c0a52-8c1e-4c55-9a43-3c1d3c0c7e11", url, payload: { order: 17 }, attempts: 0, createdAt: 1 });

test("a 2xx answer is delivered, with the payload, the id and the attempt number", async () => {
  await withTarget(204, async (url, seen) => {
    const out = await deliver(job(url), { timeoutMs: 2000 });
    assert.equal(out.result, "delivered");
    assert.equal(seen[0].body, JSON.stringify({ order: 17 }));
    assert.equal(seen[0].headers["x-relay-id"], "4f1c0a52-8c1e-4c55-9a43-3c1d3c0c7e11");
    assert.equal(seen[0].headers["x-relay-attempt"], "1");
  });
});

test("the body is signed when a signing secret is set", async () => {
  await withTarget(200, async (url, seen) => {
    await deliver(job(url), { timeoutMs: 2000, signingSecret: "s3cret" });
    const want = "sha256=" + createHmac("sha256", "s3cret").update(JSON.stringify({ order: 17 })).digest("hex");
    assert.equal(seen[0].headers["x-relay-signature"], want);
  });
});

test("a 4xx answer is rejected for good, except 408 and 429", async () => {
  await withTarget(410, async (url) => assert.equal((await deliver(job(url), { timeoutMs: 2000 })).result, "rejected"));
  await withTarget(429, async (url) => assert.equal((await deliver(job(url), { timeoutMs: 2000 })).result, "retry"));
  await withTarget(408, async (url) => assert.equal((await deliver(job(url), { timeoutMs: 2000 })).result, "retry"));
});

test("a 5xx answer, a timeout and a refused connection are retried", async () => {
  await withTarget(503, async (url) => assert.equal((await deliver(job(url), { timeoutMs: 2000 })).result, "retry"));
  await withTarget("hang", async (url) => {
    const out = await deliver(job(url), { timeoutMs: 200 });
    assert.equal(out.result, "retry");
    assert.match(out.detail, /timeout|abort/i);
  });
  const out = await deliver(job("http://127.0.0.1:1/hook"), { timeoutMs: 2000 });
  assert.equal(out.result, "retry");
});
