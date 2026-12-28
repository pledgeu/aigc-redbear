// Real rendered controls and captured API requests. All accounts, quotes and tasks are local fixtures.
const assert = require("node:assert/strict");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.CANVAS_TEST_URL || "http://127.0.0.1:5397";
const legacy = process.env.CANVAS_TEST_LEGACY === "1";
const api = legacy ? "/api/canvas/workflows" : "/api/canvas";
const model = (code, type, capabilities = {}) => ({
  id: 1,
  code,
  name: code,
  model_type: type,
  input_types: ["text"],
  output_types: [type],
  default_params: {},
  capabilities,
});
const image = model("gpt-image-2-5-text-to-image", "image", {
  modes: ["text_to_image"],
  resolutions: ["1k", "2k"],
  ratios: ["1:1", "16:9"],
  qualities: ["low", "medium", "high"],
  parameters: ["size", "ratio", "quality"],
});
const text = model("kimi-k3", "text");
function graph(count = 1, connected = false, type = "image") {
  const nodes = Array.from({ length: count }, (_, i) => ({
    id: "n" + i,
    type,
    name: "Audit " + i,
    x: i ? 10000 + i * 400 : 80,
    y: 100,
    status: "idle",
    inputs: { prompt: "audit" },
    outputs: {},
    config: {
      model: type === "text" ? "Kimi K3" : "Image2.5",
      resolution: "2k",
      ratio: "1:1",
      imageEditMode: "generate",
    },
    data: { promptDraft: "audit", skillModelManual: true },
    inputPorts: [],
    outputPorts: [],
  }));
  return {
    id: "21",
    revision: 1,
    save_epoch: "0",
    save_tokens: {},
    title: "Audit",
    nodes,
    edges: connected
      ? nodes
          .slice(1)
          .map((n, i) => ({
            id: "e" + i,
            source: nodes[i].id,
            target: n.id,
            sourceOutput: "image_url",
            targetInput: "reference_images",
          }))
      : [],
    viewport: { x: 100, y: 100, zoom: 0.7 },
  };
}
async function fixture(browser, doc, models = [image], options = {}) {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 950 },
    locale: "zh-CN",
  });
  const user = { id: 21, username: "audit", point: options.balance ?? 100000 };
  await context.addInitScript(
    (user) => localStorage.setItem("user", JSON.stringify(user)),
    user,
  );
  const calls = [],
    runs = [],
    errors = [];
  await context.route("**/*", async (route) => {
    const req = route.request(),
      url = new URL(req.url()),
      p = url.pathname;
    if (url.origin !== base) return route.abort();
    if (!p.startsWith("/api/")) {
      const dist = process.env.CANVAS_TEST_DIST;
      if (!dist) return route.continue();
      const path = require("node:path");
      const file = path.resolve(dist, req.isNavigationRequest() ? "index.html" : "." + p);
      if (!file.startsWith(path.resolve(dist) + path.sep)) return route.abort();
      return route.fulfill({ path: file });
    }
    calls.push(p + url.search);
    const ok = (data) =>
      route.fulfill({ json: { code: 200, success: true, data } });
    if (p === "/api/upload/content/12") return route.fulfill({
      contentType: "image/svg+xml",
      body: '<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512"><rect width="512" height="512" fill="#64afbe"/></svg>',
    });
    if (p === "/api/auth/me") {
      if (options.authDelay)
        await new Promise((r) => setTimeout(r, options.authDelay));
      return ok(legacy ? user : { user, profile: {} });
    }
    if (p === "/api/ai/models") {
      const offset = Number(url.searchParams.get("offset") || 0);
      return route.fulfill({
        json: {
          items: models.slice(offset, offset + 100),
          total: models.length,
          offset,
          limit: 100,
        },
      });
    }
    if (p === "/api/generation/pricing-policy") return options.policy ? ok({}) : route.abort("failed");
    if (p === "/api/billing/points/overview")
      return route.fulfill({ json: { balance: user.point } });
    if (p.includes("portrait-assets")) return ok({ items: [], total: 0 });
    if (p === api + "/21") return ok(doc);
    if (p === api && req.method() === "POST") {
      doc = { ...doc, ...req.postDataJSON(), revision: doc.revision + 1 };
      return ok(doc);
    }
    if (p === api + "/quote-node") {
      const payload = req.postDataJSON(),
        node = payload.nodes.find((n) => n.id === payload.node_id);
      const point =
        node.inputs.model === "magi-2"
          ? 123
          : (node.inputs.size || node.inputs.resolution) === "1k"
            ? 34
            : 56;
      return ok({
        quoted_point: point,
        expires_at: new Date(Date.now() + 60_000).toISOString(),
      });
    }
    if (p === api + "/run-node") {
      const body = req.postDataJSON();
      runs.push(body);
      return ok({
        canvas_id: "21",
        workflow_id: "21",
        task_id: "audit-job",
        status: "running",
        revision: ++doc.revision,
      });
    }
    if (p.includes("/tasks/") || p.includes("run-node-tasks"))
      return ok({ task_id: "audit-job", status: "running" });
    if (p.includes("/submissions/"))
      return route.fulfill({ status: 404, json: { detail: "missing" } });
    if (p === "/api/canvas/prompt/check") return ok({ allowed: true });
    return ok({});
  });
  const page = await context.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  await page.addInitScript(() =>
    new MutationObserver((_, o) => {
      if (document.querySelector('[data-node-id="n0"]')) {
        window.firstNodeAt = performance.now();
        o.disconnect();
      }
    }).observe(document, { subtree: true, childList: true }),
  );
  await page.goto(base + (legacy ? "/canvas?workflow=21" : "/canvas/21"));
  await page.locator('[data-node-id="n0"]').waitFor();
  return { context, page, calls, runs, errors };
}
async function cases(browser) {
  const results = [];
  const run = async (name, doc, models, options, check) => {
    const f = await fixture(browser, doc, models, options);
    try {
      await f.page.locator('[data-node-id="n0"]').click();
      await check(f);
      assert.deepEqual(f.errors, []);
      results.push(name);
    } finally {
      await f.context.close();
    }
  };
  const video = model("vidu-q3-pro-t2v", "video", {
    modes: ["text_to_video"],
    resolutions: ["540p", "720p", "1080p"],
    durations: [5],
    ratios: ["16:9"],
    parameters: ["resolution", "ratio", "duration"],
  });
  let doc = graph(1, false, "video");
  Object.assign(doc.nodes[0].config, {
    model: video.code,
    resolution: "720p",
    duration: 5,
    generation_mode: "text_to_video",
  });
  await run("540p submission", doc, [video], {}, async ({ page, runs }) => {
    await page.getByRole("button", { name: "参数设置" }).click();
    const row = page
      .locator(".canvas-video-setting-row")
      .filter({ hasText: "画质" });
    await row.getByRole("button", { name: "540P" }).click();
    assert.equal(await row.locator(".is-active").innerText(), "540P");
    await page.getByRole("button", { name: "关闭视频参数" }).click();
    await page.getByRole("button", { name: "开始生成", exact: true }).click();
    await page.waitForFunction(() =>
      document
        .querySelector('[data-node-id="n0"]')
        ?.classList.contains("is-running"),
    );
    await page.waitForTimeout(400);
    assert.equal(runs.length, 1);
    assert.equal(
      runs[0].nodes.find((n) => n.id === runs[0].node_id).inputs.resolution,
      "540p",
    );
    assert.equal(runs[0].expected_quote, 56);
  });
  doc = graph();
  doc.nodes[0].status = "succeeded";
  doc.nodes[0].data.actualCreditCost = 56;
  await run(
    "rerun uses new quote",
    doc,
    [image],
    { balance: 45 },
    async ({ page, runs }) => {
      await page.getByRole("button", { name: "参数设置" }).click();
      await page
        .getByRole("button", { name: "清晰度 1K", exact: true })
        .click();
      await page.getByRole("button", { name: "参数设置" }).click();
      await page.waitForFunction(() =>
        document
          .querySelector('[aria-label="预计积分"]')
          ?.textContent.includes("34"),
      );
      await page.getByRole("button", { name: "开始生成", exact: true }).click();
      await page.waitForTimeout(600);
      assert.equal(runs.length, 1);
      assert.equal(runs[0].expected_quote, 34);
    },
  );
  doc = graph();
  doc.nodes[0].config.model = "Image2.6";
  await run(
    "unavailable model preserved",
    doc,
    [image],
    {},
    async ({ page, runs }) => {
      assert.match(
        await page.locator(".canvas-prompt-model >button").innerText(),
        /Image2.6/,
      );
      assert.equal(
        await page
          .getByRole("button", { name: "开始生成", exact: true })
          .isDisabled(),
        true,
      );
      assert.equal(runs.length, 0);
    },
  );
  const dynamic = model("qa-new-text", "text");
  await run(
    "paged dynamic text selection and search",
    graph(1, false, "text"),
    [
      text,
      ...Array.from({ length: 99 }, (_, i) => model("audio-" + i, "audio")),
      dynamic,
    ],
    {},
    async ({ page, calls }) => {
      await page.locator(".canvas-prompt-model >button").click();
      await page
        .getByRole("searchbox", { name: "搜索模型" })
        .fill("qa-new-text");
      await page
        .locator(".creator-home__modelMenu")
        .getByRole("button", { name: /qa-new-text/ })
        .click();
      assert.match(
        await page.locator(".canvas-prompt-model >button").innerText(),
        /qa-new-text/,
      );
      assert.ok(calls.includes("/api/ai/models?offset=100&limit=100"));
    },
  );
  const magi = model("magi-2", "video", {
    modes: ["text_to_video"],
    resolutions: ["720p"],
    durations: [5],
    ratios: ["16:9"],
  });
  doc = graph(1, false, "video");
  Object.assign(doc.nodes[0].config, {
    model: "magi-2",
    resolution: "720p",
    duration: 5,
  });
  await run(
    "dynamic quote amount visible before submission",
    doc,
    [magi],
    {},
    async ({ page, runs }) => {
      await page.waitForFunction(() =>
        document
          .querySelector('[aria-label="预计积分"]')
          ?.textContent.includes("123"),
      );
      assert.equal(runs.length, 0);
    },
  );
  await run(
    "cancelled and blurred drags end",
    graph(),
    [image],
    {},
    async ({ page }) => {
      const result = await page.evaluate(async () => {
        const card = document.querySelector('[data-node-id="n0"]'),
          frame = () =>
            new Promise((r) =>
              requestAnimationFrame(() => requestAnimationFrame(r)),
            );
        const outcomes = [];
        for (const event of ["pointercancel", "blur"]) {
          const rect = card.getBoundingClientRect(),
            x = rect.x + 40,
            y = rect.y + 40;
          const pointer = (name, dx, buttons) =>
            new PointerEvent(name, {
              bubbles: true,
              button: 0,
              buttons,
              clientX: x + dx,
              clientY: y,
              pointerId: 4,
            });
          card.dispatchEvent(pointer("pointerdown", 0, 1));
          window.dispatchEvent(pointer("pointermove", 30, 1));
          await frame();
          window.dispatchEvent(
            event === "blur" ? new Event(event) : pointer(event, 30, 0),
          );
          await frame();
          const before = card.style.transform;
          window.dispatchEvent(pointer("pointermove", 100, 0));
          await frame();
          outcomes.push(
            before === card.style.transform &&
              !card.classList.contains("is-dragging"),
          );
        }
        return outcomes;
      });
      assert.deepEqual(result, [true, true]);
    },
  );
  return results;
}
async function performanceCases(browser) {
  const results = [];
  for (const count of [40, 400]) {
    const { page, context } = await fixture(browser, graph(count, true));
    try {
      await page.waitForTimeout(250);
      const result = await page.evaluate(async () => {
        const stage = document.querySelector(".canvas-stage"),
          intervals = [];
        const frame = () => new Promise((r) => requestAnimationFrame(r));
        let last = await frame();
        for (let i = 0; i < 36; i++) {
          stage.dispatchEvent(
            new WheelEvent("wheel", {
              bubbles: true,
              cancelable: true,
              deltaX: i % 2 ? 4 : -4,
              deltaY: 3,
            }),
          );
          const now = await frame();
          if (i >= 4) intervals.push(now - last);
          last = now;
        }
        intervals.sort((a, b) => a - b);
        return {
          paths: document.querySelectorAll(".canvas-edges g path").length,
          p95: intervals[Math.floor(intervals.length * 0.95)],
        };
      });
      assert.ok(result.paths <= 4);
      assert.ok(result.p95 < 35, JSON.stringify(result));
      results.push({ count, ...result });
    } finally {
      await context.close();
    }
  }
  const models = [
    image,
    ...Array.from({ length: 95 }, (_, i) =>
      model("qa-image-" + i, "image", image.capabilities),
    ),
  ];
  const { page, context, calls } = await fixture(browser, graph(), models);
  try {
    await page.locator('[data-node-id="n0"]').click();
    await page.waitForTimeout(250);
    const times = [];
    for (let i = 0; i < 3; i++) {
      times.push(
        await page.evaluate(async () => {
          const start = performance.now();
          document.querySelector(".canvas-prompt-model >button").click();
          await new Promise((r) =>
            requestAnimationFrame(() => requestAnimationFrame(r)),
          );
          return performance.now() - start;
        }),
      );
      await page.locator(".canvas-prompt-model >button").click();
    }
    results.push({
      menu96: times,
      catalogRequests: calls.filter((c) => c.startsWith("/api/ai/models"))
        .length,
    });
    assert.equal(calls.filter((c) => c.startsWith("/api/ai/models")).length, 1);
    assert.ok(Math.max(...times) < 50, JSON.stringify(times));
    await page.locator(".canvas-prompt-model >button").click();
    assert.equal(
      await page.locator(".creator-home__modelMenu button").count(),
      21,
    );
    await page.getByRole("button", { name: /显示更多模型/ }).click();
    assert.equal(
      await page.locator(".creator-home__modelMenu button").count(),
      41,
    );
  } finally {
    await context.close();
  }
  const slow = await fixture(browser, graph(), [image], { authDelay: 1200 });
  try {
    const resources = await slow.page.evaluate(() =>
      performance
        .getEntriesByType("resource")
        .map((r) => ({ name: r.name, start: r.startTime, end: r.responseEnd })),
    );
    const auth = resources.find((r) => r.name.endsWith("/api/auth/me"));
    const script = resources.find((r) =>
      /\/(CanvasPage|canvas)-[^/]+\.js$/.test(r.name),
    );
    assert.ok(
      script && auth && script.start < auth.end - 500,
      JSON.stringify({ script, auth }),
    );
    results.push({ canvasScriptStarted: script.start, authFinished: auth.end });
  } finally {
    await slow.context.close();
  }
  return results;
}
module.exports = { fixture, graph, image, model };
if (require.main === module) (async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME_EXECUTABLE,
  });
  try {
    console.log(
      JSON.stringify({
        cases: await cases(browser),
        performance: await performanceCases(browser),
      }),
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
