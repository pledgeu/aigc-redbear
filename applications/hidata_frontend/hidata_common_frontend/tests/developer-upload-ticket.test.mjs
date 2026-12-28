import assert from "node:assert/strict";
import test from "node:test";
import { uploadWithTicket } from "../src/pages/developers/upload-ticket.ts";

const file = new File(["sound"], "input.mp3", { type: "audio/mpeg" });
const ticket = () => ({
  file_id: 42,
  upload: {
    method: "PUT",
    url: "https://private-bucket.example.test/input.mp3?signature=private",
    headers: {
      "Content-Length": String(file.size),
      "Content-Type": file.type,
      "x-oss-object-acl": "private",
      "x-oss-forbid-overwrite": "true",
    },
  },
});
const uploaded = { file_id: 42, name: file.name };
class HttpError extends Error {
  constructor(status) {
    super("application request failed");
    this.status = status;
  }
}
function setup(overrides = {}) {
  const calls = [];
  const controller = new AbortController();
  const actions = {
    createTicket: async () => {
      calls.push("ticket");
      return ticket();
    },
    complete: async (id) => {
      calls.push(["complete", id]);
      return uploaded;
    },
    legacyUpload: async () => {
      calls.push("legacy");
      return uploaded;
    },
    ticketUnavailable: (error) =>
      error instanceof HttpError && [404, 405, 501].includes(error.status),
    ...overrides,
  };
  const put = async (url, options) => {
    calls.push(["put", url, options]);
    return new Response(null, { status: 200 });
  };
  return {
    calls,
    controller,
    actions,
    put,
    run: (send = put) =>
      uploadWithTicket(file, controller.signal, actions, send),
  };
}

test("direct upload sends the exact File with storage headers, blocks redirects and isolates credentials", async () => {
  const scenario = setup();
  assert.equal(await scenario.run(), uploaded);
  assert.equal(scenario.calls[0], "ticket");
  const [kind, url, options] = scenario.calls[1];
  assert.equal(kind, "put");
  assert.equal(url.href, ticket().upload.url);
  assert.equal(options.method, "PUT");
  assert.equal(options.body, file);
  assert.equal(options.signal, scenario.controller.signal);
  assert.equal(options.credentials, "omit");
  assert.equal(options.referrerPolicy, "no-referrer");
  assert.equal(options.redirect, "error");
  assert.deepEqual(Object.fromEntries(options.headers), {
    "content-type": "audio/mpeg",
    "x-oss-forbid-overwrite": "true",
    "x-oss-object-acl": "private",
  });
  assert.equal(options.headers.has("Content-Length"), false);
  assert.equal(options.headers.has("Authorization"), false);
  assert.equal(options.headers.has("X-Hidata-User-Id"), false);
  assert.deepEqual(scenario.calls[2], ["complete", 42]);
  assert.equal(scenario.calls.length, 3);
});

test("only unavailable ticket creation permits one legacy upload", async () => {
  for (const status of [404, 405, 501]) {
    const scenario = setup();
    scenario.actions.createTicket = async () => {
      scenario.calls.push("ticket");
      throw new HttpError(status);
    };
    assert.equal(await scenario.run(), uploaded);
    assert.deepEqual(scenario.calls, ["ticket", "legacy"]);
  }
  for (const error of [
    new HttpError(401),
    new HttpError(413),
    new HttpError(422),
    new HttpError(429),
    new HttpError(500),
    new TypeError("network failure"),
    { status: 404 },
  ]) {
    const scenario = setup({ createTicket: async () => Promise.reject(error) });
    await assert.rejects(scenario.run(), (actual) => actual === error);
    assert.deepEqual(scenario.calls, []);
  }
});

test("malformed tickets cannot reach storage or fall back to uploading twice", async () => {
  const malformed = [
    null,
    {},
    { ...ticket(), file_id: "42" },
    { ...ticket(), file_id: Number.MAX_SAFE_INTEGER + 1 },
    { ...ticket(), file_id: -1 },
    { ...ticket(), upload: { ...ticket().upload, method: "POST" } },
    ...[
      "/relative",
      "http://private-bucket.example.test/file",
      "https://user:password@private-bucket.example.test/file",
      "https://private-bucket.example.test/file#fragment",
    ].map((url) => ({ ...ticket(), upload: { ...ticket().upload, url } })),
    ...[
      undefined,
      [],
      { "Content-Length": "4" },
      { "Content-Length": "05" },
      { "Content-Type": "audio/mpeg" },
      { "Content-Length": String(file.size), "content-length": "6" },
      { "Content-Length": String(file.size), "x-invalid": 1 },
      { "Content-Length": String(file.size), "x-invalid": "a\r\nb" },
      { "Content-Length": String(file.size), "bad:name": "value" },
    ].map((headers) => ({
      ...ticket(),
      upload: { ...ticket().upload, headers },
    })),
  ];
  for (const value of malformed) {
    const scenario = setup({ createTicket: async () => value });
    await assert.rejects(scenario.run(), /上传票据格式无效/);
    assert.deepEqual(scenario.calls, []);
  }
});

test("storage failures and redirect rejection never complete or fall back", async () => {
  for (const status of [302, 403, 500]) {
    const scenario = setup();
    await assert.rejects(
      scenario.run(async () => new Response(null, { status })),
      /文件直传未完成/,
    );
    assert.deepEqual(scenario.calls, ["ticket"]);
  }
  const failure = new TypeError("redirect blocked");
  const scenario = setup();
  await assert.rejects(
    scenario.run(async () => Promise.reject(failure)),
    (actual) => actual === failure,
  );
  assert.deepEqual(scenario.calls, ["ticket"]);
});

test("completion errors including unsupported-path status never trigger a second upload", async () => {
  for (const status of [404, 405, 501, 422, 503]) {
    const error = new HttpError(status);
    const scenario = setup({ complete: async () => Promise.reject(error) });
    await assert.rejects(scenario.run(), (actual) => actual === error);
    assert.equal(scenario.calls.length, 2);
    assert.equal(scenario.calls[0], "ticket");
    assert.equal(scenario.calls[1][0], "put");
  }
});

test("cancellation before or during ticket creation prevents all later upload stages", async () => {
  const before = setup();
  before.controller.abort();
  await assert.rejects(before.run(), { name: "AbortError" });
  assert.deepEqual(before.calls, []);
  for (const unavailable of [false, true]) {
    const scenario = setup();
    scenario.actions.createTicket = async () => {
      scenario.controller.abort();
      if (unavailable) throw new HttpError(404);
      return ticket();
    };
    await assert.rejects(scenario.run(), { name: "AbortError" });
    assert.deepEqual(scenario.calls, []);
  }
});

test("cancellation during PUT uses the same signal and prevents completion", async () => {
  for (const rejectRequest of [false, true]) {
    const scenario = setup();
    await assert.rejects(
      scenario.run(async (_url, options) => {
        assert.equal(options.signal, scenario.controller.signal);
        scenario.controller.abort();
        if (rejectRequest) throw options.signal.reason;
        return new Response(null, { status: 200 });
      }),
      { name: "AbortError" },
    );
    assert.deepEqual(scenario.calls, ["ticket"]);
  }
});
