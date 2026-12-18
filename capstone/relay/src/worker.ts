import type { Config } from "./config.js";
import type { Job, Queue } from "./queue.js";
import { deliver as httpDeliver, type Outcome } from "./deliver.js";
import { attemptDuration, deliveries } from "./metrics.js";

export interface WorkerDeps {
  deliver?: (job: Job) => Promise<Outcome>;
  now?: () => number;
  log?: (fields: Record<string, unknown>) => void;
  idleMs?: number;
}

const jsonLog = (fields: Record<string, unknown>) => console.log(JSON.stringify({ time: new Date().toISOString(), ...fields }));

export class Worker {
  private stopping = false;
  private deliver: (job: Job) => Promise<Outcome>;
  private now: () => number;
  private log: (fields: Record<string, unknown>) => void;
  private idleMs: number;

  constructor(private queue: Queue, private config: Config, deps: WorkerDeps = {}) {
    this.deliver = deps.deliver ?? ((job) => httpDeliver(job, { timeoutMs: config.deliveryTimeoutMs, signingSecret: config.signingSecret }));
    this.now = deps.now ?? Date.now;
    this.log = deps.log ?? jsonLog;
    this.idleMs = deps.idleMs ?? 0;
  }

  backoff(attempts: number): number {
    return Math.min(this.config.backoffBaseMs * 2 ** (attempts - 1), this.config.backoffMaxMs);
  }

  // One step: move due retries back to the queue, then take and deliver one job. True when a job was handled.
  async runOnce(waitSeconds = 1): Promise<boolean> {
    await this.queue.promoteDue(this.now());
    const job = await this.queue.take(waitSeconds);
    if (!job) return false;
    const started = this.now();
    const out = await this.deliver(job);
    const done: Job = { ...job, attempts: job.attempts + 1, lastError: out.detail || undefined };
    attemptDuration.observe((this.now() - started) / 1000);
    const fields = { id: job.id, attempt: done.attempts, status: out.status, ms: this.now() - started };
    if (out.result === "delivered") {
      await this.queue.ack(job);
      deliveries.inc({ result: "delivered" });
      this.log({ msg: "delivered", ...fields });
    } else if (out.result === "retry" && done.attempts < this.config.maxAttempts) {
      const at = this.now() + this.backoff(done.attempts);
      await this.queue.retry(done, at);
      deliveries.inc({ result: "retried" });
      this.log({ msg: "retry scheduled", ...fields, detail: out.detail, retryInMs: at - this.now() });
    } else {
      await this.queue.bury(done);
      // A partner's own 4xx is its refusal; "dead" is only what we gave up on after the retries ran out.
      deliveries.inc({ result: out.result === "rejected" ? "rejected" : "dead" });
      this.log({ msg: "dead-lettered", ...fields, detail: out.detail });
    }
    return true;
  }

  async run(): Promise<void> {
    while (!this.stopping) {
      const worked = await this.runOnce(1);
      if (!worked && this.idleMs) await new Promise((r) => setTimeout(r, this.idleMs));
    }
  }

  stop(): void {
    this.stopping = true;
  }
}
