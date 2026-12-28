import test from "node:test";
import assert from "node:assert/strict";
import { createAuthClient, getCsrfToken } from "../src/auth.js";

function json(status, body = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

test("HiSpeed refresh and retries use only the current prefixed CSRF cookie", async (t) => {
  const original = globalThis.document;
  t.after(() => {
    if (original === undefined) delete globalThis.document;
    else globalThis.document = original;
  });
  globalThis.document = { cookie: "csrf_token=shared" };
  assert.equal(getCsrfToken(), "shared");
  assert.equal(getCsrfToken("hispeed_"), "");
  document.cookie += "; hispeed_csrf_token=first";
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push([url, init.headers.get("X-CSRF-Token")]);
    if (url === "/api/auth/refresh")
      document.cookie = "csrf_token=shared; hispeed_csrf_token=second";
    return json(calls.length === 1 ? 401 : 200);
  });
  const client = createAuthClient({ cookiePrefix: "hispeed_" });
  await client.fetch("/api/admin/test", { method: "PATCH" });
  assert.deepEqual(calls, [
    ["/api/admin/test", "first"],
    ["/api/auth/refresh", "first"],
    ["/api/admin/test", "second"],
  ]);
});

test("concurrent clients share one refresh and replay originals once", async (t) => {
  const original = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = original;
  });
  let refreshes = 0,
    initial = 0,
    retries = 0,
    sessions = 0;
  globalThis.fetch = async (url) => {
    if (url === "/api/auth/refresh") {
      refreshes++;
      await new Promise((resolve) => setTimeout(resolve, 5));
      return json(200, { data: { user: { id: 7 } } });
    }
    if (initial++ < 2) return json(401);
    retries++;
    return json(200);
  };
  const first = createAuthClient({ onSession: () => sessions++ });
  const second = createAuthClient({ onSession: () => sessions++ });
  const responses = await Promise.all([
    first.fetch("/api/one"),
    second.fetch("/api/two"),
  ]);
  assert(responses.every((response) => response.ok));
  assert.equal(refreshes, 1);
  assert.equal(retries, 2);
  assert.equal(sessions, 2);
});

test("another tab rotation conflict retries without clearing session", async (t) => {
  const original = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = original;
  });
  let reads = 0,
    expired = 0;
  globalThis.fetch = async (url) =>
    url === "/api/auth/refresh"
      ? json(409, { code: 40901 })
      : json(reads++ === 0 ? 401 : 200);
  assert(
    (await createAuthClient({ onExpired: () => expired++ }).fetch("/api/one"))
      .ok,
  );
  assert.equal(expired, 0);
  assert.equal(reads, 2);
});

test("invalid refresh does not loop or retry paid operation", async (t) => {
  const original = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = original;
  });
  let refreshes = 0,
    posts = 0,
    expired = 0;
  globalThis.fetch = async (url) => {
    if (url === "/api/auth/refresh") refreshes++;
    else posts++;
    return json(401);
  };
  const response = await createAuthClient({ onExpired: () => expired++ }).fetch(
    "/api/generate",
    { method: "POST", body: "{}" },
  );
  assert.equal(response.status, 401);
  assert.equal(refreshes, 1);
  assert.equal(posts, 1);
  assert.equal(expired, 1);
});

test("credential failures never refresh an unrelated old session", async (t) => {
  const original = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = original;
  });
  const calls = [];
  globalThis.fetch = async (url) => {
    calls.push(url);
    return json(401);
  };
  assert.equal(
    (await createAuthClient().fetch("/api/auth/login", { method: "POST" }))
      .status,
    401,
  );
  assert.deepEqual(calls, ["/api/auth/login"]);
});

test("temporary refresh outage preserves session and reports retryable failure", async (t) => {
  const original = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = original;
  });
  let expired = 0,
    posts = 0;
  globalThis.fetch = async (url) => {
    if (url === "/api/auth/refresh") return json(503);
    posts++;
    return json(401);
  };
  const client = createAuthClient({ onExpired: () => expired++ });
  await assert.rejects(
    client.fetch("/api/generate", { method: "POST", body: "{}" }),
    /稍后重试|暂时/,
  );
  assert.equal(expired, 0);
  assert.equal(posts, 1);
});
