import assert from "node:assert/strict";
import test from "node:test";
import {
  managementDestination,
  managementUrl,
} from "../src/shared/config/admin.ts";
import {
  hiDataAuth,
  loginDestination,
  registrationOptions,
} from "../src/pages/login/hidata-login.ts";

test("standalone admin redirects stay on the configured admin app", () => {
  const origin = "https://hispeed.example";
  const admin = "/admin/ai/open-platform?tab=models";
  assert.equal(managementUrl(origin).href, origin + "/admin/");
  for (const path of [admin, origin + admin])
    assert.equal(managementDestination(path, origin), origin + admin);
  for (const path of [
    "https://other.example/admin/",
    "https://hispeed.example:18577/admin/",
    "https://user@hispeed.example/admin/",
    "//evil.invalid/admin/",
    "/admin/../api",
    "/admin/x%2Fy",
    "/admin\\evil",
    "/adminx/",
    "/api/admin/",
    [admin],
    undefined,
  ])
    assert.equal(managementDestination(path, origin), undefined);
  const local = "http://hispeed.localhost:18573";
  const devAdmin = "http://hispeed.localhost:18577/ai/open-platform";
  assert.equal(managementDestination(devAdmin, local), devAdmin);
  assert.equal(managementDestination("/hispeed/dashboard", local), undefined);
});

test("after login only console, checkout and session links can be restored", () => {
  for (const path of [
    "/hispeed/models/a?app=123#docs",
    "/developers/keys",
    "/payment?tab=recharge",
    "/payment/result?out_trade_no=12",
    "/settings/sessions",
  ]) {
    assert.equal(loginDestination(path), path);
  }
  for (const link of [
    undefined,
    ["/payment"],
    "https://www.example.com",
    "//evil.invalid",
    "/hispeed\\evil.invalid",
    "/hispeed/../api/auth",
    "/hispeed/%2E%2e/login",
    "/hispeed/%2f%2fhost",
    "/hispeed/abc\n",
    "/hispeedx",
    "/login",
    "/admin",
    "/api/auth/me",
  ]) {
    assert.equal(loginDestination(link), "/hispeed/dashboard");
  }
});

function intercept(t, handler) {
  const previous = globalThis.document;
  globalThis.document = { cookie: "csrf_token=test%20csrf" };
  t.after(() => {
    if (previous === undefined) delete globalThis.document;
    else globalThis.document = previous;
  });
  return t.mock.method(globalThis, "fetch", handler);
}

test("HiData login uses the existing same-origin cookie and CSRF protocol", async (t) => {
  const requests = [];
  intercept(t, (path, init) => {
    assert.equal(init.credentials, "include");
    assert.equal(init.cache, "no-store");
    assert.equal(init.redirect, "error");
    if (init.method === "POST") {
      assert.equal(init.headers["X-CSRF-Token"], "test csrf");
      assert.equal(init.headers["Content-Type"], "application/json");
    }
    requests.push([path, init.method, init.body && JSON.parse(init.body)]);
    return Response.json({
      success: true,
      data: { enabled: true, authenticated: true },
    });
  });
  const credentials = { account: "stub", password: "fixture" };
  const challenge = {
    phone: "13800000000",
    purpose: "login",
    agreed_to_terms: true,
  };
  const answer = {
    ...challenge,
    challenge_id: "a".repeat(32),
    challenge_answer: "7",
  };
  const verification = {
    phone: challenge.phone,
    code: "012345",
    agreed_to_terms: true,
  };
  assert.equal((await hiDataAuth.config()).enabled, true);
  await hiDataAuth.challenge(challenge);
  await hiDataAuth.send(answer);
  await hiDataAuth.login(credentials);
  await hiDataAuth.phone(verification);
  await hiDataAuth.register({ ...verification, ...credentials });
  assert.deepEqual(requests, [
    ["/api/auth/sms/config", "GET", undefined],
    ["/api/auth/sms/challenge", "POST", challenge],
    ["/api/auth/sms/code", "POST", answer],
    ["/api/auth/login", "POST", credentials],
    ["/api/auth/phone/login", "POST", verification],
    ["/api/auth/register", "POST", { ...verification, ...credentials }],
  ]);
});

test("a failed code is never replayed and Retry-After is preserved", async (t) => {
  const fetch = intercept(t, () =>
    Response.json(
      { success: false, message: "验证失败" },
      { status: 401, headers: { "Retry-After": "17" } },
    ),
  );
  await assert.rejects(
    hiDataAuth.phone({
      phone: "13800000000",
      code: "000000",
      agreed_to_terms: true,
    }),
    { message: "验证失败", status: 401, retryAfter: 17 },
  );
  assert.equal(fetch.mock.callCount(), 1);
});

test("only standalone mode can enable email, never fall back to unverified registration", () => {
  const both = {
    enabled: true,
    email_registration: true,
    account_registration: true,
  };
  assert.deepEqual(registrationOptions(both, false), {
    sms: true,
    email: true,
    passwordOnly: false,
  });
  assert.deepEqual(registrationOptions(both, true), {
    sms: true,
    email: false,
    passwordOnly: false,
  });
  assert.deepEqual(registrationOptions({ ...both, enabled: false }, false), {
    sms: false,
    email: true,
    passwordOnly: false,
  });
  assert.deepEqual(
    registrationOptions({ enabled: false, account_registration: true }, false),
    { sms: false, email: false, passwordOnly: true },
  );
  assert.deepEqual(registrationOptions({ enabled: false }, false), {
    sms: false,
    email: false,
    passwordOnly: false,
  });
});

test("email code, verified signup and password login use distinct request fields", async (t) => {
  const calls = [];
  intercept(t, (path, init) => {
    assert.equal(init.credentials, "include");
    assert.equal(init.headers["X-CSRF-Token"], "test csrf");
    assert.equal(init.redirect, "error");
    calls.push([path, init.method, JSON.parse(init.body)]);
    return Response.json({
      success: true,
      data: path.endsWith("/code")
        ? { retry_after: 60, expires_in: 600 }
        : { authenticated: true },
    });
  });
  const email = "guest+demo@example.org";
  const send = { email, agreed_to_terms: true };
  const registration = { ...send, code: "012345", password: "test password" };
  const login = { account: email, password: registration.password };
  assert.equal((await hiDataAuth.sendEmail(send)).retry_after, 60);
  assert.equal((await hiDataAuth.register(registration)).authenticated, true);
  assert.equal((await hiDataAuth.login(login)).authenticated, true);
  assert.deepEqual(calls, [
    ["/api/auth/email/code", "POST", send],
    ["/api/auth/register", "POST", registration],
    ["/api/auth/login", "POST", login],
  ]);
});

test("email rate limits are surfaced without replaying a send", async (t) => {
  const fetch = intercept(t, () =>
    Response.json(
      { success: false, message: "稍后再试" },
      { status: 429, headers: { "Retry-After": "43" } },
    ),
  );
  await assert.rejects(
    hiDataAuth.sendEmail({ email: "test@example.org", agreed_to_terms: true }),
    { status: 429, retryAfter: 43, message: "稍后再试" },
  );
  assert.equal(fetch.mock.callCount(), 1);
});

test("unexpected HTML and incomplete responses cannot establish a session", async (t) => {
  const replies = [
    new Response("<html>failure</html>"),
    Response.json({ success: true }),
  ];
  intercept(t, () => replies.shift());
  for (let i = 0; i < 2; i++) {
    await assert.rejects(
      hiDataAuth.login({ account: "test", password: "fixture" }),
      /登录服务暂不可用/,
    );
  }
});
