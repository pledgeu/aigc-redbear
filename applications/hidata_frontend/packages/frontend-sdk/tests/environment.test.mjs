import assert from "node:assert/strict";
import { test } from "node:test";
import { resolveFrontendEnvironment } from "../src/environment.js";

test("local development enables previews without backend configuration", () => {
  const config = resolveFrontendEnvironment({}, "development");
  assert.equal(config.mockEnabled, true);
  assert.equal(config.guestPreviewEnabled, true);
});

for (const environment of ["integration", "staging", "production"]) {
  test(`${environment} defaults to real APIs`, () => {
    const config = resolveFrontendEnvironment({}, environment);
    assert.equal(config.mockEnabled, false);
    assert.equal(config.guestPreviewEnabled, false);
    assert.equal(config.integrationDemoEnabled, false);
  });
  for (const key of [
    "VITE_MOCK_ENABLED",
    "VITE_GUEST_PREVIEW",
    "VITE_INTEGRATION_DEMO",
  ]) {
    test(`${environment} refuses ${key}`, () => {
      assert.throws(
        () => resolveFrontendEnvironment({ [key]: "true" }, environment),
        /forbids/,
      );
    });
  }
}

test("deployment environment cannot disguise a production build", () => {
  assert.throws(
    () =>
      resolveFrontendEnvironment({ VITE_APP_ENV: "development" }, "production"),
    /Production mode/,
  );
});
test("bad environment and invalid booleans fail closed", () => {
  assert.throws(
    () => resolveFrontendEnvironment({}, "prodution"),
    /VITE_APP_ENV/,
  );
  assert.throws(
    () =>
      resolveFrontendEnvironment({ VITE_MOCK_ENABLED: "tru" }, "development"),
    /boolean/,
  );
  assert.throws(
    () =>
      resolveFrontendEnvironment(
        { VITE_MOCK_ENABLED: "false", VITE_GUEST_PREVIEW: "true" },
        "development",
      ),
    /require/,
  );
});

import { environmentPlugin } from "../src/vite-environment.js";

test("Mock server refuses API forwarding, including mutations", () => {
  let handler;
  environmentPlugin(
    resolveFrontendEnvironment({}, "development"),
  ).configureServer({
    middlewares: {
      use: (callback) => {
        handler = callback;
      },
    },
  });
  for (const method of ["GET", "POST", "PUT", "DELETE"]) {
    let nextCalled = false;
    let body;
    const response = {
      statusCode: 0,
      setHeader() {},
      end(value) {
        body = value;
      },
    };
    handler({ url: "/api/orders", method }, response, () => {
      nextCalled = true;
    });
    assert.equal(nextCalled, false);
    assert.equal(response.statusCode, 501);
    assert.equal(JSON.parse(body).success, false);
  }
  let nextCalled = false;
  handler({ url: "/src/main.ts", method: "GET" }, {}, () => {
    nextCalled = true;
  });
  assert.equal(nextCalled, true);
});

test("Real environment leaves API routing untouched", () => {
  environmentPlugin(
    resolveFrontendEnvironment({}, "production"),
  ).configureServer({
    middlewares: {
      use() {
        assert.fail("Production must not install Mock middleware");
      },
    },
  });
});

test("registered demo GET uses fixture, while writes remain isolated", () => {
  let handler;
  const config = resolveFrontendEnvironment({}, "development");
  environmentPlugin(config, {
    "/api/admin/users": { items: [{ id: 1 }] },
  }).configureServer({
    middlewares: {
      use: (callback) => {
        handler = callback;
      },
    },
  });
  let body;
  const response = {
    statusCode: 0,
    setHeader() {},
    end(value) {
      body = value;
    },
  };
  handler({ url: "/api/admin/users?page=1", method: "GET" }, response, () =>
    assert.fail("Must not proxy"),
  );
  assert.equal(response.statusCode, 200);
  assert.equal(JSON.parse(body).data.items[0].id, 1);
  handler({ url: "/api/admin/users", method: "POST" }, response, () =>
    assert.fail("Must not proxy"),
  );
  assert.equal(response.statusCode, 501);
});
