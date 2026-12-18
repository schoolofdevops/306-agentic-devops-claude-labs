import { loadConfig } from "./config.js";
import { RedisQueue } from "./queue.js";
import { Worker } from "./worker.js";

const config = loadConfig();
const queue = await new RedisQueue(config.redisUrl, config.queuePrefix, config.workerId).connect();
const recovered = await queue.recover();
const worker = new Worker(queue, config);
console.log(JSON.stringify({ msg: "relay worker started", worker: config.workerId, recovered }));

process.on("SIGTERM", () => worker.stop());
process.on("SIGINT", () => worker.stop());

await worker.run();
await queue.close();
console.log(JSON.stringify({ msg: "relay worker stopped", worker: config.workerId }));
