import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { parse, compileScript } from "@vue/compiler-sfc";
import * as vue from "vue";

const directory = new URL("../src/pages/developers/", import.meta.url);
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
    if (!(id in dependencies))
      throw new Error(`Unexpected import: ${name} -> ${id}`);
    return dependencies[id];
  }, exports);
  return exports;
}

const renderer = vue.createRenderer({
  createElement: (type) => ({
    type,
    tagName: type.toUpperCase(),
    options: [],
    close() {},
    showModal() {},
    props: {},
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
      useRouter: () => ({ replace: async () => {} }),
    },
    "@element-plus/icons-vue": {
      CopyDocument: quiet,
      Document: quiet,
      Right: quiet,
      Star: quiet,
      StarFilled: quiet,
    },
    "./api": apiModule,
    "./workspace": { useWorkspace: () => workspace },
    "./task-reader": reader,
    "./capabilities": {
      isSpeech: () => false,
      mediaIcon: () => quiet,
      mediaLabels: { image: "图片" },
      samplePrompt: () => "A ceramic cup",
      taskLabels: {},
    },
    "./model-access": sourceModule("model-access.ts", {}),
    "./parameter-json": sourceModule("parameter-json.ts", {}),
    "./file-inputs": sourceModule("file-inputs.ts", {}),
    "./FileInputs.vue": fileInputs,
    "./CodeExample.vue": quiet,
    "./TaskOutput.vue": sourceModule("TaskOutput.vue", {
      "./api": apiModule,
      "./downloads": { downloadOutput: async () => {}, downloadText() {} },
    }),
    "./ResultToolbar.vue": quiet,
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
  await page.timer(450);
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
  await page.timer(450);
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

test("the real media form labels video roles and updates required group feedback", async (t) => {
  const helpers = sourceModule("file-inputs.ts", {});
  const component = sourceModule("FileInputs.vue", {
    "./api": { api: {}, humanError: (error) => error.message },
    "./capabilities": { roleLabels: helpers.roleLabels },
    "./file-inputs": helpers,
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
    find(root, (node) => node.type === "strong" && text(node) === "参考视频"),
  );
  assert.doesNotMatch(text(root), /input_video|reference_video/);
});

test("clicking generate immediately replaces the empty preview with submitting feedback", async (t) => {
  const page = mountPlayground(t);
  await page.timer(450);
  assert.equal(page.button().props.disabled, false);
  page.submit();
  await flush();
  assert.equal(page.submissions.length, 1);
  assert.equal(page.button().props.disabled, true);
  assert.match(text(page.output()), /正在提交|提交中/);
  assert.doesNotMatch(text(page.output()), /等待生成图片|左侧配置/);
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
  await page.timer(450);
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
  await page.timer(450);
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
  await page.timer(450);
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
  await page.timer(450);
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
  await page.timer(450);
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

test("expired quote cannot submit and instead requests a fresh quote", async (t) => {
  const page = mountPlayground(t);
  await page.timer(450);
  const now = Date.now();
  t.mock.method(Date, "now", () => now + 300_001);
  page.submit();
  await flush();
  assert.equal(page.submissions.length, 0);
  assert.equal(page.button().props.disabled, true);
  await page.timer(450);
  assert.equal(page.button().props.disabled, false);
});

test("elapsed feedback follows the real clock and freezes when a terminal result is visible", async (t) => {
  let now = 100_000;
  t.mock.method(Date, "now", () => now);
  const page = mountPlayground(t);
  await page.timer(450);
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
  await page.timer(450);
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
  const page = mountPlayground(t);
  await page.timer(450);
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

test("video metadata readiness and image load failures both leave the loading stage recoverable", async (t) => {
  const page = mountPlayground(t);
  await page.timer(450);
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
  const app = renderer.createApp({
    render: () =>
      vue.h(component, {
        task: task.value,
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
