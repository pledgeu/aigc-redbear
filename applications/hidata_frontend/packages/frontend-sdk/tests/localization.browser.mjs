// Node 24 + Chrome; UI checks use local preview data and never submit a paid job.
// HOME_URL and APP_URLS can point to isolated production-build previews.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
const home = process.env.HOME_URL || "http://127.0.0.1:5173/home";
const apps = (
  process.env.APP_URLS ||
  "http://127.0.0.1:5174/canvas,http://127.0.0.1:5177/dashboard"
)
  .split(",")
  .filter(Boolean);
const locales = ["en-US", "id-ID", "ja-JP", "ko-KR", "th-TH", "zh-CN"];
const profile = mkdtempSync(join(tmpdir(), "hidata-locale-test-"));
const port = 9400 + Math.floor(Math.random() * 400);
const chrome = spawn(
  process.env.CHROME_EXECUTABLE ||
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  [
    "--headless=new",
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profile}`,
    "--no-first-run",
    "--disable-gpu",
    "--window-size=1440,1000",
    "about:blank",
  ],
  { stdio: "ignore" },
);
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
let socket;
const results = [];
const apiRequests = [];
const useFixtures = process.env.LOCAL_API_FIXTURES === "1";
try {
  let target;
  for (let i = 0; i < 60 && !target; i++) {
    await pause(200);
    try {
      target = (
        await (await fetch(`http://127.0.0.1:${port}/json`)).json()
      ).find((tab) => tab.type === "page");
    } catch {}
  }
  assert.ok(target, "Chrome must expose a debugging page");
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  let sequence = 0;
  const pending = new Map();
  const errors = [];
  socket.addEventListener("message", ({ data }) => {
    const message = JSON.parse(data);
    if (message.method === "Fetch.requestPaused") {
      void fulfillFixture(message.params).catch((error) =>
        errors.push(error.message),
      );
    }
    if (message.id) {
      pending.get(message.id)?.(message);
      pending.delete(message.id);
    }
    if (message.method === "Runtime.exceptionThrown")
      errors.push(
        message.params.exceptionDetails.exception?.description ||
          "Browser exception",
      );
  });
  const send = async (method, params = {}) => {
    const id = ++sequence;
    const response = new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`Timed out: ${method}`));
      }, 45000);
      pending.set(id, (message) => {
        clearTimeout(timer);
        message.error
          ? reject(new Error(JSON.stringify(message.error)))
          : resolve(message.result);
      });
    });
    socket.send(JSON.stringify({ id, method, params }));
    return response;
  };
  const fulfillFixture = async ({ requestId, request }) => {
    const url = new URL(request.url);
    if (url.hostname !== "127.0.0.1")
      throw new Error("Fixtures are for local previews only");
    apiRequests.push({ path: url.pathname, method: request.method });
    let status = 404;
    let payload = {
      code: 404,
      success: false,
      message: "Local QA: endpoint has no fixture",
    };
    if (request.method === "GET" && url.pathname === "/api/auth/me") {
      status = 200;
      payload = {
        code: 200,
        success: true,
        data: {
          id: 900001,
          username: "Locale QA",
          account: "locale-qa",
          point: 10000,
          is_admin: true,
        },
      };
    } else if (
      request.method === "GET" &&
      url.pathname === "/api/billing/points/overview"
    ) {
      status = 200;
      payload = { code: 200, success: true, data: { balance: 10000 } };
    } else if (!["GET", "HEAD", "OPTIONS"].includes(request.method)) {
      status = 405;
      payload = {
        code: 405,
        success: false,
        message: "Local QA: mutations are blocked",
      };
    }
    await send("Fetch.fulfillRequest", {
      requestId,
      responseCode: status,
      responseHeaders: [{ name: "Content-Type", value: "application/json" }],
      body: Buffer.from(JSON.stringify(payload)).toString("base64"),
    });
  };
  const evaluate = async (expression) => {
    const value = await send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    assert.equal(
      value.exceptionDetails,
      undefined,
      JSON.stringify(value.exceptionDetails),
    );
    return value.result.value;
  };
  const ready = async (locale) => {
    for (let attempt = 0; attempt < 100; attempt++) {
      if (
        await evaluate(
          `document.readyState === 'complete' && document.documentElement.lang === ${JSON.stringify(locale)} && !document.documentElement.hasAttribute('data-locale-pending') && (document.body?.innerText.length || 0) > 100 && [...document.querySelectorAll('.rose-loading')].every(el => getComputedStyle(el).display === 'none' || getComputedStyle(el).visibility === 'hidden')`,
        )
      )
        return;
      await pause(150);
    }
    throw new Error(
      `Page did not become ready in ${locale}: ${await evaluate("JSON.stringify({url:location.href,lang:document.documentElement.lang,text:document.body?.innerText.slice(0,160)})")}`,
    );
  };
  const visit = async (url, locale) => {
    errors.length = 0;
    await send("Page.stopLoading");
    await send("Page.navigate", { url });
    await ready(locale);
    // Let Vue finish rendering asynchronous route components.
    await pause(250);
    assert.deepEqual(errors, [], `${url}: ${errors.join("\n")}`);
    const state = await evaluate(
      `({lang:document.documentElement.lang,title:document.title,selectorCount:document.querySelectorAll('.hidata-language-switcher').length})`,
    );
    assert.equal(state.lang, locale);
    results.push({ url, ...state });
  };
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Network.enable");
  if (useFixtures) {
    await send("Fetch.enable", {
      patterns: [
        { urlPattern: "*://127.0.0.1:*/api/*", requestStage: "Request" },
      ],
    });
  }
  await send("Network.setCookie", {
    name: "hidataai_locale",
    value: "zh-CN",
    url: new URL(home).origin,
    path: "/",
  });
  for (const locale of locales) {
    await visit(
      home,
      locale === locales[0] ? "zh-CN" : locales[locales.indexOf(locale) - 1],
    );
    const selected = await evaluate(
      `(() => {const selector=document.querySelector('.hidata-language-switcher [role=combobox]');if(!selector)return false;selector.click();return true;})()`,
    );
    assert.equal(selected, true, "Home has a language selector");
    // Vue mounts the custom listbox on the next render turn.
    await pause(50);
    assert.equal(await evaluate(
      `(() => {const option=document.querySelector('.hidata-language-switcher [role=option][data-locale="${locale}"]');if(!option)return false;option.click();return true;})()`,
    ), true, "The requested language is available");
    await ready(locale);
    assert.equal(
      await evaluate(
        `document.querySelector('.hidata-language-switcher [role=combobox]').dataset.locale`,
      ),
      locale,
    );
    await send("Page.reload");
    await ready(locale);
    for (const url of apps) {
      await visit(url, locale);
      assert.equal(
        results.at(-1).selectorCount,
        0,
        "Only Home exposes the language selector",
      );
    }
    await visit(home, locale);
    await send("Emulation.setDeviceMetricsOverride", {
      width: 390,
      height: 844,
      deviceScaleFactor: 1,
      mobile: true,
    });
    const box = await evaluate(
      `(() => {const r=document.querySelector('.creator-language-switcher').getBoundingClientRect();return {x:r.x,right:r.right,bottom:r.bottom};})()`,
    );
    assert.ok(
      box.x >= 0 && box.right <= 391 && box.bottom <= 845,
      `Selector stays on screen: ${JSON.stringify(box)}`,
    );
    const hero = await evaluate(
      `(() => {const nodes=document.querySelectorAll('#creator-title > *');return [...nodes].map(el=>{const r=el.getBoundingClientRect();return {x:r.x,right:r.right};});})()`,
    );
    assert.ok(
      hero.every((r) => r.x >= -1 && r.right <= 391),
      `Translated headline stays on screen: ${JSON.stringify(hero)}`,
    );
    if (process.env.SHOT_DIR) {
      mkdirSync(process.env.SHOT_DIR, { recursive: true });
      const screenshot = await send("Page.captureScreenshot", {
        format: "png",
      });
      writeFileSync(
        join(process.env.SHOT_DIR, `${locale}-mobile.png`),
        Buffer.from(screenshot.data, "base64"),
      );
    }
    await send("Emulation.clearDeviceMetricsOverride");
  }
  console.log(
    JSON.stringify(
      {
        locales: locales.length,
        visits: results.length,
        localApiFixtures: useFixtures,
        apiRequestCount: apiRequests.length,
        apiPaths: [...new Set(apiRequests.map((r) => r.path))],
        results,
      },
      null,
      2,
    ),
  );
} finally {
  socket?.close();
  chrome.kill();
  await new Promise((resolve) =>
    chrome.exitCode !== null ? resolve() : chrome.once("exit", resolve),
  );
  rmSync(profile, { recursive: true, force: true });
}
