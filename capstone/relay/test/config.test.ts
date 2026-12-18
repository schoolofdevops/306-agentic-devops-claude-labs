import { test } from "node:test";
import assert from "node:assert/strict";
import { loadConfig } from "../src/config.js";

test("defaults", () => {
  const c = loadConfig({});
  assert.equal(c.port, 3000);
  assert.equal(c.redisUrl, "redis://localhost:6379");
  assert.equal(c.maxAttempts, 5);
  assert.equal(c.deliveryTimeoutMs, 10000);
  assert.deepEqual(c.allowedHosts, []);
});

test("a setting that is not a number is refused", () => {
  assert.throws(() => loadConfig({ MAX_ATTEMPTS: "five" }), /MAX_ATTEMPTS/);
});
