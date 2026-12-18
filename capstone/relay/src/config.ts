import { hostname } from "node:os";

export interface Config {
  port: number;
  metricsPort: number;
  redisUrl: string;
  queuePrefix: string;
  maxAttempts: number;
  backoffBaseMs: number;
  backoffMaxMs: number;
  deliveryTimeoutMs: number;
  allowedHosts: string[];
  signingSecret?: string;
  workerId: string;
}

function int(env: Record<string, string | undefined>, name: string, fallback: number): number {
  const raw = env[name];
  if (raw === undefined || raw === "") return fallback;
  const n = Number(raw);
  if (!Number.isInteger(n) || n < 0) throw new Error(`${name} must be a whole number, got "${raw}"`);
  return n;
}

export function loadConfig(env: Record<string, string | undefined> = process.env): Config {
  return {
    port: int(env, "PORT", 3000),
    metricsPort: int(env, "METRICS_PORT", 9100),
    redisUrl: env.REDIS_URL || "redis://localhost:6379",
    queuePrefix: env.RELAY_QUEUE || "relay",
    maxAttempts: int(env, "MAX_ATTEMPTS", 5),
    backoffBaseMs: int(env, "BACKOFF_BASE_MS", 1000),
    backoffMaxMs: int(env, "BACKOFF_MAX_MS", 60000),
    deliveryTimeoutMs: int(env, "DELIVERY_TIMEOUT_MS", 10000),
    allowedHosts: (env.RELAY_ALLOWED_HOSTS || "").split(",").map((h) => h.trim().toLowerCase()).filter(Boolean),
    signingSecret: env.RELAY_SIGNING_SECRET || undefined,
    workerId: env.WORKER_ID || hostname(),
  };
}
