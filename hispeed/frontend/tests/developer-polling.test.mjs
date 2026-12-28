import assert from "node:assert/strict";
import test from "node:test";
import {
  nextTaskPollDelay,
  retainPollingHint,
  retryAfterMilliseconds,
} from "../src/pages/developers/polling.ts";

test("short tasks poll earlier while long video and hidden tabs limit request load", () => {
  assert.equal(
    nextTaskPollDelay({ status: "queued", task_type: "text_to_video" }),
    2000,
  );
  assert.equal(
    nextTaskPollDelay({ status: "running", task_type: "text_to_audio" }),
    2000,
  );
  assert.equal(
    nextTaskPollDelay({ status: "running", task_type: "image_to_video" }),
    5000,
  );
  assert.equal(nextTaskPollDelay({ status: "running" }, true), 10000);
});

test("server Retry-After survives outside response JSON and takes precedence", () => {
  const task = { status: "running", task_type: "text_to_audio" };
  retainPollingHint(task, "60");
  assert.equal(nextTaskPollDelay(task), 60000);
  assert.deepEqual(task, { status: "running", task_type: "text_to_audio" });
  assert.equal(nextTaskPollDelay({ ...task }), 2000);
});

test("date and seconds retry hints handle invalid and expired values", () => {
  const now = Date.parse("2026-12-03T12:00:00Z");
  assert.equal(
    retryAfterMilliseconds("Thu, 03 Dec 2026 12:00:30 GMT", now),
    30000,
  );
  assert.equal(retryAfterMilliseconds("Thu, 03 Dec 2026 11:00:00 GMT", now), 0);
  assert.equal(retryAfterMilliseconds(" 5 "), 5000);
  assert.equal(retryAfterMilliseconds("garbage"), 0);
  assert.equal(retryAfterMilliseconds(null), 0);
});
