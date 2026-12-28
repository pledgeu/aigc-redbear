import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { resolve } from "node:path";
import ts from "typescript";
import { parse, compileScript } from "@vue/compiler-sfc";
import * as vue from "vue";

const directory = process.env.HISPEED_FRONTEND_SOURCE
  ? pathToFileURL(resolve(process.env.HISPEED_FRONTEND_SOURCE, "src/pages/developers") + "/")
  : new URL("../src/pages/developers/", import.meta.url);
function sourceModule(name, dependencies) {
  const filename = fileURLToPath(new URL(name, directory));
  let source = readFileSync(filename, "utf8");
  if (name.endsWith(".vue")) {
    const { descriptor } = parse(source, { filename });
    source = compileScript(descriptor, {
      id: name,
      inlineTemplate: true,
    }).content;
  }
  const code = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;
  const exports = {};
  new Function("require", "exports", code)((id) => {
    if (id === "vue") return vue;
    if (id === "./output-preview") return sourceModule("output-preview.ts", dependencies);
    if (id === "./OutputVideo.vue") return sourceModule("OutputVideo.vue", dependencies);
    if (id === "./hidata-compat") return dependencies[id] ?? { hiDataApi: false };
    if (id === "./playground-form" || id === "./generation-quote" || id === "./dashboard-data")
      return sourceModule(id.slice(2) + ".ts", dependencies);
    if (!(id in dependencies))
      throw new Error(`Unexpected import: ${name} -> ${id}`);
    return dependencies[id];
  }, exports);
  return exports;
}

const modelAccess = sourceModule("model-access.ts", {});
const customerView = sourceModule("customer-view.ts", {
  "./model-access.ts": modelAccess,
});

const renderer = vue.createRenderer({
  createElement: (type) => ({
    type,
    tagName: type.toUpperCase(),
    options: [],
    close() {},
    showModal() {},
    props: {},
    style: {},
    children: [],
    parent: null,
    addEventListener() {},
    removeEventListener() {},
    setAttribute() {},
    removeAttribute() {},
  }),
  createText: (text) => ({ text, children: [], parent: null }),
  createComment: () => ({ text: "", children: [], parent: null }),
  setText: (node, text) => {
    node.text = text;
  },
  setElementText: (node, text) => {
    node.text = text;
    node.children = [];
  },
  patchProp: (node, key, _old, value) => {
    node.props[key] = value;
  },
  insert(node, parent, anchor = null) {
    if (node.parent)
      node.parent.children.splice(node.parent.children.indexOf(node), 1);
    const index = anchor ? parent.children.indexOf(anchor) : -1;
    parent.children.splice(index < 0 ? parent.children.length : index, 0, node);
    node.parent = parent;
  },
  remove(node) {
    if (node.parent)
      node.parent.children.splice(node.parent.children.indexOf(node), 1);
    node.parent = null;
  },
  parentNode: (node) => node.parent,
  nextSibling: (node) =>
    node.parent?.children[node.parent.children.indexOf(node) + 1] || null,
  insertStaticContent(content, parent, anchor = null) {
    const node = { text: content, children: [], parent };
    const index = anchor ? parent.children.indexOf(anchor) : -1;
    parent.children.splice(index < 0 ? parent.children.length : index, 0, node);
    return [node, node];
  },
});
const quiet = { render: () => null };
const text = (node) => (node.text || "") + node.children.map(text).join("");
function find(node, predicate) {
  if (predicate(node)) return node;
  for (const child of node.children) {
    const found = find(child, predicate);
    if (found) return found;
  }
}
const byClass = (root, name) =>
  find(root, (node) => node.props?.class?.split(" ").includes(name));
const flush = async () => {
  await vue.nextTick();
  await new Promise(setImmediate);
  await vue.nextTick();
};
function deferred() {
  let resolve, reject;
  const promise = new Promise((a, b) => {
    resolve = a;
    reject = b;
  });
  return { promise, resolve, reject };
}

function mountPlayground(t, overrides = {}) {
  const redirects = [];
  const timers = new Map();
  let timerId = 0;
  const originalWindow = globalThis.window,
    originalDocument = globalThis.document;
  globalThis.window = {
    location: { assign: (url) => redirects.push(url) },
    setTimeout: (fn, delay) => {
      timers.set(++timerId, { fn, delay });
      return timerId;
    },
    clearTimeout: (id) => timers.delete(id),
    setInterval: (fn, delay) => {
      timers.set(++timerId, { fn, delay, interval: true });
      return timerId;
    },
    clearInterval: (id) => timers.delete(id),
  };
  globalThis.document = { hidden: false };
  const accepted = deferred(),
    reads = [],
    submissions = [];
  const api = {
    quote: async () => ({
      quoted_points: 3,
      expires_at: new Date(Date.now() + 300_000).toISOString(),
    }),
    submit: (...args) => {
      submissions.push(args);
      return accepted.promise;
    },
    task: (...args) => {
      const read = deferred();
      reads.push({ args, ...read });
      return read.promise;
    },
    ...overrides,
  };
  class ApiError extends Error {
    constructor(status, message) {
      super(message);
      this.status = status;
      this.retryAfterMs = 0;
    }
  }
  const apiModule = {
    api,
    ApiError,
    humanError: (error) => error.message,
    isTerminal: (status) =>
      ["succeeded", "failed", "cancelled"].includes(status),
    statuses: {
      queued: "排队中",
      running: "生成中",
      succeeded: "已完成",
      failed: "失败",
      cancelled: "已取消",
    },
    points: (number) => String(number),
    publicBaseUrl: () => "/api/open/v1",
  };
  const polling = sourceModule("polling.ts", {});
  const reader = sourceModule("task-reader.ts", {
    "./api": apiModule,
    "./polling": polling,
  });
  const model = {
    id: "flux-2",
    name: "Flux 2",
    modality: "image",
    task_type: "text_to_image",
    description: "Fixture",
    parameters: {},
    defaults: {},
    input_schema: {},
    file_inputs: { min_files: 0, roles: [] },
  };
  const route = vue.reactive({ params: { modelId: model.id }, query: {} });
  const workspace = {
    active: vue.ref({ id: "application" }),
    models: vue.ref([model]),
    catalog: { loading: vue.ref(false), error: vue.ref("") },
    go: () => "/",
    usage: { refresh() {} },
    wallet: { refresh() {} },
    preferences: vue.ref({ favorites: [] }),
    toggleFavorite() {},
  };
  let updateFiles;
  const fileInputs = {
    props: ["app", "rules", "files"],
    emits: ["update:files", "busy"],
    setup(_props, { emit }) {
      updateFiles = (files) => emit("update:files", files);
      return () => null;
    },
  };
  const dependencies = {
    "vue-router": {
      useRoute: () => route,
      useRouter: () => ({ replace: async (next) => { route.query = next.query; } }),
    },
    "@element-plus/icons-vue": {
      CopyDocument: quiet,
      Document: quiet,
      Right: quiet,
      Star: quiet,
      StarFilled: quiet,
    },
    "./api": apiModule,
    "./artwork": { artwork: [] },
    "./workspace": { useWorkspace: () => workspace },
    "./task-reader": reader,
    "./capabilities": {
      isSpeech: () => false,
      mediaIcon: () => quiet,
      mediaLabels: { image: "图片" },
      samplePrompt: () => "A ceramic cup",
      taskLabels: {},
    },
    "./model-access": modelAccess,
    "./parameter-json": sourceModule("parameter-json.ts", {}),
    "./form-display": sourceModule("form-display.ts", {}),
    "./customer-view": customerView,
    "./file-inputs": sourceModule("file-inputs.ts", {}),
    "./FileInputs.vue": fileInputs,
    "./SeedanceSettings.vue": sourceModule("SeedanceSettings.vue", {}),
    "./CodeExample.vue": quiet,
    "./PromptTools.vue": quiet,
    "./TaskOutput.vue": sourceModule("TaskOutput.vue", {
    "./OutputTransfer.vue": quiet,
      "./api": apiModule,
      "./InputMaterials.vue": quiet,
      "./downloads": { downloadOutput: async () => {}, downloadText() {} },
    }),
    "./ResultToolbar.vue": {
      emits: ["refresh"],
      setup(_, { emit }) {
        return () => vue.h("button", { class: "test-refresh-result", onClick: () => emit("refresh") });
      },
    },
    "./RecentOutputs.vue": quiet,
  };
  const component = sourceModule(
    "DeveloperPlayground.vue",
    dependencies,
  ).default;
  const root = { children: [] };
  const app = renderer.createApp(component);
  app.component("RouterLink", {
    render() {
      return vue.h("a", null, this.$slots.default?.());
    },
  });
  app.mount(root);
  t.after(() => {
    app.unmount();
    globalThis.window = originalWindow;
    globalThis.document = originalDocument;
  });
  return {
    root,
    redirects,
    accepted,
    submissions,
    reads,
    route,
    workspace,
    apiModule,
    polling,
    files(value) {
      assert.ok(updateFiles, "The media input component must be mounted");
      updateFiles(value);
    },
    async timer(delay) {
      const entry = [...timers].find(([, value]) => value.delay === delay);
      assert.ok(entry, `Missing ${delay}ms timer`);
      if (!entry[1].interval) timers.delete(entry[0]);
      entry[1].fn();
      await flush();
    },
    submit: () =>
      find(root, (node) => node.type === "form").props.onSubmit({
        preventDefault() {},
      }),
    output: () => byClass(root, "dev-play-output-panel"),
    button: () => byClass(root, "dev-run"),
  };
}

const videoFileRules = {
  min_files: 1,
  max_files: 4,
  roles: [
    { role: "input_video", type: "video", required: false, max_count: 1 },
    { role: "reference_video", type: "video", required: false, max_count: 2 },
    { role: "reference_audio", type: "audio", required: false, max_count: 1 },
  ],
  required_groups: [["input_video", "reference_video"]],
};

test("switching between API and experience preserves the live input form", async (t) => {
  const scenario = mountPlayground(t);
  await flush();
  const form = find(scenario.root, (node) => node.type === "form");
  const layout = byClass(scenario.root, "dev-play-layout");
  assert.ok(form);
  scenario.route.query.tab = "api";
  await flush();
  assert.equal(layout.style.display, "none");
  assert.equal(find(scenario.root, (node) => node.type === "form"), form);
  delete scenario.route.query.tab;
  await flush();
  assert.notEqual(layout.style.display, "none");
  assert.equal(find(scenario.root, (node) => node.type === "form"), form);
});

test("customer result cards never render old supplier costs or markups", async (t) => {
  const component=sourceModule("TaskOutput.vue", {
    "./OutputTransfer.vue": quiet,
    "./api":{points:String,statuses:{succeeded:"已完成"},isTerminal:()=>true},
    "./InputMaterials.vue":quiet,
    "./downloads":{downloadOutput:async()=>{},downloadText(){}},
  }).default;
  const root={children:[]};
  const task={task_id:"private-display",status:"succeeded",parameters:{},outputs:[],quoted_points:152,charged_points:88,
    billing:{supplier_cost:"0.58477",multiplier:"1.5",charged_amount:"0.88",settled:true}};
  const app=renderer.createApp({render:()=>vue.h(component,{task})});
  app.mount(root);t.after(()=>app.unmount());await flush();
  assert.doesNotMatch(text(root),/供应商|成本|倍率|0\.58477|0\.88|1\.5/);
  assert.match(text(root),/报价 152 积分/);
  assert.match(text(root),/实扣 88 积分/);
});

test("legacy catalog metadata cannot appear in model-page pricing footers",async(t)=>{
  const page=mountPlayground(t);
  page.workspace.models.value[0].supplier={category:"image",name:"PRIVATE_SUPPLIER",price_note:"PRIVATE_MARGIN"};
  page.workspace.models.value[0].pricing={multiplier:"1.5"};
  await flush();
  assert.doesNotMatch(text(page.root),/PRIVATE_SUPPLIER|PRIVATE_MARGIN|售价按成本/);
});

test("API response projection removes private JSON without losing Retry-After",async()=>{
  const polling=sourceModule("polling.ts",{});
  const task={task_id:"same-id",model:"fixture",status:"running",outputs:[],parameters:{},quoted_points:152,charged_points:0,
    billing:{supplier_cost:"0.58477",multiplier:"1.5",settled:false}};
  const auth={getCachedUser:()=>null,authFetch:async()=>new Response(JSON.stringify(task),{headers:{"Retry-After":"23"}})};
  const module=sourceModule("api.ts",{
    "@/shared/api/auth":auth,"../../services/auth":auth,
    "./polling":polling,"./customer-view":customerView,"./upload-ticket":{},
  });
  const result=await module.api.task("app","same-id");
  assert.equal(result.task_id,"same-id");
  assert.doesNotMatch(JSON.stringify(result),/supplier_cost|multiplier|0\.58477/);
  assert.equal(polling.nextTaskPollDelay(result),23000);
});

test("a missing video group blocks both quotes and direct submit until a video is added", async (t) => {
  const quotes = [];
  const page = mountPlayground(t, {
    quote: async (...args) => {
      quotes.push(args);
      return {
        quoted_points: 3,
        expires_at: new Date(Date.now() + 300_000).toISOString(),
      };
    },
  });
  page.workspace.models.value[0].file_inputs = videoFileRules;
  await flush();
  page.files([{ file_id: 1, role: "reference_audio" }]);
  await flush();
  await page.timer(250);
  assert.equal(quotes.length, 0);
  assert.equal(page.button().props.disabled, true);
  page.submit();
  await flush();
  assert.equal(page.submissions.length, 0);
  page.files([
    { file_id: 1, role: "reference_audio" },
    { file_id: 2, role: "input_video" },
  ]);
  await flush();
  await page.timer(250);
  assert.equal(quotes.length, 1);
  assert.equal(page.button().props.disabled, false);
  page.submit();
  await flush();
  assert.equal(page.submissions.length, 1);
  assert.deepEqual(page.submissions[0][1].input_files, [
    { file_id: 1, role: "reference_audio" },
    { file_id: 2, role: "input_video" },
  ]);
});

test("first-frame mode blocks quoting and submission until its uploaded image is present", async (t) => {
  const quotes = [];
  const page = mountPlayground(t, { quote: async (...args) => {
    quotes.push(args);
    return {quoted_points:3,expires_at:new Date(Date.now()+300000).toISOString()};
  }});
  page.workspace.models.value = [{...page.workspace.models.value[0],
    parameters:{mode:{type:"string",enum:["text-to-video","first-frame"]}},
    defaults:{mode:"first-frame"},
    file_inputs:{min_files:0,max_files:2,roles:[{role:"supplier_images",type:"image",max_count:2}]},
  }];
  await flush();
  await page.timer(250);
  assert.equal(quotes.length,0);
  assert.equal(page.button().props.disabled,true);
  page.submit(); await flush();
  assert.equal(page.submissions.length,0);
  page.files([{file_id:42,role:"supplier_images"}]); await flush();
  await page.timer(250);
  assert.equal(quotes.length,1);
  assert.equal(page.button().props.disabled,false);
});

test("the real media form labels video roles and updates required group feedback", async (t) => {
  const helpers = sourceModule("file-inputs.ts", {});
  const component = sourceModule("FileInputs.vue", {
    "./api": { api: {}, humanError: (error) => error.message },
    "./MaterialPicker.vue": quiet,
    "./capabilities": { roleLabels: helpers.roleLabels },
    "./file-inputs": helpers,
    "./InputMaterials.vue": sourceModule("InputMaterials.vue", {
      "./api": {
        api: {
          file: async (_app, id) => ({
            file_id: id,
            name: "素材",
            type: id === 1 ? "audio" : "video",
          }),
          fileUrl: (_app, id) => "/inputs/" + id,
        },
      },
      "./file-inputs": helpers,
    }).default,
  }).default;
  const files = vue.ref([{ file_id: 1, role: "reference_audio" }]);
  const root = { children: [] };
  const app = renderer.createApp({
    render: () =>
      vue.h(component, {
        app: "fixture",
        rules: videoFileRules,
        files: files.value,
      }),
  });
  app.mount(root);
  t.after(() => app.unmount());
  assert.match(text(root), /至少提供一项：输入视频 \/ 参考视频/);
  assert.match(text(root), /参考音频/);
  files.value.push({ file_id: 2, role: "reference_video" });
  await flush();
  assert.match(text(root), /✓ 已满足：输入视频 \/ 参考视频/);
  assert.ok(
    find(
      root,
      (node) => node.type === "strong" && text(node).endsWith("参考视频"),
    ),
  );
  assert.doesNotMatch(text(root), /input_video|reference_video/);
});

test("clicking generate immediately replaces the empty preview with submitting feedback", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  assert.equal(page.button().props.disabled, false);
  page.submit();
  await flush();
  assert.equal(page.submissions.length, 1);
  assert.equal(page.button().props.disabled, true);
  assert.match(text(page.output()), /正在提交|提交中/);
  assert.doesNotMatch(text(page.output()), /等待生成图片|左侧配置/);
});

test("uploading a local image shows its private preview and removal clears the submitted input", async (t) => {
  const helpers = sourceModule("file-inputs.ts", {});
  const busy = [],
    uploaded = [],
    files = vue.ref([]);
  const api = {
    upload: async (app, file, signal) => {
      uploaded.push({ app, file, signal });
      return { file_id: 7, name: "source.png", type: "image" };
    },
    file: async () => ({ file_id: 7, name: "source.png", type: "image" }),
    fileUrl: (app, id) =>
      `/api/developers/applications/${app}/files/${id}/download`,
  };
  const apiModule = { api, humanError: (error) => error.message };
  const materials = sourceModule("InputMaterials.vue", {
    "./api": apiModule,
    "./file-inputs": helpers,
  }).default;
  const component = sourceModule("FileInputs.vue", {
    "./api": apiModule,
    "./MaterialPicker.vue": quiet,
    "./capabilities": { roleLabels: helpers.roleLabels },
    "./file-inputs": helpers,
    "./InputMaterials.vue": materials,
  }).default;
  const root = { children: [] };
  const app = renderer.createApp({
    render: () =>
      vue.h(component, {
        app: "owner",
        mode: "image-edit",
        files: files.value,
        rules: {
          min_files: 0,
          max_files: 2,
          roles: [{ role: "supplier_images", type: "image", max_count: 2 }],
        },
        "onUpdate:files": (value) => {
          files.value = value;
        },
        onBusy: (value) => busy.push(value),
      }),
  });
  app.mount(root);
  t.after(() => app.unmount());
  assert.match(text(root), /至少需要一张输入图片/);
  const file = new File(["source-bytes"], "source.png", { type: "image/png" });
  await find(
    root,
    (node) => node.type === "input" && node.props.type === "file",
  ).props.onChange({ target: { files: [file], value: "chosen" } });
  await flush();
  assert.equal(uploaded.length, 1);
  assert.equal(uploaded[0].file, file);
  assert.deepEqual(busy, [true, false]);
  assert.deepEqual(files.value, [{ file_id: 7, role: "supplier_images" }]);
  assert.match(text(root), /source.png/);
  const preview = find(root, (node) => node.type === "img").props.src;
  assert.match(preview, /^blob:/);
  assert.equal(await (await fetch(preview)).text(), "source-bytes");
  assert.doesNotMatch(text(root), /至少需要一张输入图片/);
  find(
    root,
    (node) => node.type === "button" && text(node).trim() === "移除",
  ).props.onClick();
  await flush();
  assert.deepEqual(files.value, []);
  await assert.rejects(fetch(preview));
  assert.equal(
    find(root, (node) => node.type === "img"),
    undefined,
  );
});

test("switching application aborts pending input previews and discards late metadata", async (t) => {
  const first = deferred(),
    signals = [];
  const owner = vue.ref("first");
  const component = sourceModule("InputMaterials.vue", {
    "./api": {
      api: {
        file: (app, _id, signal) => {
          signals.push(signal);
          return app === "first"
            ? first.promise
            : Promise.resolve({ name: "new-owner.mp4", type: "video" });
        },
        fileUrl: (app) => "/" + app + "/private-video",
      },
    },
    "./file-inputs": sourceModule("file-inputs.ts", {}),
  }).default;
  const root = { children: [] };
  const app = renderer.createApp({
    render: () =>
      vue.h(component, {
        app: owner.value,
        files: [{ file_id: 9, role: "reference_video" }],
      }),
  });
  app.mount(root);
  t.after(() => app.unmount());
  owner.value = "second";
  await flush();
  assert.equal(signals[0].aborted, true);
  first.resolve({ name: "old-owner.png", type: "image" });
  await flush();
  assert.match(text(root), /new-owner.mp4/);
  assert.doesNotMatch(text(root), /old-owner.png/);
  assert.equal(
    find(root, (node) => node.type === "video").props.src,
    "/second/private-video",
  );
  assert.equal(
    find(root, (node) => node.type === "img"),
    undefined,
  );
});

const receipt = (status = "queued", id = "task-1") => ({
  task_id: id,
  status,
  task_type: "text_to_image",
  outputs: [],
  parameters: {},
  quoted_points: 3,
  charged_points: status === "succeeded" ? 3 : 0,
});

test("the accepted POST result appears immediately and blocks another paid submission until terminal", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.accepted.resolve(receipt());
  await flush();
  assert.match(text(page.output()), /排队中/);
  assert.equal(
    page.reads.length,
    0,
    "seeded acceptance should respect the polling interval",
  );
  assert.equal(page.button().props.disabled, true);
  page.submit();
  assert.equal(page.submissions.length, 1);
  await page.timer(2000);
  assert.equal(page.reads.length, 1);
  page.reads[0].resolve(receipt("succeeded"));
  await flush();
  assert.equal(page.button().props.disabled, false);
  assert.match(text(page.output()), /已完成/);
});

test("a completed main image stays in result-loading state until its real load event", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.accepted.resolve({
    ...receipt("succeeded"),
    outputs: [{ file_id: 1, type: "image", url: "/private/result" }],
  });
  await flush();
  assert.match(text(page.output()), /加载结果/);
  const image = find(
    page.output(),
    (node) => node.type === "img" && node.props.src === "/private/result",
  );
  assert.equal(image.props.loading, "eager");
  assert.equal(image.props.fetchpriority, "high");
  assert.equal(page.button().props.disabled, true);
  assert.doesNotMatch(text(page.output()), /下载文件|打开原文件/);
  image.props.onLoad();
  await flush();
  assert.match(text(page.output()), /已完成/);
  assert.equal(page.button().props.disabled, false);
  assert.match(text(page.output()), /下载文件/);
  assert.equal(page.reads.length, 0);
});

test("changing application aborts the old reader and late results cannot replace the new preview", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.accepted.resolve(receipt());
  await flush();
  await page.timer(2000);
  const previous = page.reads[0];
  page.workspace.active.value = { id: "other-application" };
  await flush();
  assert.equal(previous.args[2].aborted, true);
  previous.resolve({
    ...receipt("succeeded"),
    outputs: [{ type: "image", file_id: 1, url: "/old-private-result" }],
  });
  await flush();
  assert.doesNotMatch(text(page.output()), /已完成|加载结果/);
  assert.equal(
    find(page.output(), (node) => node.props?.src === "/old-private-result"),
    undefined,
  );
  assert.equal(byClass(page.output(), "dev-generation-elapsed"), undefined);
});

test("changing application during POST ignores late acceptance and never starts polling that task", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.workspace.active.value = { id: "other-application" };
  await flush();
  page.accepted.resolve(receipt());
  await flush();
  assert.equal(page.reads.length, 0);
  assert.doesNotMatch(text(page.output()), /任务详情|排队中|提交中/);
  assert.equal(byClass(page.output(), "dev-generation-elapsed"), undefined);
});

test("ambiguous POST failure restores the exact request, budget and idempotency key", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.accepted.reject(new Error("Network connection lost"));
  await flush();
  assert.match(text(page.button()), /恢复上次提交/);
  assert.match(text(page.output()), /提交结果待确认/);
  const original = JSON.parse(JSON.stringify(page.submissions[0]));
  const recovered = deferred();
  page.apiModule.api.submit = (...args) => {
    page.submissions.push(args);
    return recovered.promise;
  };
  page.submit();
  await flush();
  assert.deepEqual(page.submissions[1], original);
  assert.equal(original[1].max_points, 3);
  recovered.resolve(receipt());
  await flush();
  assert.match(text(page.output()), /排队中/);
});

for (const status of [429, 504]) {
  test(`a paid HTTP ${status} retry honors Retry-After and requires an explicit click`, async (t) => {
    let now = 100000;
    t.mock.method(Date, "now", () => now);
    const page = mountPlayground(t);
    await page.timer(250);
    page.submit();
    page.accepted.reject(Object.assign(new page.apiModule.ApiError(status, "busy"), { retryAfterMs: 12000 }));
    await flush();
    assert.equal(page.button().props.disabled, true);
    now += 11999;
    page.submit();
    await flush();
    assert.equal(page.submissions.length, 1);
    now += 1;
    await page.timer(12000);
    assert.equal(page.submissions.length, 1);
    assert.equal(page.button().props.disabled, false);
    page.apiModule.api.submit = async (...args) => { page.submissions.push(args); return receipt(); };
    page.submit();
    await flush();
    assert.deepEqual(page.submissions[1], page.submissions[0]);
  });
}

test("a denied recovery cannot discard the key from an earlier ambiguous paid submission", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.accepted.reject(new page.apiModule.ApiError(504, "timeout"));
  await flush();
  page.apiModule.api.submit = async (...args) => {
    page.submissions.push(args);
    if (page.submissions.length === 2) throw new page.apiModule.ApiError(403, "denied");
    return receipt("running");
  };
  page.submit();
  await flush();
  assert.match(text(page.button()), /恢复上次提交/);
  page.submit();
  await flush();
  assert.deepEqual(page.submissions[2], page.submissions[0]);
  assert.match(text(page.output()), /生成中/);
});

function generationApi(fetch) {
  const auth = { getCachedUser: () => null, authFetch: fetch };
  return sourceModule("api.ts", {
    "@/shared/api/auth": auth,
    "../../services/auth": auth,
    "./polling": sourceModule("polling.ts", {}),
    "./customer-view": customerView,
    "./upload-ticket": {},
  }).api;
}

test("incomplete quotes never enable a paid submission without a budget", async (t) => {
  const api = generationApi(async () => Response.json({ success: false }));
  const page = mountPlayground(t, { quote: api.quote });
  await page.timer(250);
  page.submit();
  assert.equal(page.submissions.length, 0);
  assert.equal(page.button().props.disabled, true);
  assert.match(text(page.root), /重取报价/);
  for (const invalid of [
    { quoted_points: 3, expires_at: "unknown" },
    { expires_at: new Date(Date.now() + 300000).toISOString() },
    freshQuote(null), freshQuote(-1), freshQuote(1.5), freshQuote(2 ** 53),
  ]) {
    const client = generationApi(async () => Response.json(invalid));
    await assert.rejects(client.quote("app", {}), /报价/);
  }
  const free = generationApi(async () => Response.json(freshQuote(0)));
  assert.equal((await free.quote("app", {})).quoted_points, 0);
});

test("a malformed success response keeps the original submission key and request for recovery", async (t) => {
  const attempts = [];
  const api = generationApi(async (url, init) => {
    attempts.push([url, init.headers.get("Idempotency-Key"), init.body]);
    return Response.json(attempts.length === 1 ? {} : receipt());
  });
  const page = mountPlayground(t, { submit: api.submit });
  await page.timer(250);
  page.submit();
  await flush();
  assert.match(text(page.button()), /恢复上次提交/);
  page.submit();
  await flush();
  assert.ok(attempts[0][1]);
  assert.deepEqual(attempts[1], attempts[0]);
  assert.match(text(page.output()), /排队中/);
  const wrongTask = generationApi(async () => Response.json(receipt("succeeded", "other")));
  await assert.rejects(wrongTask.task("app", "task-1"), /任务/);
});

test("expired quote cannot submit and instead requests a fresh quote", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  const now = Date.now();
  t.mock.method(Date, "now", () => now + 300_001);
  page.submit();
  await flush();
  assert.equal(page.submissions.length, 0);
  assert.equal(page.button().props.disabled, true);
  await page.timer(250);
  assert.equal(page.button().props.disabled, false);
});

test("elapsed feedback follows the real clock and freezes when a terminal result is visible", async (t) => {
  let now = 100_000;
  t.mock.method(Date, "now", () => now);
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  await flush();
  now += 2400;
  await page.timer(100);
  assert.equal(text(byClass(page.output(), "dev-generation-elapsed")), "2.4s");
  page.accepted.resolve(receipt("succeeded"));
  await flush();
  now += 10_000;
  await flush();
  assert.equal(text(byClass(page.output(), "dev-generation-elapsed")), "2.4s");
});

test("manual billing reconciliation stays visible and cannot trigger another paid request", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.accepted.resolve({
    ...receipt(),
    reconciliation_required: true,
    reconciliation_manual_required: true,
  });
  await flush();
  assert.match(text(page.output()), /积分继续冻结/);
  assert.match(text(page.output()), /核对前请勿重新提交/);
  assert.equal(page.button().props.disabled, true);
  page.submit();
  assert.equal(page.submissions.length, 1);
});

test("task polling has one in-flight request and stops scheduling after a terminal response", async (t) => {
  // Cross a millisecond boundary on every clock read, as on a busy client.
  let now = 100_000;
  t.mock.method(Date, "now", () => now++);
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.accepted.resolve(receipt());
  await flush();
  await page.timer(2000);
  await assert.rejects(page.timer(2000), /Missing 2000ms timer/);
  assert.equal(page.reads.length, 1);
  page.reads[0].resolve(receipt("running"));
  await flush();
  await page.timer(2000);
  assert.equal(page.reads.length, 2);
  page.reads[1].resolve(receipt("failed"));
  await flush();
  await assert.rejects(page.timer(2000), /Missing 2000ms timer/);
  assert.equal(page.button().props.disabled, false);
});

test("historical image previews retain lazy loading and normal network priority", (t) => {
  const component = sourceModule("TaskOutput.vue", {
    "./OutputTransfer.vue": quiet,
    "./InputMaterials.vue": quiet,
    "./api": {
      isTerminal: () => true,
      points: String,
      statuses: { succeeded: "已完成" },
    },
    "./downloads": { downloadOutput: async () => {}, downloadText() {} },
  }).default;
  const root = { children: [] };
  const app = renderer.createApp(component, {
    task: {
      ...receipt("succeeded"),
      outputs: [{ type: "image", file_id: 1, url: "/history-result" }],
    },
  });
  app.mount(root);
  t.after(() => app.unmount());
  const image = find(
    root,
    (node) => node.type === "img" && node.props.src === "/history-result",
  );
  assert.equal(image.props.loading, "lazy");
  assert.equal(image.props.fetchpriority, "auto");
});

test("only a single explicit video and last-frame pair supplies a poster", () => {
  const { lastFrame, videoAspect } = sourceModule("output-preview.ts", {});
  const video = { type: "video", file_id: 1, url: "/movie" };
  const frame = { type: "image", file_id: 2, url: "/still" };
  const task = {
    parameters: { return_last_frame: true, ratio: "9:16" },
    outputs: [video, frame],
  };
  assert.equal(lastFrame(task), frame);
  assert.equal(videoAspect(task), 9 / 16);
  for (const outputs of [[video], [frame, video], [video, video, frame], [video, frame, frame]])
    assert.equal(lastFrame({ ...task, outputs }), undefined);
  for (const flag of [false, undefined, "true"])
    assert.equal(lastFrame({ ...task, parameters: { return_last_frame: flag } }), undefined);
  for (const ratio of ["auto", "adaptive", "1:0", "16:9; color: red", null])
    assert.equal(videoAspect({ parameters: { ratio } }), undefined);
  assert.equal(videoAspect({ parameters: { aspect_ratio: "16:9" } }), 16 / 9);
});

test("a poster never marks video ready and retry only recreates that player", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.accepted.resolve({
    ...receipt("succeeded"),
    parameters: { return_last_frame: true },
    outputs: [
      { type: "video", file_id: 1, url: "/movie" },
      { type: "image", file_id: 2, url: "/still" },
    ],
  });
  await flush();
  const player = () => find(page.output(), (node) => node.type === "video");
  const image = () => find(page.output(), (node) => node.props?.src === "/still");
  const original = player(), still = image();
  assert.equal(original.props.poster, "/still");
  assert.equal(original.props.preload, "metadata");
  still.props.onLoad();
  await flush();
  assert.equal(page.button().props.disabled, true);
  original.props.onError();
  await flush();
  assert.equal(page.button().props.disabled, false);
  find(page.output(), node => node.type === "button" && text(node).trim() === "重试").props.onClick();
  await flush();
  assert.notEqual(player(), original);
  assert.equal(image(), still);
  player().props.onLoadedmetadata();
  await flush();
  assert.equal(player().props.poster, "/still");
  assert.equal(page.button().props.disabled, false);
  assert.equal(page.submissions.length, 1);
  assert.equal(page.reads.length, 0);
});

test("video metadata readiness and image load failures both leave the loading stage recoverable", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  page.accepted.resolve({
    ...receipt("succeeded"),
    outputs: [
      { type: "video", file_id: 1, url: "/video-result" },
      { type: "image", file_id: 2, url: "/unavailable-image" },
    ],
  });
  await flush();
  const video = find(page.output(), (node) => node.type === "video");
  video.props.onLoadedmetadata();
  await flush();
  assert.equal(page.button().props.disabled, true);
  const image = find(
    page.output(),
    (node) => node.type === "img" && node.props.src === "/unavailable-image",
  );
  image.props.onError();
  await flush();
  assert.match(text(page.output()), /结果预览异常/);
  assert.equal(page.button().props.disabled, false);
  assert.match(text(page.output()), /下载文件/);
});

test("refreshing a completed task reloads only the failed media without another paid POST", async (t) => {
  const page = mountPlayground(t);
  await page.timer(250);
  page.submit();
  const result = {
    ...receipt("succeeded"),
    outputs: [
      { type: "video", file_id: 1, url: "/video-result" },
      { type: "image", file_id: 2, url: "/recoverable-image" },
    ],
  };
  page.accepted.resolve(result);
  await flush();
  const image = () => find(page.output(), (node) => node.type === "img" && node.props.src === "/recoverable-image");
  const video = find(page.output(), (node) => node.type === "video");
  video.props.onLoadedmetadata();
  const failed = image();
  failed.props.onError();
  await flush();
  assert.match(text(page.output()), /结果预览异常/);
  byClass(page.output(), "test-refresh-result").props.onClick();
  await flush();
  page.reads[0].resolve(structuredClone(result));
  await flush();
  assert.match(text(page.output()), /加载结果/);
  assert.notEqual(image(), failed);
  assert.equal(find(page.output(), (node) => node.type === "video"), video);
  image().props.onLoad();
  await flush();
  assert.match(text(page.output()), /已完成/);
  assert.doesNotMatch(text(page.output()), /预览异常|加载失败/);
  assert.equal(page.submissions.length, 1);
});

test("result toolbar refreshes without a paid submit and downloads the selected private output", async (t) => {
  const downloads = [],
    refreshes = [];
  const component = sourceModule("ResultToolbar.vue", {
    "@element-plus/icons-vue": {
      Refresh: quiet,
      Download: quiet,
      TopRight: quiet,
      FullScreen: quiet,
    },
    "./downloads": {
      downloadOutput: async (...args) => downloads.push(args),
      downloadText() {},
    },
  }).default;
  const task = vue.ref({
    ...receipt("succeeded"),
    outputs: [
      { type: "image", file_id: 14, url: "/private-output-14" },
      { type: "image", file_id: 15, url: "/private-output-15" },
    ],
  });
  const ready = vue.ref(false),
    root = { children: [] };
  const fullscreen = [];
  const player = {
    requestFullscreen: async () => fullscreen.push("native"),
    pause: () => fullscreen.push("paused"),
  };
  const app = renderer.createApp({
    render: () =>
      vue.h(component, {
        task: task.value,
        videoPlayer: (url) => url === "/movie" ? player : undefined,
        ready: ready.value,
        onRefresh: () => refreshes.push(1),
      }),
  });
  app.mount(root);
  t.after(() => app.unmount());
  const button = (label) =>
    find(root, (n) => n.type === "button" && n.props["aria-label"] === label);
  assert.equal(button("下载当前结果").props.disabled, true);
  button("刷新任务状态").props.onClick();
  assert.equal(refreshes.length, 1);
  assert.equal(downloads.length, 0);
  ready.value = true;
  await flush();
  assert.equal(button("下载当前结果").props.disabled, false);
  const select = find(root, (n) => n.type === "select");
  select.props["onUpdate:modelValue"](1);
  await flush();
  await button("下载当前结果").props.onClick();
  assert.equal(downloads.length, 1);
  assert.equal(downloads[0][1].url, "/private-output-15");
  const link = find(
    root,
    (n) => n.type === "a" && n.props["aria-label"] === "打开原文件",
  );
  assert.equal(link.props.href, "/private-output-15");
  assert.equal(link.props.rel, "noopener noreferrer");
  const dialog = find(root, (n) => n.type === "dialog");
  let opened = 0,
    closed = 0;
  dialog.showModal = () => opened++;
  dialog.close = () => closed++;
  button("全屏预览").props.onClick();
  assert.equal(opened, 1);
  find(
    root,
    (n) => n.type === "button" && text(n).trim() === "关闭预览 ×",
  ).props.onClick();
  assert.equal(closed, 1);
  task.value.outputs[1] = { type: "video", file_id: 16, url: "/movie" };
  await flush();
  await button("全屏预览").props.onClick();
  assert.deepEqual(fullscreen, ["native"]);
  assert.equal(opened, 1);
  player.requestFullscreen = async () => { throw new Error("unavailable"); };
  await button("全屏预览").props.onClick();
  assert.deepEqual(fullscreen, ["native", "paused"]);
  assert.equal(opened, 2);
});

test("a text model deep link redirects without quoting or mounting a generation form", async (t) => {
  let quotes = 0;
  const page = mountPlayground(t, {
    quote: async () => {
      quotes++;
      return {};
    },
  });
  page.workspace.models.value = [
    {
      id: "chat",
      name: "Chat",
      modality: "text",
      parameters: {},
      defaults: {},
    },
  ];
  page.route.params.modelId = "chat";
  await flush();
  assert.deepEqual(page.redirects, ["https://openhirouter.com"]);
  assert.equal(quotes, 0);
  assert.equal(page.submissions.length, 0);
  assert.equal(
    find(page.root, (node) => node.type === "form"),
    undefined,
  );
});

test("audio capabilities returning text still mount the media playground", async (t) => {
  const page = mountPlayground(t);
  page.workspace.models.value = [
    {
      id: "transcription",
      name: "Transcription",
      modality: "text",
      task_type: "text_to_text",
      supplier: { category: "audio" },
      parameters: {},
      defaults: {},
    },
  ];
  page.route.params.modelId = "transcription";
  await flush();
  assert.deepEqual(page.redirects, []);
  assert.ok(find(page.root, (node) => node.type === "form"));
});

test("text model links preserve native anchor navigation and media links preserve application context", () => {
  const component = sourceModule("ModelLink.vue", {
    "./model-access": sourceModule("model-access.ts", {}),
    "./workspace": {
      useWorkspace: () => ({
        go: (name, params, query) => ({
          name,
          params,
          query: { app: "private-app", ...query },
        }),
      }),
    },
  }).default;
  for (const external of [true, false]) {
    const root = { children: [] };
    const app = renderer.createApp(component, {
      model: { id: "fixture", modality: external ? "text" : "image" },
      api: true,
      class: "model-entry",
    });
    app.component("RouterLink", {
      props: ["to"],
      setup: (props) => () =>
        vue.h("a", {
          href: "/models/" + props.to.params.modelId,
          "data-app": props.to.query.app,
          "data-tab": props.to.query.tab,
        }),
    });
    app.mount(root);
    const anchor = find(root, (node) => node.type === "a");
    assert.equal(
      anchor.props.href,
      external ? "https://openhirouter.com" : "/models/fixture",
    );
    assert.equal(
      anchor.props["data-app"],
      external ? undefined : "private-app",
    );
    assert.equal(anchor.props["data-tab"], external ? undefined : "api");
    assert.equal(anchor.props.class, "model-entry");
    app.unmount();
  }
});

for (const shared of [true, false]) test(`billing uses the ${shared ? "shared" : "independent"} wallet`, async () => {
  let walletReads = 0, usageReads = 0;
  const workspace = {
    usageRows: vue.ref([]),
    wallet: { data: vue.ref({ balance: 1234, frozen_balance: 12 }), error: vue.ref(""), loading: vue.ref(false), refresh: () => walletReads++ },
    usage: { data: vue.ref({ charged_points: 30, request_count: 2, top_models: [], model_count: 0 }), error: vue.ref(""), loading: vue.ref(false), refresh: () => usageReads++ },
    active: vue.ref({ name: "Existing application" }), go: () => "/hispeed/history",
  };
  const component = sourceModule("DeveloperBilling.vue", {
    "./hidata-compat": { hiDataApi: shared },
    "@element-plus/icons-vue": { Right: quiet },
    "./api": { points: (value) => String(value ?? "—") },
    "./workspace": { useWorkspace: () => workspace },
  }).default;
  const root = { children: [] }; const app = renderer.createApp(component);
  app.component("RouterLink", { props: ["to"], setup: (props, { slots }) => () => vue.h("a", { href: props.to }, slots.default?.()) });
  app.mount(root);
  const brand = shared ? "主站" : "HiSpeed";
  assert.ok(text(root).includes(`${brand} 账户可用余额1234`));
  assert.match(text(root), shared ? /主站统一充值/ : /HiSpeed 积分充值/);
  if (!shared) assert.doesNotMatch(text(root), /HiData/);
  assert.equal(find(root, (n) => n.type === "a" && text(n).trim() === `前往 ${brand} 充值中心`).props.href, "/payment?tab=recharge");
  assert.equal(find(root, (n) => n.type === "input" && n.props.type === "radio"), undefined);
  find(root, (n) => n.type === "button" && text(n).trim() === "刷新余额").props.onClick();
  assert.equal(walletReads, 1); assert.equal(usageReads, 1);
  workspace.wallet.data.value = { balance: 2345, frozen_balance: 0 }; await flush();
  assert.ok(text(root).includes(`${brand} 账户可用余额2345`)); app.unmount();
});

test("a burst of wallet updates issues one trailing read and cancels obsolete requests", async () => {
  const { useResource } = sourceModule("workspace.ts", {
    "vue-router": {}, "./api": {}, "./shared-wallet": {}, "./model-access": modelAccess,
    "@/shared/api/auth": {}, "../../services/auth": {},
  });
  const pending = [];
  function read(signal) {
    const work = deferred();
    pending.push({ signal, ...work });
    return work.promise;
  }
  const query = vue.shallowRef(read), scope = vue.effectScope();
  const resource = scope.run(() => useResource(() => query.value, { keepDataOnRefresh: true }));
  for (let i = 0; i < 10; i++) {
    resource.refresh();
    await flush();
  }
  assert.equal(pending.length, 1);
  pending[0].resolve({ balance: 10 });
  await flush();
  assert.equal(resource.data.value.balance, 10);
  assert.equal(pending.length, 2);
  query.value = (signal) => read(signal);
  await flush();
  assert.equal(pending[1].signal.aborted, true);
  assert.equal(resource.data.value, null);
  scope.stop();
  assert.equal(pending[2].signal.aborted, true);
});

test("queued refreshes cannot bypass a failed resource's retry policy", async () => {
  const { useResource } = sourceModule("workspace.ts", {
    "vue-router": {}, "./api": { humanError: (cause) => cause.message },
    "./shared-wallet": {}, "./model-access": modelAccess,
    "@/shared/api/auth": {}, "../../services/auth": {},
  });
  for (const status of [401, 429, 504]) {
    const scope = vue.effectScope(), pending = [];
    const read = () => {
      const work = deferred();
      pending.push(work);
      return work.promise;
    };
    const resource = scope.run(() => useResource(() => read, { keepDataOnRefresh: true }));
    resource.refresh();
    const cause = Object.assign(new Error(String(status)), { status, retryAfterMs: status === 401 ? 0 : 12000 });
    pending[0].reject(cause);
    await flush();
    assert.equal(pending.length, 1, `unexpected retry after HTTP ${status}`);
    assert.equal(resource.loading.value, false);
    assert.equal(resource.failure.value, cause);
    assert.equal(resource.error.value, String(status));
    scope.stop();
  }
});

test("wallet refresh keeps the last balance but an account query change clears stale data", async () => {
  const { useResource } = sourceModule("workspace.ts", {
    "vue-router": {}, "./api": {}, "./shared-wallet": {}, "./model-access": sourceModule("model-access.ts", {}),
    "@/shared/api/auth": {}, "../../services/auth": {},
  });
  const pending = [], read = () => { const d = deferred(); pending.push(d); return d.promise; };
  const query = vue.shallowRef(read); const scope = vue.effectScope();
  const resource = scope.run(() => useResource(() => query.value, { keepDataOnRefresh: true }));
  pending[0].resolve({ balance: 12 }); await flush(); resource.refresh(); await flush();
  assert.equal(resource.data.value.balance, 12); assert.equal(resource.loading.value, true);
  query.value = () => Promise.resolve({ balance: 25 }); await flush();
  pending[1].resolve({ balance: 999 }); await flush();
  assert.equal(resource.data.value.balance, 25); scope.stop();
});

test("media generator selector switches request IDs, keeps compatible inputs and resets parameters", async (t) => {
  const quotes = [];
  const page = mountPlayground(t, {
    quote: async (...args) => {
      quotes.push(args);
      return {
        quoted_points: 3,
        expires_at: new Date(Date.now() + 300000).toISOString(),
      };
    },
  });
  page.workspace.models.value = [
    {
      id: "doubao-seedream-5-5",
      name: "Seedream 5.5",
      modality: "image",
      task_type: "text_to_image",
      parameters: { size: { default: "2K" } },
      defaults: { size: "2K" },
      file_inputs: {
        min_files: 0,
        max_files: 10,
        roles: [{ role: "reference_image", type: "image", max_count: 10 }],
      },
    },
    {
      id: "gpt-image-2.6-flare",
      name: "GPT Image 2.6 Flare",
      modality: "image",
      task_type: "text_to_image",
      parameters: { quality: { default: "high" } },
      defaults: { quality: "high" },
      file_inputs: {
        min_files: 0,
        max_files: 16,
        roles: [{ role: "reference_image", type: "image", max_count: 16 }],
      },
    },
    {
      id: "chat",
      name: "Text model",
      modality: "text",
      task_type: "text_to_text",
      parameters: {},
      defaults: {},
      protocols: { openai_chat: { available: true } },
    },
    {
      id: "viduq3",
      name: "Vidu Q3",
      modality: "video",
      task_type: "text_to_video",
      parameters: {},
      defaults: {},
    },
  ];
  page.route.meta = { generatorModality: "image" };
  page.route.query = { model: "chat", tab: "api" };
  await flush();
  assert.match(text(page.root), /图片生成器/);
  assert.match(text(page.root), /hispeed\/seedream-5.5/);
  let selector = find(
    page.root,
    (n) => n.type === "select" && n.props["aria-label"] === "生成模型",
  );
  assert.deepEqual(
    selector.children
      .filter((n) => n.type === "option")
      .map((n) => n.props.value),
    ["doubao-seedream-5-5", "gpt-image-2.6-flare"],
  );
  page.files([{ file_id: 42, role: "reference_image" }]);
  await flush();
  selector.props.onChange({ target: { value: "gpt-image-2.6-flare" } });
  await flush();
  assert.equal(page.route.query.model, "gpt-image-2.6-flare");
  assert.equal(page.route.query.tab, undefined);
  await page.timer(250);
  assert.equal(quotes.at(-1)[1].model, "gpt-image-2.6-flare");
  assert.deepEqual(quotes.at(-1)[1].input_files, [{ file_id: 42, role: "reference_image" }]);
  assert.deepEqual(quotes.at(-1)[1].parameters, { quality: "high" });
  page.submit();
  await flush();
  assert.equal(page.submissions[0][1].model, "gpt-image-2.6-flare");
  selector = find(
    page.root,
    (n) => n.type === "select" && n.props["aria-label"] === "生成模型",
  );
  assert.equal(selector.props.disabled, true);
  selector.props.onChange({ target: { value: "doubao-seedream-5-5" } });
  await flush();
  assert.equal(page.route.query.model, "gpt-image-2.6-flare");
});

test("workspace limits both media and direct links to visible models, preserving saved IDs and wallet", async (t) => {
  const catalog = [
    {id:"deepseek-v4-pro", name:"DeepSeek", modality:"text", protocols:{openai_chat:{available:true}}},
    {id:"claude-sonnet-5", name:"CL", modality:"text", protocols:{openai_chat:{available:true}}},
    {id:"doubao-seedream-5-5",name:"豆包 Seedream",modality:"image"},
    {id:"viduq3",name:"Vidu Q3",modality:"video"},
    {id:"whisper-1",name:"GT 语音",modality:"text",supplier:{category:"audio"}},
    {id:"voice-clone",name:"海螺 音色克隆",modality:"text",supplier:{category:"audio"}},
    {id:"dreamkey-seedance-2-5",name:"Seedance 2.5 海外版",modality:"video"},
  ];
  const route=vue.reactive({name:"developer-dashboard",params:{},query:{}});
  const auth={getCachedUser:()=>({id:1})};
  const api = generationApi(async (url) => {
    assert.equal(url, "/api/developers/models");
    return Response.json({items: catalog.map((item) => ({parameters: {}, defaults: {}, ...item}))});
  });
  const module = sourceModule("workspace.ts", {
    "vue-router": {useRoute: () => route, useRouter: () => ({replace: async () => {}})},
    "./api": {
      api: {
        models: api.models,
        apps: async () => ({items: []}),
        balance: async () => ({balance: 120, frozen_balance: 8}),
        entitlement: async () => ({enabled: true}),
      },
      humanError: (error) => error.message,
    },
    "./shared-wallet": {syncSharedWallet: () => () => {}},
    "./model-access": modelAccess,
    "@/shared/api/auth": auth,
    "../../services/auth": auth,
  });
  let workspace;const app=renderer.createApp({setup(){workspace=module.createWorkspace();return()=>null;}});app.mount({children:[]});t.after(()=>app.unmount());await flush();
  assert.deepEqual(workspace.models.value.map(m=>m.id),["doubao-seedream-5-5","viduq3","voice-clone"]);
  assert.equal(workspace.models.value[0].name,"Seedream 5.5");
  assert.deepEqual(workspace.catalog.data.value.items.map(m=>m.id), ["deepseek-v4-pro","doubao-seedream-5-5","viduq3","voice-clone"]);
  workspace.preferences.value.favorites = ["whisper-1"];
  workspace.toggleFavorite("doubao-seedream-5-5");
  assert.deepEqual(workspace.preferences.value.favorites,["whisper-1","doubao-seedream-5-5"]);
  assert.deepEqual(workspace.favoriteModels.value.map(m=>m.id),["doubao-seedream-5-5"]);
  assert.deepEqual(workspace.wallet.data.value,{balance:120,frozen_balance:8});
});

test("leaving an unavailable task or reuse link restores the workspace without accepting a bad application link", async (t) => {
  const route = vue.reactive({ name: "developer-history", params: {}, query: {} });
  const auth = { getCachedUser: () => ({ id: 1 }) };
  const delayedContext = deferred();
  const api = {
    models: async () => ({ items: [] }),
    apps: async () => ({ items: [{ id: "one" }, { id: "two" }] }),
    balance: async () => ({ balance: 0 }),
    entitlement: async () => ({}),
    usage: async (app) => ({ app }),
    taskContext: async (id) => {
      if (id === "delayed") return delayedContext.promise;
      if (id === "valid") return { application_id: "two" };
      throw new Error("任务不存在");
    },
  };
  const router = { replace: async ({ params, query }) => Object.assign(route, { params, query }) };
  const module = sourceModule("workspace.ts", {
    "vue-router": { useRoute: () => route, useRouter: () => router },
    "./api": { api, humanError: (err) => err.message },
    "./shared-wallet": { syncSharedWallet: () => () => {} },
    "./model-access": modelAccess,
    "@/shared/api/auth": auth,
    "../../services/auth": auth,
  });
  let workspace;
  const app = renderer.createApp({
    setup() {
      workspace = module.createWorkspace();
      return () => null;
    },
  });
  app.mount({ children: [] });
  t.after(() => app.unmount());
  route.params.taskId = "valid";
  await flush();
  assert.equal(workspace.active.value.id, "two");
  for (const [field, key] of [["params", "taskId"], ["query", "reuse"]]) {
    route[field][key] = "missing";
    await flush();
    assert.equal(workspace.active.value, undefined);
    assert.match(workspace.selectionError.value, /任务/);
    delete route[field][key];
    await flush();
    assert.equal(workspace.selectionError.value, "");
    assert.equal(workspace.active.value.id, "two");
    assert.equal(workspace.usage.data.value.app, "two");
  }
  route.query.app = "invalid";
  await flush();
  assert.equal(workspace.active.value, undefined);
  assert.match(workspace.selectionError.value, /应用/);

  // The route guard may still be verifying the session after selecting an app.
  route.params.taskId = "delayed";
  await flush();
  const navigation = deferred();
  router.replace = async (next) => {
    await navigation.promise;
    Object.assign(route, next);
  };
  const switchApp = workspace.selectApp("one");
  delayedContext.resolve({ application_id: "two" });
  await flush();
  navigation.resolve();
  await switchApp;
  await flush();
  assert.equal(workspace.active.value.id, "one");
});

function mountMaterialForm(t, api, options = {}, hiDataApi = false) {
  class ApiError extends Error {
    constructor(status, message) {
      super(message);
      this.status = status;
    }
  }
  const helpers = sourceModule("file-inputs.ts", {});
  const deps = {
    "./hidata-compat": { hiDataApi },
    "./api": {
      api: {
        fileUrl: (app, id) => "/private/" + app + "/" + id,
        ...api,
      },
      ApiError,
      humanError: (error) => error.message,
    },
    "./file-inputs": helpers,
  };
  const component = sourceModule("FileInputs.vue", {
    ...deps,
    "./InputMaterials.vue": sourceModule("InputMaterials.vue", deps).default,
    "./MaterialPicker.vue": sourceModule("MaterialPicker.vue", deps).default,
  }).default;
  const root = { children: [] };
  const state = vue.reactive({
    app: "owner",
    mode: "first-last",
    rules: {
      min_files: 0,
      max_files: 4,
      roles: [
        {
          role: "supplier_images",
          type: "image",
          max_count: 4,
          max_bytes: 2048,
        },
      ],
    },
    files: [],
    ...options,
  });
  const busy = [];
  const app = renderer.createApp({
    render: () =>
      vue.h(component, {
        ...state,
        "onUpdate:files": (files) => {
          state.files = files;
        },
        onBusy: (value) => busy.push(value),
      }),
  });
  app.mount(root);
  t.after(() => app.unmount());
  return {
    state,
    root,
    busy,
    ApiError,
    button: (label) =>
      find(
        root,
        (n) => n.type === "button" && text(n).trim().startsWith(label),
      ),
    select: (name) =>
      find(root, (n) => n.props?.["aria-label"] === "选择 " + name),
    upload: (...names) =>
      find(
        root,
        (n) => n.type === "input" && n.props.type === "file",
      ).props.onChange({
        target: {
          files: names.map(
            (name) => new File([name], name, { type: "image/png" }),
          ),
        },
      }),
  };
}

test("HiData reuses successful history and local previews without requesting the file index", {
  skip: Boolean(process.env.HISPEED_FRONTEND_SOURCE),
}, async (t) => {
  const calls = [];
  const page = mountMaterialForm(t, {
    file: async () => { calls.push("metadata"); },
    files: async () => { calls.push("index"); },
    history: async (app, filter) => {
      calls.push([app, filter]);
      return {
        items: [{
          task_id: "GT321",
          status: "succeeded",
          outputs: [{ file_id: 51, type: "image" }],
        }],
        total: 1,
      };
    },
    upload: async (_, file) => ({ file_id: 52, name: file.name, type: "image" }),
  }, { files: [{ file_id: 50, role: "supplier_images" }] }, true);
  await flush();
  assert.match(text(page.root), /文件 #50/);
  assert.doesNotMatch(text(page.root), /正在读取素材|使用素材 ID|从素材库选择/);
  page.button("从历史生成结果选择").props.onClick();
  await flush();
  page.select("生成结果 #51").props.onClick();
  await flush();
  page.button("添加所选").props.onClick();
  await flush();
  assert.equal(
    find(page.root, (n) => n.type === "img").props.src,
    "/api/developers/applications/owner/generations/GT321/outputs/51",
  );
  page.state.files = [];
  await flush();
  await page.upload("new.png");
  await flush();
  assert.match(find(page.root, (n) => n.type === "img").props.src, /^blob:/);
  assert.deepEqual(calls, [
    ["owner", { archived: false, status: "succeeded", limit: 12, offset: 0 }],
  ]);
});

test("guide limits HiData instructions to supported HTTP and image routes while standalone keeps SDKs", {
  skip: Boolean(process.env.HISPEED_FRONTEND_SOURCE),
}, (t) => {
  for (const hiDataApi of [true, false]) {
    const component = sourceModule("DeveloperDocs.vue", {
      "./hidata-compat": { hiDataApi },
      "./ConnectionGuide.vue": quiet,
      "./workspace": { useWorkspace: () => ({ go: () => ({}), models: vue.ref([]) }) },
      "./api": { publicBaseUrl: () => "https://example.org/api/open/v1" },
      "./sdk-guide": sourceModule("sdk-guide.ts", {}),
      "@element-plus/icons-vue": { Right: quiet },
    }).default;
    const root = { children: [] };
    const app = renderer.createApp(component);
    app.component("RouterLink", quiet);
    app.mount(root);
    t.after(() => app.unmount());
    const rendered = text(root);
    assert.match(rendered, /POST \/images\/generations/);
    assert.match(rendered, /POST \/api\/open\/v1\/files\/uploads/);
    assert.match(rendered, /\/api\/compat\/wavespeed\/v3/);
    assert.match(rendered, /GET \/predictions\/\{id\}\/result/);
    for (const path of [
      "/images/edits", "stream=true", "/chat/completions", "/predictions/scroll",
      "/media/upload/binary", "GET /files/{file_id}", "WaveSpeed SDK",
    ]) assert.equal(rendered.includes(path), !hiDataApi, path);
  }
});

test("library selection reuses application file IDs across pages in selection order without new uploads", async (t) => {
  const calls = [];
  const page = mountMaterialForm(t, {
    files: async (app, filter, signal) => {
      calls.push({ app, filter, signal });
      return {
        items: filter.offset
          ? [
              {
                file_id: 20,
                type: "image",
                source: "generation",
                name: "ignored.png",
              },
            ]
          : [
              {
                file_id: 10,
                type: "image",
                source: "upload",
                name: "first.png",
              },
              {
                file_id: 11,
                type: "image",
                source: "upload",
                name: "large.png",
                size_bytes: 2049,
              },
              {
                file_id: 12,
                type: "audio",
                source: "upload",
                name: "wrong.wav",
              },
            ],
        total: 13,
      };
    },
  });
  assert.equal(calls.length, 0);
  page.button("从素材库选择").props.onClick();
  await flush();
  assert.equal(calls[0].app, "owner");
  assert.deepEqual(calls[0].filter, { type: "image", limit: 12, offset: 0 });
  assert.equal(page.button("超过大小限制").props.disabled, true);
  assert.doesNotMatch(text(page.root), /wrong.wav/);
  page.select("first.png").props.onClick();
  page.button("下一页").props.onClick();
  await flush();
  assert.equal(calls[0].signal.aborted, true);
  assert.equal(calls[1].filter.offset, 12);
  page.select("生成结果 #20").props.onClick();
  await flush();
  page.button("添加所选").props.onClick();
  await flush();
  assert.deepEqual(page.state.files, [
    { file_id: 10, role: "supplier_images" },
    { file_id: 20, role: "supplier_images" },
  ]);
  assert.match(text(page.root), /1. 首帧.*2. 尾帧/);
  assert.equal(
    find(page.root, (n) => n.type === "img").props.src,
    "/private/owner/10",
  );
  assert.equal(calls[1].signal.aborted, true);
  page.button("交换首尾帧").props.onClick();
  await flush();
  assert.deepEqual(
    page.state.files.map((file) => file.file_id),
    [20, 10],
  );
});

test("an older file index falls back to private app outputs, never on a denied request", async (t) => {
  let status = 403;
  const calls = [];
  const page = mountMaterialForm(t, {
    files: async () => {
      throw new page.ApiError(status, "禁止访问");
    },
    history: async (app, filter) => {
      calls.push({ app, filter });
      return {
        items: [
          {
            task_id: "GT123",
            status: "succeeded",
            outputs: [
              {
                file_id: "15",
                type: "image",
                url: "https://example.org/untrusted",
              },
            ],
          },
        ],
        total: 1,
      };
    },
  });
  page.button("从素材库选择").props.onClick();
  await flush();
  assert.equal(calls.length, 0);
  assert.match(text(page.root), /禁止访问/);
  status = 405;
  page.button("重试").props.onClick();
  await flush();
  assert.deepEqual(calls, [
    {
      app: "owner",
      filter: { archived: false, status: "succeeded", limit: 12, offset: 0 },
    },
  ]);
  assert.equal(
    find(page.root, (n) => n.type === "img").props.src,
    "/api/developers/applications/owner/generations/GT123/outputs/15",
  );
  page.select("生成结果 #15").props.onClick();
  await flush();
  page.button("添加所选").props.onClick();
  await flush();
  assert.deepEqual(page.state.files, [
    { file_id: 15, role: "supplier_images" },
  ]);
});

test("changing application cancels the material picker and drops late results", async (t) => {
  const result = deferred();
  let signal;
  const page = mountMaterialForm(t, {
    files: (_, __, requestSignal) => {
      signal = requestSignal;
      return result.promise;
    },
  });
  page.button("从素材库选择").props.onClick();
  await flush();
  page.state.app = "second";
  await flush();
  assert.equal(signal.aborted, true);
  result.resolve({
    items: [
      { file_id: 7, type: "image", source: "upload", name: "secret.png" },
    ],
    total: 1,
  });
  await flush();
  assert.equal(
    find(page.root, (n) => n.type === "dialog"),
    undefined,
  );
  assert.doesNotMatch(text(page.root), /secret.png/);
});

test("bounded parallel uploads preserve selection order and do not resume after cancellation", async (t) => {
  const calls = [];
  const page = mountMaterialForm(
    t,
    {
      upload: (app, file, signal) => {
        const work = deferred();
        calls.push({ app, file, signal, ...work });
        return work.promise;
      },
    },
    { mode: "multi-reference" },
  );
  await page.upload("1", "2", "3", "4", "5");
  assert.equal(calls.length, 0);
  const pending = page.upload("1", "2", "3", "4");
  await flush();
  assert.equal(calls.length, 3);
  const finish = (index) =>
    calls[index].resolve({
      file_id: index + 1,
      type: "image",
      name: calls[index].file.name,
    });
  finish(2);
  await flush();
  assert.equal(calls.length, 4);
  finish(3);
  finish(0);
  finish(1);
  await pending;
  await flush();
  assert.deepEqual(
    page.state.files.map((file) => file.file_id),
    [1, 2, 3, 4],
  );
  page.state.files = [];
  await flush();
  const cancelled = page.upload("5", "6", "7", "8");
  await flush();
  page.button("取消上传").props.onClick();
  assert.equal(calls[4].signal.aborted, true);
  finish(4);
  finish(5);
  finish(6);
  await cancelled;
  assert.equal(calls.length, 7);
  assert.deepEqual(page.state.files, []);
  assert.deepEqual(page.busy, [true, false, true, false]);
});

test("a failed first frame never promotes the completed tail frame", async (t) => {
  const page = mountMaterialForm(t, {
    upload: async (_, file) => {
      if (file.name === "first") throw new Error("首帧失败");
      return { file_id: 12, type: "image", name: file.name };
    },
  });
  await page.upload("first", "last");
  await flush();
  assert.deepEqual(page.state.files, []);
  assert.match(text(page.root), /首帧未上传成功/);
});

test("material references always check application ownership, media type and size before use", async (t) => {
  const previous = globalThis.window;
  globalThis.window = { location: { origin: "https://example.org" } };
  t.after(() => {
    globalThis.window = previous;
  });
  const calls = [];
  const page = mountMaterialForm(t, {
    file: async (app, id) => {
      calls.push([app, id]);
      if (id === 1) throw new Error("无权访问");
      return {
        file_id: id,
        name: "input.png",
        type: id === 2 ? "video" : "image",
        size_bytes: id === 3 ? 4096 : 256,
      };
    },
  });
  const importRef = async (value) => {
    find(
      page.root,
      (n) => n.props?.["aria-label"] === "素材 ID 或本应用链接",
    ).props.onInput({ target: { value } });
    await flush();
    await page.button("添加素材").props.onClick();
    await flush();
  };
  await importRef(
    "https://other.example/api/developers/applications/owner/files/7",
  );
  assert.equal(calls.length, 0);
  await importRef("asset://1");
  assert.match(text(page.root), /无权访问/);
  await importRef("2");
  await importRef("3");
  assert.deepEqual(page.state.files, []);
  await importRef(
    "https://example.org/api/developers/applications/owner/files/4/download",
  );
  assert.deepEqual(calls, [
    ["owner", 1],
    ["owner", 2],
    ["owner", 3],
    ["owner", 4],
  ]);
  assert.deepEqual(page.state.files, [{ file_id: 4, role: "supplier_images" }]);
  assert.equal(
    find(page.root, (n) => n.type === "img").props.src,
    "/private/owner/4",
  );
});

test("separate frame roles stay ordered when replacing a removed first frame", async (t) => {
  const page = mountMaterialForm(
    t,
    {
      upload: async (_, file) => ({
        file_id: Number(file.name),
        name: file.name,
        type: "image",
      }),
    },
    {
      mode: undefined,
      rules: {
        min_files: 0,
        max_files: 3,
        roles: [
          { role: "first_frame", type: "image", max_count: 1 },
          { role: "last_frame", type: "image", max_count: 1 },
          { role: "reference_image", type: "image", max_count: 3 },
        ],
      },
    },
  );
  await page.upload("1", "2");
  await flush();
  assert.deepEqual(page.state.files, [
    { file_id: 1, role: "first_frame" },
    { file_id: 2, role: "last_frame" },
  ]);
  page.button("移除").props.onClick();
  await flush();
  await page.upload("3");
  await flush();
  assert.deepEqual(page.state.files, [
    { file_id: 3, role: "first_frame" },
    { file_id: 2, role: "last_frame" },
  ]);
});

const freshQuote = (quoted_points) => ({
  quoted_points,
  expires_at: new Date(Date.now() + 300_000).toISOString(),
});

function playgroundControl(page, label) {
  const control = find(
    page.root,
    (node) => node.props?.["aria-label"] === label,
  );
  assert.ok(control, "Missing form control: " + label);
  return control.props;
}

function typePrompt(page, value) {
  const input = find(
    page.root,
    (node) => node.props?.["aria-label"] === "提示词",
  );
  // A browser changes the textarea's value before dispatching its input event.
  input.value = value;
  input.props["onUpdate:modelValue"](value);
}

test("a 250 ms edit debounce cancels stale quotes and rejects a late higher budget", async (t) => {
  const quotes = [];
  const page = mountPlayground(t, {
    quote: (app, input, signal) => {
      const work = deferred();
      quotes.push({ app, input, signal, ...work });
      return work.promise;
    },
  });
  await page.timer(250);
  assert.equal(quotes.length, 1);
  typePrompt(page, "云层上的");
  typePrompt(page, "云层上的纸飞机");
  await flush();
  assert.equal(quotes[0].signal.aborted, true);
  assert.equal(quotes.length, 1);
  assert.equal(page.button().props.disabled, true);
  await page.timer(250);
  assert.equal(quotes.length, 2);
  assert.equal(quotes[1].input.prompt, "云层上的纸飞机");
  assert.equal(quotes[1].signal.aborted, false);
  await assert.rejects(page.timer(250), /Missing 250ms timer/);
  quotes[1].resolve(freshQuote(7));
  await flush();
  quotes[0].resolve(freshQuote(999));
  await flush();
  page.submit();
  assert.equal(page.submissions.length, 1);
  assert.equal(page.submissions[0][1].prompt, "云层上的纸飞机");
  assert.equal(page.submissions[0][1].max_points, 7);
});

function editingModel(id, max = 3) {
  return {
    id,
    name: id,
    modality: "image",
    task_type: "text_to_image",
    parameters: {
      mode: {
        type: "string",
        enum: ["text-to-image", "image-edit", "multi-reference"],
      },
    },
    defaults: { mode: "text-to-image" },
    file_inputs: {
      min_files: 0,
      max_files: max,
      roles: [{ role: "supplier_images", type: "image", max_count: max }],
    },
  };
}

test("resolution and music hints match in the form and the API schema without altering raw model data", () => {
  const hints = [
    ["doubao-seedream-5-5", "resolution", /2K 档位/],
    ["muse-video", "resolution", /720p 档位/],
    ["music", "duration", /时长.*浮动/],
    ["music", "sample_rate", /转码不会提升原始音质/],
  ];
  for (const [id, name, help] of hints) {
    const rule = { type: "string", description: "2848×1600", default: "original" };
    const model = customerView.customerModel({
      id, parameters: { [name]: rule }, input_schema: { properties: { [name]: rule } },
    });
    assert.match(model.parameters[name].description, help);
    assert.deepEqual(model.input_schema.properties[name], model.parameters[name]);
    assert.equal(model.parameters[name].default, "original");
    assert.equal(rule.description, "2848×1600");
  }
});

test("new Suno songs collapse empty source fields but preserve required fields and user input", async (t) => {
  const page = mountPlayground(t);
  page.workspace.models.value = [{
    id: "music", name: "Suno Music", task_type: "text_to_audio", modality: "audio",
    defaults: { operation: "generate", mode: "song" },
    parameters: {
      mode: { type: "string", enum: ["song", "instrumental"] },
      operation: { type: "string", title: "操作", enum: ["generate", "extend"] },
      continue_clip_id: { type: "string", title: "续写源 clip" },
      cover_audio_url: { type: "string", title: "翻唱源音频" },
      clip_id: { type: "string", title: "必要参数", required: true },
    },
  }];
  page.route.meta = { generatorModality: "audio" };
  page.route.query = { model: "music" };
  await flush();
  const label = (name) => find(page.root, (node) => node.type === "label" && text(node).includes(name));
  const toggle = () => find(page.root, (n) => n.type === "button" && text(n).includes("翻唱和剪辑参数"));
  assert.ok(label("必要参数"));
  assert.equal(label("续写源 clip"), undefined);
  toggle().props.onClick();
  await flush();
  assert.ok(label("翻唱源音频"));
  toggle().props.onClick();
  const operation = find(label("操作"), (node) => node.type === "select");
  operation.props["onUpdate:modelValue"]("extend");
  await flush();
  assert.equal(toggle(), undefined);
  const clip = find(label("续写源 clip"), (n) => n.type === "input");
  clip.value = "clip-44";
  clip.props["onUpdate:modelValue"](clip.value);
  operation.props["onUpdate:modelValue"]("generate");
  await flush();
  assert.ok(label("续写源 clip"));
  assert.equal(label("翻唱源音频"), undefined);
  find(page.root, (n) => n.type === "button" && text(n).includes("高级参数")).props.onClick();
  await flush();
  assert.equal(JSON.parse(byClass(page.root, "dev-mono-textarea").value).continue_clip_id, "clip-44");
});

test("advanced JSON survives switching models in the same app without leaking to another model or app", async (t) => {
  const page = mountPlayground(t);
  page.workspace.models.value = [editingModel("first"), editingModel("second")];
  page.route.meta = { generatorModality: "image" };
  page.route.query = { model: "first" };
  await flush();
  const choose = async (value) => {
    playgroundControl(page, "生成模型").onChange({ target: { value } });
    await flush();
  };
  find(page.root, (n) => n.type === "button" && text(n).includes("高级参数")).props.onClick();
  await flush();
  const raw = '{"mode":"text-to-image","example":{"a":1}}';
  byClass(page.root, "dev-mono-textarea").props["onUpdate:modelValue"](raw);
  await choose("second");
  assert.equal(byClass(page.root, "dev-mono-textarea"), undefined);
  await choose("first");
  assert.equal(byClass(page.root, "dev-mono-textarea").value, raw);
  await choose("second");
  page.workspace.active.value = { id: "other" };
  await flush();
  await choose("first");
  assert.equal(byClass(page.root, "dev-mono-textarea"), undefined);
});

test("switching models preserves an edited prompt and only the compatible reference files", async (t) => {
  const page = mountPlayground(t);
  page.workspace.models.value = [
    editingModel("first"),
    editingModel("second", 1),
  ];
  page.route.meta = { generatorModality: "image" };
  page.route.query = { model: "first" };
  await flush();
  const prompt = "把图中的窗外改成下雪的街道，保持主体不变";
  typePrompt(page, prompt);
  const first = { file_id: 41, role: "supplier_images" };
  page.files([first, { file_id: 42, role: "supplier_images" }]);
  await flush();
  playgroundControl(page, "生成模型").onChange({ target: { value: "second" } });
  await flush();
  await page.timer(250);
  page.submit();
  assert.equal(page.submissions.length, 1);
  const [, request] = page.submissions[0];
  assert.equal(request.model, "second");
  assert.equal(request.prompt, prompt);
  assert.deepEqual(request.input_files, [first]);
  assert.equal(request.parameters.mode, "image-edit");
});

test("removing the last auto-selected reference restores text mode, while manual choices persist", async (t) => {
  const quotes = [];
  const page = mountPlayground(t, {
    quote: async (_, request) => {
      quotes.push(request);
      return freshQuote(2);
    },
  });
  page.workspace.models.value = [editingModel("flux-2")];
  await flush();
  const file = { file_id: 51, role: "supplier_images" };
  page.files([file]);
  await page.timer(250);
  assert.equal(quotes.at(-1).parameters.mode, "image-edit");
  page.files([]);
  await page.timer(250);
  assert.equal(quotes.length, 2);
  assert.equal(quotes.at(-1).parameters.mode, "text-to-image");
  assert.equal(quotes.at(-1).input_files, undefined);
  page.files([file]);
  await flush();
  const select = playgroundControl(page, "生成方式");
  select["onUpdate:modelValue"]("multi-reference");
  select.onChange?.({ target: { value: "multi-reference" } });
  await page.timer(250);
  assert.equal(quotes.at(-1).parameters.mode, "multi-reference");
  page.files([]);
  await flush();
  assert.equal(page.button().props.disabled, true);
  page.submit();
  assert.equal(page.submissions.length, 0);
  page.files([file]);
  await page.timer(250);
  assert.equal(quotes.length, 4);
  assert.equal(quotes.at(-1).parameters.mode, "multi-reference");
});

function backgroundReader(t, seed, retryAfter) {
  const originalWindow = globalThis.window;
  const originalDocument = globalThis.document;
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 100_000 });
  globalThis.window = { setTimeout, clearTimeout };
  const doc = Object.assign(new EventTarget(), { hidden: true });
  globalThis.document = doc;
  const reads = [];
  const polling = sourceModule("polling.ts", {});
  polling.retainPollingHint(seed, retryAfter);
  class ApiError extends Error {}
  const { useTaskReader } = sourceModule("task-reader.ts", {
    "./polling": polling,
    "./api": {
      api: {
        task: (app, id, signal) => {
          const work = deferred();
          reads.push({ app, id, signal, ...work });
          return work.promise;
        },
      },
      isTerminal: (status) =>
        ["succeeded", "failed", "cancelled"].includes(status),
      humanError: (error) => error.message,
      ApiError,
    },
  });
  const scope = vue.effectScope();
  t.after(() => {
    scope.stop();
    globalThis.window = originalWindow;
    globalThis.document = originalDocument;
  });
  const reader = scope.run(() =>
    useTaskReader(
      () => ["app", seed.task_id],
      () => ({ app: "app", task: seed }),
    ),
  );
  return {
    reader,
    reads,
    polling,
    ApiError,
    scope,
    async advance(ms) {
      t.mock.timers.tick(ms);
      await flush();
    },
    async visibility(hidden) {
      doc.hidden = hidden;
      doc.dispatchEvent(new Event("visibilitychange"));
      t.mock.timers.tick(0);
      await flush();
    },
  };
}

test("hiding a visible task before its deadline slows down the already scheduled poll", async (t) => {
  const page = backgroundReader(t, receipt("running"), null);
  await page.visibility(false);
  await page.advance(300);
  await page.visibility(true);
  await page.advance(9700 - 1);
  assert.equal(page.reads.length, 0);
  await page.advance(1);
  assert.equal(page.reads.length, 1);
});

test("manual retries honor server polling hints and never replace in-flight task reads", async (t) => {
  const page = backgroundReader(t, receipt("queued"), "8");
  await page.visibility(false);
  page.reader.retry();
  await flush();
  assert.equal(page.reads.length, 0);
  await page.advance(8000);
  page.reader.retry();
  await flush();
  assert.equal(page.reads.length, 1);
  assert.equal(page.reads[0].signal.aborted, false);
  page.reads[0].reject(Object.assign(new page.ApiError("busy"), {status: 504, retryAfterMs: 12000}));
  await flush();
  page.reader.retry();
  await flush();
  await page.advance(11999);
  assert.equal(page.reads.length, 1);
  await page.advance(1);
  assert.equal(page.reads.length, 2);
});

for (const status of [200, 408]) {
  test(`task polling recovers from an unreadable HTTP ${status} response without losing the accepted task`, async (t) => {
    const page = backgroundReader(t, receipt("queued"), null);
    await page.visibility(false);
    await page.advance(2000);
    page.reads[0].reject(Object.assign(new page.ApiError("unreadable"), { status, retryAfterMs: 6000 }));
    await flush();
    assert.equal(page.reader.task.value.status, "queued");
    await page.advance(5999);
    assert.equal(page.reads.length, 1);
    await page.advance(1);
    assert.equal(page.reads.length, 2);
    page.reads[1].resolve(receipt("succeeded"));
    await flush();
    assert.equal(page.reader.task.value.status, "succeeded");
    assert.equal(page.reader.problem.value, "");
  });
}

test("a visible task resumes at the normal deadline and overdue polls run once with no overlap", async (t) => {
  const page = backgroundReader(t, receipt("running"), null);
  await page.advance(1200);
  await page.visibility(false);
  await page.advance(799);
  assert.equal(page.reads.length, 0);
  await page.advance(1);
  assert.equal(page.reads.length, 1);
  await page.visibility(true);
  page.reads[0].resolve(receipt("running"));
  await flush();
  await page.advance(3100);
  assert.equal(page.reads.length, 1);
  await page.visibility(false);
  assert.equal(page.reads.length, 2);
  await page.visibility(true);
  await page.visibility(false);
  await page.advance(20000);
  assert.equal(page.reads.length, 2);
  page.reads[1].resolve(receipt("succeeded"));
  await flush();
  await page.visibility(true);
  await page.visibility(false);
  await page.advance(20000);
  assert.equal(page.reads.length, 2);
  assert.equal(page.reader.task.value.status, "succeeded");
});

test("foreground resumption honors task and 429 Retry-After and stops on cleanup", async (t) => {
  const page = backgroundReader(t, receipt("queued"), "8");
  await page.advance(4100);
  await page.visibility(false);
  await page.advance(3899);
  assert.equal(page.reads.length, 0);
  await page.advance(1);
  assert.equal(page.reads.length, 1);
  await page.visibility(true);
  const limited = Object.assign(new page.ApiError("稍后重试"), {
    status: 429,
    retryAfterMs: 12000,
  });
  page.reads[0].reject(limited);
  await flush();
  await page.advance(7000);
  await page.visibility(false);
  await page.advance(4999);
  assert.equal(page.reads.length, 1);
  await page.advance(1);
  assert.equal(page.reads.length, 2);
  page.scope.stop();
  assert.equal(page.reads[1].signal.aborted, true);
  page.reads[1].resolve(receipt("running"));
  await flush();
  await page.visibility(true);
  await page.visibility(false);
  await page.advance(20000);
  assert.equal(page.reads.length, 2);
});
