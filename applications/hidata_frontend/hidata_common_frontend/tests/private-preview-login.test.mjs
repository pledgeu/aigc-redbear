import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";
import * as vue from "vue";
import { workspaceOrigin } from "@hidata/frontend-sdk/workspace-navigation";
import { renderToString } from "vue/server-renderer";
import { parse } from "@vue/compiler-sfc";
import * as redirects from "../src/features/auth/model/auth-redirect.ts";

const read = file => readFileSync(new URL("../src/pages/login/" + file, import.meta.url), "utf8");
const template = parse(read("LoginPage.vue")).descriptor.template.content;
const admin = "https://admin-aigc.redbearai.com";

// Exercise the login component and rendered form without real browser storage or requests.
async function loginPage(flag, query = {}, referralCode = "", stored = "", smsFlag = "false") {
  const requests = [], destinations = [];
  let mount;
  const modules = {
    vue: { ...vue, onMounted: fn => { mount = fn; }, onBeforeUnmount() {} },
    "vue-router": {
      useRoute: () => ({ query, params: { referralCode } }),
      useRouter: () => ({ replace: target => destinations.push(target) }),
    },
    "@hidata/frontend-sdk/workspace-navigation": {
      workspaceOrigin: app => workspaceOrigin(app, { VITE_ADMIN_APP_URL: admin }, new URL("https://aigc.redbearai.com")),
    },
    "../../features/auth/model/auth-redirect": redirects,
    "../../features/auth/api/referral": {
      resolveReferral: async code => { requests.push(code); return { kind: "personal" }; },
    },
    "@/features/channel/api/channel-api": {
      workspaceDestination: async path => redirects.workspaceRedirectTarget(path, false),
    },
    "../../shared/config/runtime": { mockEnabled: false },
    "../../shared/api/auth": { fetchCurrentUser: async () => ({}), saveAuthSession() {} },
    "./api/login-api": {
      requestAuth: async (path, data) => {
        requests.push([path, data]);
        return { authenticated: true };
      },
    },
  };
  const exports = {};
  const code = ts.transpileModule(
    read("login-page.ts")
      .replace("import.meta.env.VITE_PRIVATE_PREVIEW", JSON.stringify(flag) ?? "undefined")
      .replace("import.meta.env.VITE_SMS_LOGIN_ENABLED", JSON.stringify(smsFlag)),
    { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } },
  ).outputText;
  const navigate = target => destinations.push(target);
  new Function("require", "exports", "window", "document", "sessionStorage", "fetch", "setInterval", code)(
    key => {
      if (/\.(svg|mp4|jpg)$/.test(key)) return { default: key };
      assert.ok(key in modules, key);
      return modules[key];
    },
    exports,
    { location: { assign: navigate, replace: navigate }, matchMedia: () => ({ matches: true, addEventListener() {} }) },
    { addEventListener() {} },
    { getItem: () => stored, setItem() {}, removeItem() {} },
    async url => { requests.push(url); return { ok: true, json: async () => ({ success: true, data: { enabled: true } }) }; },
    () => 1,
  );
  const state = exports.default.setup();
  await mount();
  await vue.nextTick();
  const app = vue.createSSRApp({ template, setup: () => state });
  app.component("RouterLink", { template: "<a><slot /></a>" });
  return { html: await renderToString(app), state, requests, destinations };
}

test("private preview ignores registration links and cached invitations without contacting SMS or referral APIs", async () => {
  for (const [query, path, stored] of [[{ mode: "register", ref: "P-URL" }], [{}, "P-PATH"], [{}, "", "P-STORED"]]) {
    const { html, requests, state } = await loginPage("true", query, path, stored);
    assert.match(html, /内测期间仅限已开通的账号登录。/);
    assert.match(html, /name="account"/);
    assert.match(html, /name="password"/);
    assert.doesNotMatch(html, /验证码|邀请码|手机号|注册|login-tabs/);
    for (const mode of ["phone", "register"]) state.switchMode(mode);
    assert.equal(state.activeMode.value, "login");
    await state.sendCode();
    await state.submitRegister();
    await state.submitPhoneLogin();
    assert.deepEqual(requests, []);
  }
});

test("private preview shows account information and preserves admin and creator return URLs", async () => {
  for (const [redirect, expected] of [
    [admin + "/users?page=2#account", admin + "/users?page=2#account"],
    [admin + ".example.com/dashboard", "/home"],
    ["/canvas/new?node=1", "/canvas/new?node=1"],
    ["https://untrusted.example/", "/home"],
  ]) {
    const { html, state, requests, destinations } = await loginPage("true", { redirect, mode: "register", ref: "P-URL" });
    assert.match(html, /href="\/legal\/terms.html"/);
    assert.match(html, /href="\/legal\/privacy.html"/);
    Object.assign(state.loginForm, { account: "demo", password: "fixture" });
    assert.match(html, /账号使用说明/);
    assert.match(html, /数据处理说明/);
    assert.doesNotMatch(html, /同意|用户协议|隐私政策|type="checkbox"/);
    await state.submitLogin();
    assert.deepEqual(requests, [["/login", { account: "demo", password: "fixture" }]]);
    assert.deepEqual(destinations, [expected]);
  }
});

test("public login and referral registration work without SMS configuration or a phone number", async () => {
  const { html, requests, state } = await loginPage(undefined);
  assert.doesNotMatch(html, /手机号|验证码/);
  assert.match(html, /注册账号/);
  assert.deepEqual(requests, []);
  state.switchMode("phone");
  assert.equal(state.activeMode.value, "login");
  await state.sendCode();
  await state.submitPhoneLogin();
  assert.deepEqual(requests, []);
  const invited = await loginPage("false", { ref: "P-INVITED" });
  assert.match(invited.html, /name="register-account"/);
  assert.doesNotMatch(invited.html, /手机号|验证码|奖励|赠送积分/);
  assert.deepEqual(invited.requests, ["P-INVITED"]);
  Object.assign(invited.state.registerForm, { account: "小画家", password: "fixture", confirmPassword: "fixture" });
  await invited.state.submitRegister();
  assert.deepEqual(invited.requests.at(-1), ["/register", { account: "小画家", password: "fixture", referral_code: "P-INVITED" }]);
});

test("account-only registration and login submit the exact credentials and restore the requested route", async () => {
  for (const account of ["abc", "123", "创作者", "a".repeat(100)]) {
    const { state, requests, destinations, html } = await loginPage("false", { mode: "register", redirect: "/canvas/new" });
    assert.doesNotMatch(html, /register-phone|register-sms-code|手机号|验证码/);
    assert.match(html, /name="confirm-password"/);
    Object.assign(state.registerForm, { account, password: "123456", confirmPassword: "123456" });
    assert.doesNotMatch(html, /同意|用户协议|隐私政策|type="checkbox"/);
    await state.submitRegister();
    assert.deepEqual(requests, [["/register", { account, password: "123456" }]]);
    assert.deepEqual(destinations, ["/canvas/new"]);
    state.switchMode("login");
    Object.assign(state.loginForm, { account, password: "123456" });
    await state.submitLogin();
    assert.deepEqual(requests.at(-1), ["/login", { account, password: "123456" }]);
  }
});

test("invalid accounts, invalid passwords and mismatched confirmation do not start registration", async () => {
  const { state, requests } = await loginPage("false", { mode: "register" });
  for (const [account, password = "fixture", confirmPassword = password] of [
    ["ab"], ["a".repeat(101)], ["a bc"], ["a\u200bbc"], ["a\u0001bc"], ["abc", "12345"], ["abc", "      "],
    ["abc", "x".repeat(129)], ["abc", "fixture", "different"],
  ]) {
    Object.assign(state.registerForm, { account, password, confirmPassword });
    await state.submitRegister();
    assert.ok(state.errorMessage.value);
  }
  assert.deepEqual(requests, []);
});

test("SMS login is opt-in and remains disabled during private preview", async () => {
  const login = await loginPage("false", {}, "", "", "true");
  assert.deepEqual(login.requests, ["/api/auth/sms/config"]);
  assert.match(login.html, /手机号登录/);
  const preview = await loginPage("true", {}, "", "", "true");
  assert.deepEqual(preview.requests, []);
  assert.doesNotMatch(preview.html, /手机号|验证码|注册/);
});
