import { createHmac } from "node:crypto";
import type { Job } from "./queue.js";

export interface Outcome {
  result: "delivered" | "retry" | "rejected";
  status: number;
  detail: string;
}

export interface DeliverOptions {
  timeoutMs: number;
  signingSecret?: string;
}

export async function deliver(job: Job, opts: DeliverOptions): Promise<Outcome> {
  const body = JSON.stringify(job.payload);
  const headers: Record<string, string> = {
    "content-type": "application/json",
    "x-relay-id": job.id,
    "x-relay-attempt": String(job.attempts + 1),
  };
  if (opts.signingSecret) {
    headers["x-relay-signature"] = "sha256=" + createHmac("sha256", opts.signingSecret).update(body).digest("hex");
  }
  try {
    const res = await fetch(job.url, { method: "POST", headers, body, signal: AbortSignal.timeout(opts.timeoutMs) });
    await res.body?.cancel();
    if (res.ok) return { result: "delivered", status: res.status, detail: "" };
    const temporary = res.status >= 500 || res.status === 408 || res.status === 429;
    return { result: temporary ? "retry" : "rejected", status: res.status, detail: `HTTP ${res.status}` };
  } catch (err) {
    const e = err as Error;
    return { result: "retry", status: 0, detail: `${e.name}: ${e.message}` };
  }
}
