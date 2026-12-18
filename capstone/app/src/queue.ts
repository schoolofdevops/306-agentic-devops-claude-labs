import { createClient } from "redis";

export interface Job {
  id: string;
  url: string;
  payload: unknown;
  attempts: number;
  createdAt: number;
  lastError?: string;
}

export interface QueueCounts {
  pending: number;
  processing: number;
  retrying: number;
  dead: number;
}

export interface Queue {
  enqueue(job: Job): Promise<void>;
  take(timeoutSeconds: number): Promise<Job | null>;
  ack(job: Job): Promise<void>;
  retry(job: Job, at: number): Promise<void>;
  bury(job: Job): Promise<void>;
  promoteDue(now: number): Promise<number>;
  counts(): Promise<QueueCounts>;
  ping(): Promise<void>;
  close(): Promise<void>;
}

// Lists and a sorted set in Redis:
//   <prefix>:pending              new and due jobs (LPUSH in, BLMOVE out)
//   <prefix>:processing:<worker>  the job a worker holds; put back on pending when that worker starts again
//   <prefix>:retry                jobs waiting for their next attempt, scored by when it is due
//   <prefix>:dead                 jobs that will not be tried again
export class RedisQueue implements Queue {
  private client: ReturnType<typeof createClient>;
  private held = new Map<string, string>();

  constructor(url: string, private prefix: string, private workerId = "api") {
    this.client = createClient({ url });
    this.client.on("error", () => {});
  }

  private key(name: string) {
    return `${this.prefix}:${name}`;
  }

  private get processingKey() {
    return this.key(`processing:${this.workerId}`);
  }

  async connect(): Promise<this> {
    await this.client.connect();
    return this;
  }

  async recover(): Promise<number> {
    let moved = 0;
    while (await this.client.lMove(this.processingKey, this.key("pending"), "RIGHT", "RIGHT")) moved++;
    return moved;
  }

  async enqueue(job: Job): Promise<void> {
    await this.client.lPush(this.key("pending"), JSON.stringify(job));
  }

  async take(timeoutSeconds: number): Promise<Job | null> {
    const raw = await this.client.blMove(this.key("pending"), this.processingKey, "RIGHT", "LEFT", timeoutSeconds);
    if (!raw) return null;
    const job = JSON.parse(raw) as Job;
    this.held.set(job.id, raw);
    return job;
  }

  async ack(job: Job): Promise<void> {
    const raw = this.held.get(job.id);
    if (raw) await this.client.lRem(this.processingKey, 1, raw);
    this.held.delete(job.id);
  }

  async retry(job: Job, at: number): Promise<void> {
    await this.client.zAdd(this.key("retry"), { score: at, value: JSON.stringify(job) });
    await this.ack(job);
  }

  async bury(job: Job): Promise<void> {
    await this.client.lPush(this.key("dead"), JSON.stringify(job));
    await this.ack(job);
  }

  async promoteDue(now: number): Promise<number> {
    const due = await this.client.zRangeByScore(this.key("retry"), 0, now, { LIMIT: { offset: 0, count: 100 } });
    let moved = 0;
    for (const raw of due) {
      if ((await this.client.zRem(this.key("retry"), raw)) === 1) {
        await this.client.lPush(this.key("pending"), raw);
        moved++;
      }
    }
    return moved;
  }

  async counts(): Promise<QueueCounts> {
    const processing = await this.client.keys(this.key("processing:*"));
    let held = 0;
    for (const k of processing) held += await this.client.lLen(k);
    return {
      pending: await this.client.lLen(this.key("pending")),
      processing: held,
      retrying: await this.client.zCard(this.key("retry")),
      dead: await this.client.lLen(this.key("dead")),
    };
  }

  async ping(): Promise<void> {
    await this.client.ping();
  }

  async close(): Promise<void> {
    await this.client.quit();
  }
}
