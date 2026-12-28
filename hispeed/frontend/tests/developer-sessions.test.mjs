import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { compileScript, parse } from "@vue/compiler-sfc";
import ts from "typescript";
import * as vue from "vue";

// Exercise the actual page scripts, replacing only the router, browser and API.
async function page(name, { shared = true, sessions, status = 200 } = {}) {
  const source = readFileSync(
    new URL(`../src/pages/${name}.vue`, import.meta.url),
    "utf8",
  );
  const { descriptor } = parse(source);
  const script = compileScript(descriptor, { id: name }).content;
  const { outputText } = ts.transpileModule(
    script.replaceAll("import.meta.env.VITE_MAIN_APP_URL", '"https://www.example.com"').replaceAll(
      "import.meta.env.VITE_HISPEED_HIDATA_AUTH",
      JSON.stringify(String(shared)),
    ),
    {
      compilerOptions: {
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2022,
      },
    },
  );
  const calls = [],
    mounted = [];
  const replace = (url) => calls.push(["redirect", url]);
  const browser = {
    location: { replace },
    confirm: () => true,
    addEventListener() {},
  };
  const deps = {
    vue: {
      ...vue,
      provide() {},
      onMounted: (fn) => mounted.push(fn),
      onBeforeUnmount() {},
    },
    "vue-router": {
      useRouter: () => ({ replace }),
      useRoute: () => ({ meta: {}, query: {} }),
    },
    "@/shared/config/runtime": { mockEnabled: false },
    "@/shared/api/auth": {
      getCachedUser: () => null,
      clearAuthSession: () => calls.push(["clear"]),
      authFetch: async (url, { method }) => {
        calls.push([method, url]);
        return Response.json(
          { success: status === 200, data: sessions },
          { status },
        );
      },
    },
    "./workspace": { createWorkspace: () => ({}) },
    "./api": {},
    "./console.css": {},
    "@element-plus/icons-vue": {},
    "@hidata/frontend-sdk/language-switcher": {},
  };
  const auth = deps["@/shared/api/auth"];
  const client = readFileSync(
    new URL("../src/shared/api/auth.ts", import.meta.url),
    "utf8",
  );
  const logout = client
    .split("export const logoutAuthSession = ")[1]
    .split("export const fetchCurrentUser")[0];
  auth.logoutAuthSession = new Function(
    "authFetch",
    "clearAuthSession",
    "return " + logout,
  )(auth.authFetch, auth.clearAuthSession);
  const exports = {};
  new Function("require", "exports", "window", "document", outputText)(
    (id) => deps[id],
    exports,
    browser,
    browser,
  );
  const state = exports.default.setup({}, { expose() {} });
  for (const fn of mounted) await fn();
  return { state, calls };
}

test("HiData session list marks current device and revokes one device at a time", async () => {
  const { state, calls } = await page("security/SessionsPage", {
    sessions: [
      { id: "first", current: true },
      { id: "second", current: false },
    ],
  });
  assert.deepEqual(
    state.items.value.map((item) => item.is_current),
    [true, false],
  );
  await state.revokeOthers();
  await state.revoke(state.items.value[1]);
  assert.deepEqual(calls, [
    ["GET", "/api/auth/sessions"],
    ["DELETE", "/api/auth/sessions/second"],
  ]);
  await state.revoke(state.items.value[0]);
  assert.deepEqual(calls.slice(2), [
    ["DELETE", "/api/auth/sessions/first"],
    ["clear"],
    ["redirect", "/login?reason=expired"],
  ]);
});

test("standalone device list keeps the existing bulk revoke API", async () => {
  const { state, calls } = await page("security/SessionsPage", {
    shared: false,
    sessions: {
      items: [
        { id: "first", is_current: true },
        { id: "second", is_current: false },
      ],
    },
  });
  await state.revokeOthers();
  assert.deepEqual(calls.at(-1), ["POST", "/api/auth/sessions/revoke-others"]);
  assert.deepEqual(
    state.items.value.map((item) => item.id),
    ["first"],
  );
});

test("HiData logout clears cached identity and returns to login only on success", async () => {
  const { state, calls } = await page("developers/DeveloperConsole");
  await Promise.all([state.logout(), state.logout()]);
  assert.deepEqual(calls, [
    ["POST", "/api/auth/logout"],
    ["clear"],
    ["redirect", "/login"],
  ]);
  const failed = await page("developers/DeveloperConsole", { status: 403 });
  await failed.state.logout();
  assert.deepEqual(failed.calls, [["POST", "/api/auth/logout"]]);
  assert.equal(failed.state.logoutFailed.value, true);
  assert.equal(failed.state.loggingOut.value, false);
});
