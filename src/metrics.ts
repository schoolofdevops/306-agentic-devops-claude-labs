import { createServer, type Server } from "node:http";
import { Counter, Gauge, Histogram, Registry } from "prom-client";
import type { Queue } from "./queue.js";

// One registry per process. The api exposes it on /metrics beside its routes; the worker, which serves nothing
// else, exposes it on METRICS_PORT.
export const registry = new Registry();

export const httpRequests = new Counter({
  name: "http_requests_total",
  help: "Every response the api sent, by method, route template and status code.",
  labelNames: ["method", "route", "status"],
  registers: [registry],
});

// The default buckets (0.005 ... 10 s) cover any latency threshold we may set.
export const httpDuration = new Histogram({
  name: "http_request_duration_seconds",
  help: "Seconds from request to response, by method and route template.",
  labelNames: ["method", "route"],
  registers: [registry],
});

// result: delivered (2xx), retried (an attempt that will be tried again), rejected (the partner's own 4xx),
// dead (the retries ran out). Only delivered, rejected and dead end a delivery.
export const deliveries = new Counter({
  name: "relay_deliveries_total",
  help: "Delivery attempts by what became of the delivery.",
  labelNames: ["result"],
  registers: [registry],
});

export const attemptDuration = new Histogram({
  name: "relay_delivery_attempt_duration_seconds",
  help: "Seconds one attempt to post a delivery to its target took.",
  registers: [registry],
});

// The backlog, read from the queue itself when /metrics is scraped, and exported by the api, which keeps running
// when the worker stops. Age is from the delivery's createdAt (when the partner handed it to relay) and is 0, never
// absent, when nothing waits. If Redis cannot be read the scrape fails, so the gauge goes absent and the generated
// ...BacklogUnmeasured alert fires instead of a false 0.
export function exportBacklog(queue: Queue, target: Registry = registry, now: () => number = Date.now): void {
  new Gauge({
    name: "relay_backlog_depth",
    help: "Deliveries not yet finished, by state: pending, processing (held by a worker) or retrying (in backoff).",
    labelNames: ["state"],
    registers: [target],
    async collect() {
      const b = await queue.backlog();
      this.set({ state: "pending" }, b.pending);
      this.set({ state: "processing" }, b.processing);
      this.set({ state: "retrying" }, b.retrying);
    },
  });
  new Gauge({
    name: "relay_backlog_oldest_age_seconds",
    help: "Seconds since the oldest unfinished delivery was handed to relay (createdAt). 0 when none waits.",
    registers: [target],
    async collect() {
      const { oldestCreatedAt } = await queue.backlog();
      this.set(oldestCreatedAt === null ? 0 : Math.max(0, (now() - oldestCreatedAt) / 1000));
    },
  });
}

// The routes the api serves. Anything else is "unmatched", so a scanner cannot make a series per path.
const ROUTES = new Set(["POST /deliveries", "GET /healthz", "GET /readyz", "GET /stats", "GET /metrics"]);

export function routeOf(method: string, path: string): string {
  return ROUTES.has(`${method} ${path}`) ? path : "unmatched";
}

// Create at 0 the series an objective reads, so rate() sees the first error.
for (const status of ["202", "500", "503"]) httpRequests.inc({ method: "POST", route: "/deliveries", status }, 0);
for (const result of ["delivered", "retried", "rejected", "dead"]) deliveries.inc({ result }, 0);

export function createMetricsServer(): Server {
  return createServer(async (req, res) => {
    const path = new URL(req.url ?? "/", "http://relay").pathname;
    if (req.method === "GET" && path === "/metrics") {
      res.writeHead(200, { "content-type": registry.contentType }).end(await registry.metrics());
    } else {
      res.writeHead(404).end();
    }
  });
}
