import test from "node:test";
import assert from "node:assert/strict";
import { createFrontendLogger, loggedFetch, logRouteTransition } from "../src/logger.js";

test("observability omits signed URLs and preserves request correlation on success and failure", async (t) => {
  const records = [];
  const logger = {
    info: (event, fields) => records.push(fields),
    error: (event, fields) => records.push(fields),
  };
  const trace = "ab".repeat(16);
  const transport = t.mock.method(globalThis, "fetch", async () =>
    new Response("ok", { headers: { "X-Request-ID": trace } }),
  );
  await loggedFetch("/api/files?token=private-token", {}, { logger });
  assert.equal(records[0].request_id, trace);
  assert.equal(records[0].url, "/api/files");
  transport.mock.mockImplementation(async () => { throw new Error("private-url"); });
  await assert.rejects(loggedFetch("https://cdn.example.test/private-path?sig=private", {}, { logger }));
  logRouteTransition(logger, { fullPath: "/hispeed?key=private" }, { fullPath: "/login#private" });
  assert.equal(records[1].url, "[external]");
  assert.equal(records[2].to_path, "/hispeed");
  const sink = createFrontendLogger({ console: false });
  records.push(sink.info("test", { prompt: "private", messages: ["private"], signature: "private" }));
  assert.doesNotMatch(JSON.stringify(records), /private/);
});
