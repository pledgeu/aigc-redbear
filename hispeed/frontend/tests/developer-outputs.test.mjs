import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { crc32 } from "node:zlib";
import ts from "typescript";
import { compileScript, parse } from "@vue/compiler-sfc";
import * as vue from "vue";

const directory = resolve(
  process.env.HISPEED_FRONTEND_SOURCE ||
    fileURLToPath(new URL("..", import.meta.url)),
  "src/pages/developers",
);
function load(name, deps = {}, env = {}) {
  const filename = resolve(directory, name);
  let source = readFileSync(filename, "utf8");
  if (name.endsWith(".vue")) {
    const { descriptor } = parse(source, { filename });
    source = compileScript(descriptor, { id: name }).content;
  }
  const module = ts.transpileModule(source, {
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.CommonJS,
    },
  });
  const exports = {};
  new Function("require", "exports", ...Object.keys(env), module.outputText)(
    (id) => {
      if (id === "vue") return vue;
      if (id === "./output-preview") return load("output-preview.ts");
      if (id === "./dashboard-data") return load("dashboard-data.ts");
      assert.ok(id in deps, `Unexpected import ${name} -> ${id}`);
      return deps[id];
    },
    exports,
    ...Object.values(env),
  );
  return exports;
}
const zip = load("result-zip.ts");
function fixture(authFetch, archive = zip) {
  const auth = { authFetch },
    saved = [];
  const downloads = load(
    "downloads.ts",
    {
      "@/shared/api/auth": auth,
      "../../services/auth": auth,
      "./result-zip": archive,
    },
    {
      URL: { createObjectURL: (blob) => blob, revokeObjectURL() {} },
      document: {
        createElement: () => ({
          click() {
            saved.push({ name: this.download, blob: this.href });
          },
        }),
      },
      setTimeout: (fn) => fn(),
    },
  );
  return { downloads, saved };
}
function mount(t, name, props, deps, env, emit = () => {}) {
  const component = load(name, deps, env).default;
  let state;
  const app = vue
    .createRenderer({
      createComment: () => ({}),
      insert() {},
      remove() {},
      nextSibling() {},
    })
    .createApp({
      setup() {
        state = component.setup(props, { expose() {}, emit });
        return () => null;
      },
    });
  app.mount({});
  t.after(() => app.unmount());
  return state;
}
const task = (id, ...types) => ({
  task_id: id,
  status: "succeeded",
  outputs: types.map((type, i) => ({
    file_id: i + 1,
    type,
    url: `/private/${id}/${i}?token=never-share`,
  })),
});
const media = (body, type = "image/png") =>
  new Response(body, { headers: { "Content-Type": type } });
const signal = () => new AbortController().signal;
const tick = async () => {
  await vue.nextTick();
  await new Promise(setImmediate);
};

// Read via the central directory and independently check the local header,
// offsets, byte count and checksum against Node zlib instead of our ZIP writer.
async function unzip(blob) {
  assert.equal(blob.type, "application/zip");
  const bytes = Buffer.from(await blob.arrayBuffer());
  const end = bytes.length - 22;
  assert.equal(bytes.readUInt32LE(end), 0x06054b50);
  let pos = bytes.readUInt32LE(end + 16);
  assert.equal(bytes.readUInt32LE(end + 12) + pos, end);
  const result = new Map();
  for (let i = 0; i < bytes.readUInt16LE(end + 10); i++) {
    assert.equal(bytes.readUInt32LE(pos), 0x02014b50);
    const local = bytes.readUInt32LE(pos + 42);
    assert.equal(bytes.readUInt32LE(local), 0x04034b50);
    assert.deepEqual(
      bytes.subarray(local + 4, local + 30),
      bytes.subarray(pos + 6, pos + 32),
    );
    const length = bytes.readUInt16LE(pos + 28),
      name = bytes.toString("utf8", pos + 46, pos + 46 + length);
    assert.equal(bytes.toString("utf8", local + 30, local + 30 + length), name);
    assert.doesNotMatch(name, /[\\/]/);
    const start = local + 30 + length,
      data = bytes.subarray(start, start + bytes.readUInt32LE(pos + 24));
    assert.equal(data.length, bytes.readUInt32LE(pos + 20));
    assert.equal(crc32(data), bytes.readUInt32LE(pos + 16));
    assert.ok(!result.has(name));
    result.set(name, data);
    pos += 46 + length;
  }
  assert.equal(pos, end);
  return result;
}

test("one ZIP preserves original mixed media and Unicode text, retries only incomplete tasks", async () => {
  const video = Buffer.alloc(540000, 0xa4);
  const responses = [
    media("jpeg", "image/jpeg"),
    media(video, "video/mp4"),
    media("discard-with-failed-task"),
    new Response(null, { status: 403 }),
    media("audio", "audio/wav"),
  ];
  const { downloads, saved } = fixture(async (url, options) => {
    assert.ok(url.startsWith("/private/"));
    assert.equal(options.mode, "same-origin");
    assert.equal(options.redirect, "error");
    return responses.shift();
  });
  const progress = [];
  const result = await downloads.downloadResults(
    [
      task("GT1", "image", "video"),
      task("GT2", "image", "image"),
      task("GT3", "audio"),
      {
        ...task("GT4"),
        text_outputs: [{ content: "你好" }, { content: '{"ok":1}' }],
      },
    ],
    signal(),
    (message) => progress.push(message),
  );
  assert.equal(saved.length, 1);
  assert.deepEqual(result.failed, ["GT2"]);
  assert.ok(progress.at(-1).includes("打包"));
  const files = await unzip(saved[0].blob);
  assert.deepEqual(
    [...files.keys()],
    ["1-GT1-1.jpg", "2-GT1-2.mp4", "3-GT3-1.wav", "4-GT4.txt", "5-GT4-1.json"],
  );
  assert.deepEqual(files.get("2-GT1-2.mp4"), video);
  assert.equal(files.get("4-GT4.txt").toString(), "你好");
  assert.equal(files.get("5-GT4-1.json").toString(), '{"ok":1}');
});

test("reject private errors, empty bodies, proxy HTML and partial responses without writing files", async () => {
  const responses = [
    new Response(null, { status: 403 }),
    new Response("login", { headers: { "Content-Type": "text/html" } }),
    media(""),
    new Response("partial", { status: 206 }),
  ];
  const { downloads, saved } = fixture(async () => responses.shift());
  const result = await downloads.downloadResults(
    ["A", "B", "C", "D"].map((id) => task(id, "image")),
    signal(),
    () => {},
  );
  assert.deepEqual(result.failed, ["A", "B", "C", "D"]);
  assert.equal(result.notice, "");
  assert.equal(saved.length, 0);
});
test("both declared and streamed sizes respect the batch budget, including unknown lengths", async () => {
  const { downloads } = fixture(async () => media("abc"));
  await assert.rejects(
    downloads.outputFile("A", task("A", "image").outputs[0], signal(), 2),
    /256 MiB/,
  );
  const large = fixture(
    async () =>
      new Response("abc", {
        headers: {
          "Content-Length": String(zip.maxArchiveBytes + 1),
          "Content-Type": "image/png",
        },
      }),
  );
  const result = await large.downloads.downloadResults(
    [task("A", "image", "image")],
    signal(),
    () => {},
  );
  assert.match(result.error, /256 MiB/);
  assert.equal(large.saved.length, 0);
});
test("cancelling during ZIP preparation never saves stale files", async () => {
  const { downloads, saved } = fixture(async () => media("abc"));
  const controller = new AbortController();
  await assert.rejects(
    downloads.downloadResults(
      [task("A", "image", "image")],
      controller.signal,
      (message) => {
        if (message.includes("打包")) controller.abort();
      },
    ),
    { name: "AbortError" },
  );
  assert.equal(saved.length, 0);
});

test("sharing requires a second action and passes only file bytes, not private URLs or task IDs", async (t) => {
  let calls = 0;
  const shares = [],
    copies = [];
  const { downloads } = fixture(async () => {
    calls++;
    return media("private");
  });
  const props = vue.reactive({
    taskId: "GT1",
    output: task("GT1", "image").outputs[0],
  });
  const state = mount(
    t,
    "OutputTransfer.vue",
    props,
    { "./downloads": downloads },
    {
      navigator: {
        canShare: () => true,
        share: (payload) => shares.push(payload),
        clipboard: { write: (items) => copies.push(...items) },
      },
      ClipboardItem: class {
        constructor(data) {
          this.data = data;
        }
      },
    },
  );
  assert.equal(calls, 0);
  await state.prepare();
  assert.equal(calls, 1);
  assert.equal(shares.length, 0);
  await state.send();
  assert.deepEqual(Object.keys(shares[0]), ["files"]);
  const shared = shares[0].files[0];
  assert.equal(shared.name, "HiSpeed.png");
  assert.equal(await shared.text(), "private");
  await state.copy();
  assert.equal(await (await copies[0].data["image/png"]).text(), "private");
  assert.equal(calls, 1);
  props.taskId = "GT2";
  await tick();
  assert.equal(state.payload.value, undefined);
});
test("unsupported native share still downloads, text copy handles permission denial", async (t) => {
  const { downloads, saved } = fixture(async () =>
    media("original", "video/mp4"),
  );
  const state = mount(
    t,
    "OutputTransfer.vue",
    { taskId: "A", output: task("A", "video").outputs[0] },
    { "./downloads": downloads },
    { navigator: {} },
  );
  await state.prepare();
  assert.equal(state.canShare.value, false);
  assert.equal(state.canCopy.value, false);
  state.save();
  assert.equal(saved[0].name, "A-1.mp4");
  assert.equal(await saved[0].blob.text(), "original");
  const shares = [];
  const text = mount(
    t,
    "OutputTransfer.vue",
    { taskId: "B", text: "中文" },
    { "./downloads": downloads },
    {
      navigator: {
        share: (payload) => shares.push(payload),
        clipboard: {
          async writeText() {
            throw new DOMException("denied", "NotAllowedError");
          },
        },
      },
    },
  );
  await text.prepare();
  await text.copy();
  assert.match(text.error.value, /剪贴板权限/);
  await text.send();
  assert.deepEqual(shares, [{ text: "中文" }]);
});
test("closing transfer discards an outstanding media read even if the response arrives later", async (t) => {
  const wait = Promise.withResolvers();
  let request;
  const { downloads } = fixture((_, options) => {
    request = options.signal;
    return wait.promise;
  });
  const state = mount(
    t,
    "OutputTransfer.vue",
    { taskId: "A", output: task("A", "image").outputs[0] },
    { "./downloads": downloads },
    { navigator: {} },
  );
  const reading = state.prepare();
  state.reset();
  assert.equal(request.aborted, true);
  wait.resolve(media("old"));
  await reading;
  assert.equal(state.payload.value, undefined);
  assert.equal(state.error.value, "");
});

test("expired sessions abort the whole batch instead of saving earlier files or retrying each item", async () => {
  let requests = 0;
  const { downloads, saved } = fixture(async () =>
    ++requests === 1 ? media("private") : new Response(null, { status: 401 }),
  );
  const result = await downloads.downloadResults(
    ["A", "B", "C"].map((id) => task(id, "image")),
    signal(),
    () => {},
  );
  assert.equal(requests, 2);
  assert.equal(saved.length, 0);
  assert.match(result.error, /登录/);
  assert.deepEqual(result.failed, ["A", "B", "C"]);
});

test("raw PCM output keeps its file extension and truncated downloads are refused", async () => {
  const responses = [
    media("pcm", "application/octet-stream"),
    new Response("abc", {
      headers: { "Content-Type": "audio/mpeg", "Content-Length": "4" },
    }),
  ];
  const { downloads, saved } = fixture(async () => responses.shift());
  const out = task("GT", "audio").outputs[0];
  await downloads.downloadOutput("GT", out, signal());
  assert.equal(saved[0].name, "GT-1.pcm");
  await assert.rejects(downloads.downloadOutput("GT", out, signal()), /不完整/);
  assert.equal(saved.length, 1);
});

test("history recovers from 504, respects retry deadlines across visibility changes and stops on 403", async (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 100000 });
  const document = Object.assign(new EventTarget(), { visibilityState: "visible" });
  const visibility = (value) => {
    document.visibilityState = value;
    document.dispatchEvent(new Event("visibilitychange"));
  };
  class ApiError extends Error {}
  const secondRead = Promise.withResolvers();
  let count = 0;
  const api = {
    ApiError,
    humanError: (cause) => cause.message,
    isTerminal: (status) => status === "succeeded",
    api: {
      async history() {
        count++;
        if (count === 2) return secondRead.promise;
        if (count === 4) throw Object.assign(new ApiError("denied"), { status: 403 });
        return { items: [{ ...task("A"), status: "running" }], total: 1 };
      },
    },
  };
  const workspace = load("workspace.ts", {
    "vue-router": {}, "./api": api, "@/shared/api/auth": {}, "../../services/auth": {},
    "./model-access": {}, "./shared-wallet": {},
  });
  const state = mount(t, "RequestActivity.vue", {}, {
    "./polling": load("polling.ts"),
    "./workspace": { ...workspace, useWorkspace: () => ({ active: vue.ref({ id: "app" }) }) },
    "vue-router": { useRoute: () => ({ query: {} }), useRouter: () => ({}) },
    "./model-access": {},
    "@element-plus/icons-vue": {}, "./TaskOutput.vue": {}, "./downloads": {}, "./api": api,
  }, { document });
  await tick();
  t.mock.timers.tick(5000);
  await tick();
  state.refresh();
  secondRead.reject(Object.assign(new ApiError("timeout"), { status: 504, retryAfterMs: 12000 }));
  await tick();
  assert.equal(state.error.value, "timeout");
  state.refresh();
  await tick();
  assert.equal(count, 2);
  visibility("hidden");
  t.mock.timers.tick(3000);
  visibility("visible");
  t.mock.timers.tick(8999);
  await tick();
  assert.equal(count, 2);
  t.mock.timers.tick(1);
  await tick();
  assert.equal(count, 3);
  assert.equal(state.error.value, "");
  t.mock.timers.tick(5000);
  await tick();
  assert.equal(state.error.value, "denied");
  t.mock.timers.tick(60000);
  await tick();
  assert.equal(count, 4);
});

test("a running filter recovers from HTTP 408 and malformed JSON, then refreshes the wallet as jobs leave", async (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 100000 });
  const document = Object.assign(new EventTarget(), { visibilityState: "visible" });
  class ApiError extends Error {}
  const events = [];
  let reads = 0;
  const api = {
    ApiError,
    humanError: (cause) => cause.message,
    isTerminal: (status) => status === "succeeded",
    api: {
      async history() {
        reads++;
        if (reads === 2) throw Object.assign(new ApiError("timeout"), { status: 408, retryAfterMs: 8000 });
        if (reads === 3) throw Object.assign(new ApiError("malformed"), { status: 200 });
        const ids = reads === 1 ? ["a", "b", "c"] : reads === 4 ? ["c"] : [];
        return { items: ids.map((id) => ({ ...task(id), status: "running" })), total: ids.length };
      },
    },
  };
  const workspace = load("workspace.ts", {
    "vue-router": {}, "./api": api, "@/shared/api/auth": {}, "../../services/auth": {},
    "./model-access": {}, "./shared-wallet": {},
  });
  mount(t, "RequestActivity.vue", {}, {
    "./polling": load("polling.ts"),
    "./workspace": { ...workspace, useWorkspace: () => ({ active: vue.ref({ id: "app" }) }) },
    "vue-router": { useRoute: () => ({ query: { status: "running" } }), useRouter: () => ({}) },
    "./model-access": {},
    "@element-plus/icons-vue": {}, "./TaskOutput.vue": {}, "./downloads": {}, "./api": api,
  }, { document }, (event) => events.push(event));
  const advance = async (ms) => { t.mock.timers.tick(ms); await tick(); };
  await tick();
  await advance(5000);
  await advance(7999);
  assert.equal(reads, 2);
  assert.deepEqual(events, []);
  await advance(1);
  assert.equal(reads, 3);
  await advance(10000);
  assert.equal(reads, 4);
  assert.deepEqual(events, ["settled"]);
  await advance(5000);
  assert.deepEqual(events, ["settled", "settled"]);
  await advance(60000);
  assert.equal(reads, 5);
});

test("gallery tracks model and page, skips redundant refreshes and aborts on application switch", async (t) => {
  const active = vue.ref({ id: "demo" });
  const filters = [];
  const workspace = load("workspace.ts", {
    "vue-router": {},
    "./api": {},
    "@/shared/api/auth": {},
    "../../services/auth": {},
    "./model-access": {},
    "./shared-wallet": {},
  });
  let request;
  const wait = Promise.withResolvers();
  const { downloads, saved } = fixture((_, options) => {
    request = options.signal;
    return wait.promise;
  });
  const props = vue.reactive({ model: "image", refreshKey: "" });
  const state = mount(t, "RecentOutputs.vue", props, {
    "./workspace": { ...workspace, useWorkspace: () => ({ active }) },
    "./api": {
      api: {
        history: async (app, filter) => {
          filters.push([app, filter]);
          return {
            items: [
              task("A", "image"),
              task("B"),
              { ...task("C"), text_outputs: [{ content: "中文" }] },
            ],
            total: 15,
          };
        },
      },
    },
    "./TaskOutput.vue": {},
    "./downloads": downloads,
  });
  await tick();
  assert.deepEqual(filters, [
    [
      "demo",
      {
        model: "image",
        offset: 0,
        limit: 8,
        status: "succeeded",
        archived: false,
      },
    ],
  ]);
  props.refreshKey = "A";
  await tick();
  assert.equal(filters.length, 1);
  state.toggleMulti();
  state.selectPage();
  assert.deepEqual([...state.selected.value], ["A", "C"]);
  state.page.value = 2;
  await tick();
  assert.equal(filters.at(-1)[1].offset, 8);
  assert.equal(state.selected.value.length, 0);
  props.model = "video";
  await tick();
  assert.equal(filters.length, 3);
  assert.equal(filters.at(-1)[1].model, "video");
  assert.equal(filters.at(-1)[1].offset, 0);
  state.toggleMulti();
  state.selectPage();
  const saving = state.save();
  active.value = { id: "other" };
  await tick();
  assert.equal(request.aborted, true);
  wait.resolve(media("stale"));
  await saving;
  assert.equal(state.selected.value.length, 0);
  assert.equal(state.multi.value, false);
  assert.equal(state.notice.value, "");
  assert.equal(saved.length, 0);
});

test("individual files are independent of the browser ZIP budget", async () => {
  const api = fixture(async () => media("beyond budget"), {
    ...zip,
    maxArchiveBytes: 2,
  });
  await api.downloads.downloadOutput(
    "A",
    task("A", "image").outputs[0],
    signal(),
  );
  await api.downloads.downloadResults([task("A", "image")], signal(), () => {});
  assert.equal(api.saved.length, 2);
  assert.equal(await api.saved[1].blob.text(), "beyond budget");
  const batch = await api.downloads.downloadResults(
    [task("A", "image"), task("B", "image")],
    signal(),
    () => {},
  );
  assert.deepEqual(batch.failed, ["A", "B"]);
  assert.equal(api.saved.length, 2);
});
