import { loadConfig } from "./config.js";
import { RedisQueue } from "./queue.js";
import { createApi } from "./api.js";
import { exportBacklog } from "./metrics.js";

const config = loadConfig();
const queue = await new RedisQueue(config.redisUrl, config.queuePrefix, "api", { failFast: true }).connect();
exportBacklog(queue);
const server = createApi(queue, config);
server.listen(config.port, () => console.log(JSON.stringify({ msg: "relay api listening", port: config.port })));

process.on("SIGTERM", () => {
  server.close(async () => {
    await queue.close();
    process.exit(0);
  });
});
