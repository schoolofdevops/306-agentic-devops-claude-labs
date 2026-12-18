import type { Backlog, Job, Queue, QueueCounts } from "../src/queue.js";

export class MemoryQueue implements Queue {
  pending: Job[] = [];
  processing: Job[] = [];
  retrying: { job: Job; at: number }[] = [];
  dead: Job[] = [];
  healthy = true;

  async enqueue(job: Job): Promise<void> {
    this.pending.unshift(job);
  }

  async take(): Promise<Job | null> {
    const job = this.pending.pop() ?? null;
    if (job) this.processing.push(job);
    return job;
  }

  async ack(job: Job): Promise<void> {
    this.processing = this.processing.filter((j) => j.id !== job.id);
  }

  async retry(job: Job, at: number): Promise<void> {
    await this.ack(job);
    this.retrying.push({ job, at });
  }

  async bury(job: Job): Promise<void> {
    await this.ack(job);
    this.dead.push(job);
  }

  async promoteDue(now: number): Promise<number> {
    const due = this.retrying.filter((r) => r.at <= now);
    this.retrying = this.retrying.filter((r) => r.at > now);
    for (const r of due) this.pending.unshift(r.job);
    return due.length;
  }

  async counts(): Promise<QueueCounts> {
    return {
      pending: this.pending.length,
      processing: this.processing.length,
      retrying: this.retrying.length,
      dead: this.dead.length,
    };
  }

  async backlog(): Promise<Backlog> {
    if (!this.healthy) throw new Error("connection refused");
    const all = [...this.pending, ...this.processing, ...this.retrying.map((r) => r.job)];
    return {
      pending: this.pending.length,
      processing: this.processing.length,
      retrying: this.retrying.length,
      oldestCreatedAt: all.length ? Math.min(...all.map((j) => j.createdAt)) : null,
    };
  }

  async ping(): Promise<void> {
    if (!this.healthy) throw new Error("connection refused");
  }

  async close(): Promise<void> {}
}
