import { createServer, type IncomingMessage, type ServerResponse, type Server } from "node:http";
import { randomUUID } from "node:crypto";
import type { Config } from "./config.js";
import type { Queue } from "./queue.js";
import { httpDuration, httpRequests, registry, routeOf } from "./metrics.js";

const MAX_BODY = 256 * 1024;

function send(res: ServerResponse, status: number, body: unknown) {
  res.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(body));
}

async function readBody(req: IncomingMessage): Promise<string> {
  let size = 0;
  const chunks: Buffer[] = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY) throw new Error("body too large");
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString("utf8");
}

function target(raw: unknown): URL | null {
  if (typeof raw !== "string") return null;
  try {
    const url = new URL(raw);
    return url.protocol === "http:" || url.protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}

export function createApi(queue: Queue, config: Config): Server {
  async function createDelivery(req: IncomingMessage, res: ServerResponse) {
    let input: { url?: unknown; payload?: unknown };
    try {
      input = JSON.parse(await readBody(req));
    } catch {
      return send(res, 400, { error: "the body must be JSON: {\"url\": ..., \"payload\": ...}" });
    }
    const url = target(input?.url);
    if (!url) return send(res, 400, { error: "url must be an http or https URL" });
    if (config.allowedHosts.length && !config.allowedHosts.includes(url.hostname.toLowerCase())) {
      return send(res, 403, { error: `host ${url.hostname} is not allowed` });
    }
    const job = { id: randomUUID(), url: url.toString(), payload: input.payload ?? null, attempts: 0, createdAt: Date.now() };
    try {
      await queue.enqueue(job);
    } catch {
      return send(res, 503, { error: "the queue is not available" });
    }
    send(res, 202, { id: job.id });
  }

  return createServer(async (req, res) => {
    const path = new URL(req.url ?? "/", "http://relay").pathname;
    const route = routeOf(req.method ?? "GET", path);
    const timer = httpDuration.startTimer({ method: req.method ?? "GET", route });
    // Counted when the response is sent, so a 500 from the catch below is a 500 here too.
    res.on("finish", () => {
      timer();
      httpRequests.inc({ method: req.method ?? "GET", route, status: String(res.statusCode) });
    });
    try {
      if (req.method === "GET" && path === "/metrics") {
        return void res.writeHead(200, { "content-type": registry.contentType }).end(await registry.metrics());
      }
      if (req.method === "POST" && path === "/deliveries") return await createDelivery(req, res);
      if (req.method === "GET" && path === "/healthz") return send(res, 200, { status: "ok" });
      if (req.method === "GET" && path === "/readyz") {
        try {
          await queue.ping();
          return send(res, 200, { status: "ready" });
        } catch {
          return send(res, 503, { status: "queue unavailable" });
        }
      }
      if (req.method === "GET" && path === "/stats") return send(res, 200, await queue.counts());
      send(res, 404, { error: "not found" });
    } catch {
      send(res, 500, { error: "internal error" });
    }
  });
}
