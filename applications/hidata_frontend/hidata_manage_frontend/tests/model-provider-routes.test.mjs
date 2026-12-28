import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { compileScript, parse } from "@vue/compiler-sfc";
import ts from "typescript";
import * as vue from "vue";

const filename = "../src/components/ModelProviderRoutes.vue";
const source = readFileSync(new URL(filename, import.meta.url), "utf8");
const { descriptor } = parse(source, { filename });
const script = compileScript(descriptor, { id: "model-provider-routes" });
const { outputText } = ts.transpileModule(script.content, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
});

function route(provider_code, enabled, available) {
  return {
    provider_code,
    provider_name: provider_code,
    model_code: provider_code + "-video",
    enabled,
    available,
  };
}

async function setup(xiaojuzi, extra = {}) {
  const policy = {
    family_code: "seedance2.5",
    display_name: "Seedance 2.5",
    primary_provider_code: "jinchuan",
    enabled_provider_codes: ["jinchuan"],
    strategy: "round_robin",
    cooldown_seconds: 45,
    routes: [
      xiaojuzi,
      route("jinchuan", true, true),
      route("other", false, false),
    ],
    ...extra,
  };
  const writes = [];
  let mount;
  const imports = {
    vue: {
      ...vue,
      onMounted: (fn) => {
        mount = fn;
      },
    },
    "@hidata/frontend-sdk/model-display": { hiModelName: (name) => name },
    "../api/admin": {
      fetchModelProviderRoutes: async () => [policy],
      fetchModelProviderRoute: async () => policy,
      saveModelProviderRoute: async (code, input) => {
        writes.push({ code, input });
        return policy;
      },
    },
    "../composables/useAdminList": { isNotFound: () => false },
  };
  const exports = {};
  new Function("require", "exports", outputText)(
    (name) => imports[name],
    exports,
  );
  const vm = exports.default.setup({}, { expose() {} });
  await mount();
  const family = vm.selected.value;
  const codes = () =>
    vm.orderedRoutes(family).map((item) => item.provider_code);
  return { vm, family, codes, writes };
}

test("retired route is absent from the editor and search without changing policy saves", async () => {
  const { vm, family, codes, writes } = await setup(
    route("xiaojuzi", false, false),
  );
  assert.deepEqual(codes(), ["jinchuan", "other"]);
  vm.keyword.value = "xiaojuzi";
  assert.equal(vm.visibleFamilies.value.length, 0);
  vm.keyword.value = "other";
  assert.equal(vm.visibleFamilies.value.length, 1);
  await vm.save(family);
  assert.deepEqual(writes, [
    {
      code: "seedance2.5",
      input: {
        enabled_provider_codes: ["jinchuan"],
        primary_provider_code: "jinchuan",
        strategy: "round_robin",
        cooldown_seconds: 45,
      },
    },
  ]);
});

test("available, enabled, and partially reported routes remain visible", async () => {
  for (const [enabled, available] of [
    [false, true],
    [true, false],
    [undefined, false],
    [false, undefined],
  ]) {
    const { codes } = await setup(route("xiaojuzi", enabled, available));
    assert.ok(codes().includes("xiaojuzi"));
  }
  const { vm, family, codes } = await setup(route("xiaojuzi", false, false), {
    enabled_provider_codes: ["jinchuan", "xiaojuzi"],
  });
  assert.deepEqual(codes(), ["jinchuan", "xiaojuzi", "other"]);
  vm.toggle(family, "xiaojuzi", { target: { checked: false } });
  await vm.reload(family);
  assert.ok(codes().includes("xiaojuzi"));
});
