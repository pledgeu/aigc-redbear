import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parse, compileScript } from "@vue/compiler-sfc";
import ts from "typescript";
import * as vue from "vue";
import * as modelDisplay from "@hidata/frontend-sdk/model-display";

// v-model checks the element's root type even with a custom renderer.
globalThis.Document = class Document {};
globalThis.ShadowRoot = class ShadowRoot {};

function component(call, pricingApi) {
  const file = pricingApi ? "pricing/PricingPage.vue" : "open-platform/ModelOperations.vue";
  const filename = fileURLToPath(new URL("../src/pages/" + file, import.meta.url));
  const { descriptor } = parse(readFileSync(filename, "utf8"), { filename });
  const source = compileScript(descriptor, { id: "model-pricing-test", inlineTemplate: true }).content;
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const exports = {};
  new Function("require", "exports", code)((name) => {
    if (name === "vue") return vue;
    if (name === "@hidata/frontend-sdk/model-display") return modelDisplay;
    if (name === "./api") return { call };
    if (name === "../../api/admin" && pricingApi) return pricingApi;
    throw new Error(name);
  }, exports);
  return exports.default;
}

const renderer = vue.createRenderer({
  createElement: (type) => ({ type, tagName: type.toUpperCase(), props: {}, children: [], options: [], parent: null, addEventListener() {}, removeEventListener() {}, getRootNode: () => ({ activeElement: null }) }),
  createText: (text) => ({ text, children: [], parent: null }),
  createComment: () => ({ text: "", children: [], parent: null }),
  setText: (node, text) => { node.text = text; },
  setElementText: (node, text) => { node.text = text; node.children = []; },
  patchProp: (node, key, _previous, value) => { node.props[key] = value; },
  insert(node, parent, anchor = null) {
    if (node.parent) node.parent.children.splice(node.parent.children.indexOf(node), 1);
    const index = anchor ? parent.children.indexOf(anchor) : -1;
    parent.children.splice(index < 0 ? parent.children.length : index, 0, node); node.parent = parent;
  },
  remove(node) { if (node.parent) node.parent.children.splice(node.parent.children.indexOf(node), 1); },
  parentNode: (node) => node.parent,
  nextSibling: (node) => node.parent?.children[node.parent.children.indexOf(node) + 1] || null,
});
function find(node, predicate) { if (predicate(node)) return node; for (const child of node.children) { const result = find(child, predicate); if (result) return result; } }
const text = (node) => (node.text || "") + node.children.map(text).join("");
const flush = async () => { await Promise.resolve(); await vue.nextTick(); await Promise.resolve(); await vue.nextTick(); };

test("confirmed and unpriced video rows stay read-only while legacy prices remain editable", async () => {
  const rows = [
    { name: "HappyWan Prime", model_code: "redbearhub-happywan-prime", video_prices: [
      { unit: "second", resolution: "480p", text: "0.3465", image: "0.3465", video: "0.3465", input_video: "0.2079" },
    ] },
    { name: "Seedance", model_code: "seedance2.5", video_prices: [
      { unit: "million_tokens", resolution: "1080p", text: "61.599999", image: "61.599999", video: "36.8", input_video: null },
    ] },
    { name: "Unpriced", model_code: "seedance2.5-s", video_prices: [] },
    { name: "RedBear Hub Text", model_code: "redbearhub-qwen3.6-flash", sale: { multiplier: "1.25" }, revision: 9 },
  ];
  const calls = [];
  const queries = [];
  const page = component(null, {
    fetchModulePricing: async (_module, keyword) => {
      queries.push(keyword);
      return { modules: { canvas: "画布" }, items: rows };
    },
    saveModulePricing: async (...args) => calls.push(args),
  });
  const root = { children: [] };
  const app = renderer.createApp(page);
  app.mount(root); await flush();
  try {
    assert.match(text(root), /1 元 = 100 积分换算，向上取整/);
    assert.doesNotMatch(text(root), /实时询价|redbear\s*hub/i);
    assert.ok(text(root).includes("www.aicrb.com · happywan-prime"));
    assert.equal(text(root).match(/修改定价/g)?.length, 1);
    assert.match(text(root), /暂未定价/);
    const button = label => find(root, node => node.type === "button" && text(node) === label);
    const search = find(root, node => node.props?.["aria-label"] === "搜索模型");
    search.props["onUpdate:modelValue"]("www.aicrb.com · happywan-prime");
    await flush();
    button("查询").props.onClick(); await flush();
    assert.equal(queries.at(-1), "redbearhub-happywan-prime");
    for (const expected of ["0.2079", "61.599999"]) {
      button("查看单价").props.onClick(); await flush();
      assert.ok(text(root).includes(expected));
    }
    assert.match(text(root), /元 \/ 百万 Token/);
    assert.equal(text(root).match(/输入视频加价（元 \/ 秒）/g)?.length, 1);
    assert.equal(calls.length, 0);
    button("修改定价").props.onClick(); await flush();
    assert.doesNotMatch(text(root), /redbear\s*hub/i);
    find(root, node => node.type === "form").props.onSubmit({ preventDefault() {} });
    await flush();
    assert.deepEqual(calls, [["canvas", "redbearhub-qwen3.6-flash", {
      revision: 9, sale: { mode: "multiplier", multiplier: "1.25", unit_price_cny: null }, cost_config: null,
    }]]);
  } finally { app.unmount(); }
});

for (const source of ["registered", "image", "media"]) {
  test(`${source} model shows the default and saves its own price with an expected version`, async () => {
    const calls = [], changed = [];
    const ModelOperations = component(async (...args) => { calls.push(args); return {}; });
    const root = { children: [] };
    const app = renderer.createApp({ render: () => vue.h(ModelOperations, {
      publication: { public_id: "sample", active_version: 4, connection_id: source === "image" ? "image-id" : null, media_connection_id: source === "media" ? "media-id" : null },
      onChanged: () => changed.push(true),
    }) });
    app.mount(root); await flush();
    assert.match(text(root), /1\.5 倍（默认）/);
    const input = find(root, (node) => node.type === "input");
    input.props["onUpdate:modelValue"]("2.25");
    find(root, (node) => node.type === "form").props.onSubmit({ preventDefault() {} });
    await flush();
    assert.deepEqual(calls, [["/models/sample/retail-price", { expected_version: 4, multiplier: "2.25" }, "PUT"]]);
    assert.equal(changed.length, 1); app.unmount();
  });
}

test("restore default sends null and conflicts are visible without a success event", async () => {
  const calls = [], changed = [];
  const ModelOperations = component(async (...args) => { calls.push(args); throw new Error("模型版本已变化，请刷新后重试"); });
  const root = { children: [] };
  const app = renderer.createApp({ render: () => vue.h(ModelOperations, {
    publication: { public_id: "custom", active_version: 2, retail_multiplier: "2", retail_price_source: "model" },
    onChanged: () => changed.push(true),
  }) });
  app.mount(root); await flush();
  assert.match(text(root), /2 倍（单独设置）/);
  find(root, (node) => node.type === "button" && /恢复默认/.test(text(node))).props.onClick();
  await flush();
  assert.deepEqual(calls, [["/models/custom/retail-price", { expected_version: 2, multiplier: null }, "PUT"]]);
  assert.match(text(root), /模型版本已变化/); assert.equal(changed.length, 0); app.unmount();
});
