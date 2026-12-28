import assert from "node:assert/strict";
import { test } from "node:test";
import {
  creatorRedirectTarget,
  workspaceRedirectTarget,
  isAdminRedirectTarget,
} from "../src/features/auth/model/auth-redirect.ts";
for (const target of [
  "",
  "/",
  "/?x=1",
  "/login",
  "/login?redirect=/home",
  "https://evil.example/home",
  "//evil.example/home",
  "/\\evil.example",
  "/%5cevil.example",
  "/home\n/admin",
  "javascript:alert(1)",
]) {
  test(`creator redirect rejects ${JSON.stringify(target)}`, () =>
    assert.equal(creatorRedirectTarget(target), "/home"));
}
for (const target of [
  "/payment?tab=orders",
  "/canvas/123#node",
]) {
  test(`creator redirect preserves ${target}`, () =>
    assert.equal(creatorRedirectTarget(target), target));
}
test("management return URLs require the configured origin", () => {
  const origin = "http://127.0.0.1:5277";
  assert.equal(isAdminRedirectTarget("/admin/", origin), false);
  assert.equal(isAdminRedirectTarget(`${origin}/admin/users`, origin), true);
  for (const target of [
    "http://127.0.0.1:5174/admin/",
    "https://evil.example/admin/",
    "http://user:pass@127.0.0.1:5277/admin/",
    "//127.0.0.1:5277/admin/",
    "/administrator",
    "/\\evil.example/admin/",
    "/%5cevil.example/admin/",
  ])
    assert.equal(isAdminRedirectTarget(target, origin), false, target);
});

test("dedicated management host accepts root and deep links only on its exact origin", () => {
  const origin = "https://admin.example.com";
  for (const path of ["/", "/users", "/biz/points?keyword=admin-demo"]) {
    assert.equal(isAdminRedirectTarget(origin + path, origin), true);
  }
  for (const target of ["https://admin.example.com.evil.test/", "http://admin.example.com/", "https://admin-demo@admin.example.com/", "https://admin.example.com:8443/"]) {
    assert.equal(isAdminRedirectTarget(target, origin), false);
  }
});

test("school owners always land on their group console", () => {
  for (const target of ["", "/home", "/", "/payment?tab=orders", "//evil.example/"])
    assert.equal(workspaceRedirectTarget(target, true), "/group");
});
test("ordinary accounts preserve safe creator destinations", () => {
  assert.equal(workspaceRedirectTarget("", false), "/home");
  assert.equal(workspaceRedirectTarget("/payment?tab=orders", false), "/payment?tab=orders");
  assert.equal(workspaceRedirectTarget("//evil.example/", false), "/home");
});

test('platform administrators are never forced into a school portal by a payout relationship', () => {
  for (const role of ['admin', 'super_admin']) {
    for (const target of ['', '/home', '/group', '/group?school=SCHOOL', '/channel']) {
      assert.equal(workspaceRedirectTarget(target, true, role), '/home');
    }
    assert.equal(workspaceRedirectTarget('/payment?tab=orders', true, role), '/payment?tab=orders');
  }
});
