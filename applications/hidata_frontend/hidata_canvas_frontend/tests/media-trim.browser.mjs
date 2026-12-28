// Run with Vite --mode integration on TRIM_TEST_BASE_URL (default :5174), ffmpeg/ffprobe on PATH,
// and PLAYWRIGHT_MODULE pointing to an installed Playwright package entry.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.TRIM_TEST_BASE_URL || "http://127.0.0.1:5174";
const production = process.env.TRIM_TEST_PRODUCTION === "1";
const dir = mkdtempSync(join(tmpdir(), "canvas-trim-"));
const ffmpeg = (args) =>
  execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", ...args]);
const browser = await chromium.launch({
  channel: process.env.TRIM_TEST_BROWSER || "chrome",
  headless: true,
});
try {
  ffmpeg([
    "-f",
    "lavfi",
    "-i",
    "testsrc2=size=320x180:rate=30:duration=16",
    "-f",
    "lavfi",
    "-i",
    "sine=frequency=440:sample_rate=48000:duration=16",
    "-c:v",
    "libx264",
    "-g",
    "120",
    "-pix_fmt",
    "yuv420p",
    "-c:a",
    "aac",
    "-shortest",
    join(dir, "source.mp4"),
  ]);
  ffmpeg([
    "-i",
    join(dir, "source.mp4"),
    "-vn",
    "-c:a",
    "libmp3lame",
    join(dir, "source.mp3"),
  ]);
  ffmpeg([
    "-i",
    join(dir, "source.mp4"),
    "-an",
    "-c:v",
    "copy",
    join(dir, "silent.mp4"),
  ]);
  const page = await browser.newPage({
    viewport: { width: 1050, height: 900 },
  });
  const browserErrors = [];
  page.on("pageerror", (error) => browserErrors.push(error.message));
  await page.route(`${base}/trim-test`, (route) =>
    route.fulfill({ contentType: "text/html", body: '<div id="app"></div>' }),
  );
  await page.route(`${base}/trim-fixture/*`, (route) => {
    const name = new URL(route.request().url()).pathname.split("/").pop();
    return route.fulfill({
      contentType: name.endsWith(".mp3") ? "audio/mpeg" : "video/mp4",
      body: readFileSync(join(dir, name)),
    });
  });
  await page.goto(`${base}/trim-test`);
  for (const [source, kind, start, end] of [
    ["source.mp4", "video", 0, 14.5],
    ["source.mp4", "video", 0.37, 14.87],
    ["source.mp3", "audio", 0.125, 14.625],
    ["silent.mp4", "video", 0.37, 3.87],
  ]) {
    const result = await page.evaluate(
      async ({ source, kind, start, end }) => {
        const { trimMedia } =
          await import("/src/features/canvas/model/media-trim.ts");
        const blob = await (await fetch(`/trim-fixture/${source}`)).blob();
        const progress = [];
        const result = await trimMedia(blob, {
          kind,
          start,
          end,
          name: source,
          signal: new AbortController().signal,
          progress: (p) => progress.push(p),
        });
        return {
          bytes: [...new Uint8Array(await result.file.arrayBuffer())],
          name: result.file.name,
          duration: result.duration,
          progress,
        };
      },
      { source, kind, start, end },
    );
    const path = join(dir, result.name);
    writeFileSync(path, Buffer.from(result.bytes));
    const probe = JSON.parse(
      execFileSync(
        "ffprobe",
        ["-v", "error", "-show_streams", "-show_format", "-of", "json", path],
        { encoding: "utf8" },
      ),
    );
    assert.ok(
      Math.abs(Number(probe.format.duration) - (end - start)) < 0.05,
      JSON.stringify(probe.format),
    );
    assert.equal(
      probe.streams.some((stream) => stream.codec_type === "audio"),
      source !== "silent.mp4",
    );
    assert.equal(
      probe.streams.some((stream) => stream.codec_type === "video"),
      kind === "video",
    );
    assert.ok(result.progress.length > 0);
    assert.equal(result.duration, end - start);
    // Decode both streams: metadata alone cannot establish that a cut is playable.
    ffmpeg(["-i", path, "-f", "null", "-"]);
    console.log(
      `PASS ${source} [${start}, ${end}] -> ${probe.format.duration}s; streams preserved and decodable`,
    );
  }
  assert.equal(
    await page.evaluate(async () => {
      const { trimMedia } =
        await import("/src/features/canvas/model/media-trim.ts");
      const blob = await (await fetch("/trim-fixture/source.mp4")).blob();
      const controller = new AbortController();
      try {
        await trimMedia(blob, {
          kind: "video",
          start: 0,
          end: 14.5,
          name: "cancel",
          signal: controller.signal,
          progress: () => controller.abort(),
        });
        return false;
      } catch {
        return controller.signal.aborted;
      }
    }),
    true,
  );
  console.log("PASS cancel during conversion");
  const failures = await page.evaluate(async () => {
    const { trimMedia, validateTrimRange } =
      await import("/src/features/canvas/model/media-trim.ts");
    let rejected = 0;
    for (const range of [
      [-1, 2, 16],
      [2, 2, 16],
      [3, 2, 16],
      [0, 17, 16],
      [NaN, 2, 16],
    ]) {
      try {
        validateTrimRange(...range);
      } catch {
        rejected++;
      }
    }
    const blob = await (await fetch("/trim-fixture/source.mp3")).blob();
    try {
      await trimMedia(blob, {
        kind: "video",
        start: 0,
        end: 2,
        name: "bad",
        signal: new AbortController().signal,
        progress() {},
      });
    } catch {
      rejected++;
    }
    return rejected;
  });
  assert.equal(failures, 6);
  console.log("PASS invalid ranges and missing track rejection");
  await page.evaluate(async () => {
    const { createApp, h } = await import("/node_modules/.vite/deps/vue.js");
    const { default: Dialog } =
      await import("/src/pages/canvas/ui/MediaTrimDialog.vue");
    const blob = await (await fetch("/trim-fixture/source.mp4")).blob();
    window.trimPreviewUrl = URL.createObjectURL(blob);
    window.trimApp = createApp({
      render: () =>
        h(Dialog, {
          url: window.trimPreviewUrl,
          kind: "video",
          title: "16秒测试视频",
          onComplete: (value) => {
            window.trimResult = {
              size: value.file.size,
              duration: value.duration,
            };
            window.trimApp.unmount();
          },
          onClose: () => window.trimApp.unmount(),
        }),
    });
    window.trimApp.mount("#app");
  });
  await page.getByRole("button", { name: "裁切并返回画布" }).waitFor();
  await page.waitForFunction(
    () => !document.querySelector("fieldset")?.disabled,
  );
  await page.getByLabel("结束时间（秒）").fill("14.5");
  await page.getByRole("button", { name: "预览选段" }).click();
  await page.waitForFunction(() => !document.querySelector("video").paused);
  await page.screenshot({
    path: process.env.TRIM_TEST_SCREENSHOT || join(dir, "dialog.png"),
  });
  await page.getByRole("button", { name: "裁切并返回画布" }).click();
  await page.waitForFunction(() => window.trimResult?.size > 0);
  assert.equal(await page.evaluate(() => window.trimResult.duration), 14.5);
  assert.equal(await page.getByRole("dialog").count(), 0);
  assert.deepEqual(browserErrors, []);
  console.log("PASS dialog selection, preview, real encode and result handoff");
  const context = await browser.newContext({
    viewport: { width: 1440, height: 950 },
  });
  await context.addInitScript(() =>
    localStorage.setItem(
      "user",
      JSON.stringify({ id: 1, username: "Trim QA", point: 1000 }),
    ),
  );
  const makeNode = (id, type, fileId, x) => ({
    id,
    type,
    name: type === "video" ? "原视频" : "原音频",
    x,
    y: 100,
    status: "succeeded",
    inputs: {},
    outputs: {
      [type === "video" ? "video_url" : "audio_url"]:
        `/api/upload/content/${fileId}`,
      file_id: fileId,
    },
    outputUrl: `/api/upload/content/${fileId}`,
    config: { model: "", ratio: "16:9" },
    data: {
      src: `/api/upload/content/${fileId}`,
      fileName: type === "video" ? "source.mp4" : "source.mp3",
      fileId,
      mediaDuration: 16,
      assetSource: "upload",
    },
    inputPorts: [],
    outputPorts: [],
  });
  let doc = {
    id: "21",
    revision: 1,
    title: "裁切验收",
    nodes: [
      makeNode("video-source", "video", 1, 100),
      makeNode("audio-source", "music", 2, 550),
    ],
    edges: [],
    viewport: { x: 0, y: 0, zoom: 1 },
  };
  const uploaded = [],
    requests = [];
  await context.route("**/api/**", async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname;
    if (!path.startsWith("/api/")) return route.continue();
    requests.push(path);
    const ok = (data) =>
      route.fulfill({ json: { code: 200, success: true, data } });
    if (path === "/api/auth/me")
      return ok(production ? { id: 1, username: "Trim QA", point: 1000 } : {
        user: { id: 1, username: "Trim QA", point: 1000 },
        profile: {},
      });
    if (path === "/api/billing/points/overview")
      return route.fulfill({ json: { balance: 1000, frozen_balance: 0 } });
    if (path === (production ? "/api/canvas/workflows/21" : "/api/canvas/21")) return ok(doc);
    if (path === (production ? "/api/canvas/workflows" : "/api/canvas") && request.method() === "POST") {
      const body = request.postDataJSON();
      doc = { ...doc, ...body, revision: doc.revision + 1 };
      return ok(doc);
    }
    if (path === "/api/upload/reference") {
      const body = request.postDataBuffer();
      assert.ok(body.includes(Buffer.from('name="file"')));
      assert.ok(body.includes(Buffer.from(production ? 'name="workflow_id"' : 'name="canvas_id"')));
      const type = body.includes(Buffer.from("audio/wav"))
        ? "audio/wav"
        : "video/mp4";
      uploaded.push(type);
      const id = 100 + uploaded.length;
      return ok({
        file_id: id,
        url: `/api/upload/content/${id}`,
        filename: type === "audio/wav" ? "cut.wav" : "cut.mp4",
        content_type: type,
        size: body.length,
        duration: 14.5,
      });
    }
    if (
      path === "/api/upload/media-content" ||
      path.startsWith("/api/upload/content/")
    ) {
      const source =
        path === "/api/upload/media-content"
          ? url.searchParams.get("url")
          : path;
      const audio = source.endsWith("/2") || source.endsWith("/102");
      return route.fulfill({
        contentType: audio ? "audio/mpeg" : "video/mp4",
        body: readFileSync(join(dir, audio ? "source.mp3" : "source.mp4")),
      });
    }
    if (path === "/api/ai/models")
      return route.fulfill({ json: { items: [] } });
    if (path === "/api/assets/library") return ok({ records: [], total: 0 });
    if (path === "/api/assets/folders") return ok({ folders: [] });
    if (path.startsWith("/api/ark-portrait-assets"))
      return route.fulfill({ json: { items: [], total: 0 } });
    return ok({});
  });
  const canvas = await context.newPage();
  canvas.on("pageerror", (error) => browserErrors.push(error.message));
  await canvas.goto(base + (production ? "/canvas?workflow=21" : "/canvas/21"));
  for (const [nodeId, label] of [
    ["video-source", "裁切视频"],
    ["audio-source", "裁切音频"],
  ]) {
    const node = canvas.locator(`[data-node-id="${nodeId}"]`);
    await node.waitFor({ timeout: 20_000 }).catch(async (error) => {
      console.error(
        "Canvas state",
        await canvas.locator("body").innerText(),
        browserErrors,
        requests,
      );
      throw error;
    });
    await node.click();
    await node.hover();
    await node
      .getByRole("button", { name: label, exact: true })
      .click({ force: true });
    await canvas
      .getByRole("dialog", { name: label })
      .waitFor({ timeout: 10_000 })
      .catch(async (error) => {
        console.error(
          "After trim click",
          await canvas.locator("body").innerText(),
          browserErrors,
          requests,
        );
        throw error;
      });
    await canvas.waitForFunction(
      () =>
        document.querySelector(".media-trim-dialog fieldset") &&
        !document.querySelector(".media-trim-dialog fieldset").disabled,
    );
    await canvas.getByLabel("结束时间（秒）").fill("14.5");
    await canvas.getByRole("button", { name: "裁切并返回画布" }).click();
    await canvas
      .getByRole("dialog", { name: label })
      .waitFor({ state: "detached", timeout: 30_000 });
    await canvas.waitForFunction(
      () =>
        !document
          .querySelector(".canvas-stage")
          ?.textContent.includes("正在上传"),
    );
  }
  for (
    let i = 0;
    i < 100 && !doc.nodes.some((node) => node.outputs?.file_id === 102);
    i++
  )
    await new Promise((resolve) => setTimeout(resolve, 100));
  assert.deepEqual(uploaded, ["video/mp4", "audio/wav"]);
  assert.equal(doc.nodes.length, 4);
  assert.equal(
    doc.nodes.find((node) => node.id === "video-source").outputs.file_id,
    1,
  );
  assert.equal(
    doc.nodes.find((node) => node.id === "audio-source").outputs.file_id,
    2,
  );
  assert.ok(doc.nodes.some((node) => node.outputs.file_id === 101));
  assert.ok(doc.nodes.some((node) => node.outputs.file_id === 102));
  assert.ok(
    !requests.some((path) => path.includes("run-node")),
    "local trim must not start paid generation",
  );
  await canvas.reload();
  await canvas.locator('[data-node-id="video-source"]').waitFor();
  assert.equal(await canvas.locator("[data-node-id]").count(), 4);
  assert.deepEqual(browserErrors, []);
  console.log(
    "PASS Canvas video/audio buttons -> real trim -> existing upload API -> durable save -> reload; originals retained, no paid generation",
  );
  await context.close();
} finally {
  await browser.close();
  rmSync(dir, { recursive: true, force: true });
}
