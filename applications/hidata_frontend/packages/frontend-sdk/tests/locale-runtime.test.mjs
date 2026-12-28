import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import vm from "node:vm";
import { createDomLocalizer } from "../src/i18n/dom-localizer.ts";
import { createTranslator } from "../src/i18n/translator.ts";

const require = createRequire(
  new URL("../../../hidata_common_frontend/package.json", import.meta.url),
);
const { JSDOM, CookieJar } = require("jsdom");
const ts = require("typescript");
// Compile the actual browser entry as CommonJS so downloads can be controlled
// independently of the network, while keeping its real storage and DOM logic.
const source = ts.transpileModule(
  readFileSync(new URL("../src/localization.ts", import.meta.url), "utf8").replace("import.meta.env.VITE_LOCALE_COOKIE_DOMAIN", JSON.stringify("example.com")),
  {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      esModuleInterop: true,
    },
  },
).outputText;
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
function runtime({ url = "https://example.com/home", jar, download } = {}) {
  const page = new JSDOM(
    "<!doctype html><title>保存</title><body><button>保存</button></body>",
    { url, cookieJar: jar, pretendToBeVisual: true },
  );
  const { window } = page;
  const exports = {};
  const calls = [];
  vm.runInNewContext(source, {
    exports,
    window,
    document: window.document,
    location: window.location,
    localStorage: window.localStorage,
    CustomEvent: window.CustomEvent,
    require(path) {
      if (path === "./i18n/dom-localizer") return { createDomLocalizer };
      if (path === "./i18n/translator") return { createTranslator };
      const locale = path.match(/locales\/(.+)\.json$/)?.[1];
      assert.ok(locale, `Unexpected import ${path}`);
      calls.push(locale);
      if (download) return download(locale);
      return {
        保存: {
          "en-US": "Save",
          "ja-JP": "保存する",
          "ko-KR": "저장",
          "id-ID": "Simpan",
          "th-TH": "บันทึก",
        }[locale],
      };
    },
  });
  return { ...exports, window, calls, close: () => window.close() };
}

test("only supported language tags normalize; invalid runtime values are ignored", () => {
  const app = runtime();
  try {
    for (const [input, expected] of [
      ["en-GB", "en-US"],
      ["ja_jp", "ja-JP"],
      ["ko", "ko-KR"],
      ["id-ID", "id-ID"],
      ["th", "th-TH"],
      ["z", null],
      ["j", null],
      ["enough", null],
      [null, null],
      [{}, null],
    ])
      assert.equal(app.normalizeLocale(input), expected);
    app.setLocale("invalid");
    assert.equal(app.getLocale(), "zh-CN");
  } finally {
    app.close();
  }
});

test("apex and subdomain choices replace older host-only cookies", () => {
  const jar = new CookieJar();
  const home = runtime({ jar });
  const admin = runtime({ url: "https://admin.example.com/dashboard", jar });
  try {
    home.window.document.cookie = "hidataai_locale=en-US; Path=/";
    home.setLocale("ja-JP");
    assert.equal(admin.getLocale(), "ja-JP");
    admin.window.document.cookie = "hidataai_locale=ko-KR; Path=/";
    admin.setLocale("id-ID");
    assert.equal(home.getLocale(), "id-ID");
    home.setLocale("zh-CN");
    assert.equal(admin.getLocale(), "zh-CN");
    assert.equal(jar.getCookiesSync("https://example.com").length, 1);
    assert.equal(jar.getCookiesSync("https://admin.example.com").length, 1);
  } finally {
    home.close();
    admin.close();
  }
});

test("Chinese loads no dictionary; every language and Chinese can be selected repeatedly", async () => {
  const app = runtime();
  try {
    app.installFrontendLocalization();
    await tick();
    assert.deepEqual(app.calls, []);
    for (const locale of [
      "en-US",
      "ja-JP",
      "ko-KR",
      "id-ID",
      "th-TH",
      "zh-CN",
      "en-US",
      "zh-CN",
    ]) {
      app.setLocale(locale);
      await tick();
      assert.equal(app.window.document.documentElement.lang, locale);
      assert.equal(
        app.window.document.querySelector("button").textContent,
        app.localize("保存"),
      );
    }
    assert.equal(
      app.window.document.querySelector("button").textContent,
      "保存",
    );
    assert.equal(app.calls.length, 5);
  } finally {
    app.close();
  }
});

test("a failed dictionary restores readable Chinese and the same locale can retry", async () => {
  let failed = true;
  const app = runtime({
    download(locale) {
      if (locale === "ja-JP" && failed) throw new Error("offline");
      return { 保存: locale === "ja-JP" ? "保存する" : "Save" };
    },
  });
  try {
    app.installFrontendLocalization();
    app.setLocale("en-US");
    await tick();
    app.setLocale("ja-JP");
    await tick();
    assert.equal(
      app.window.document.querySelector("button").textContent,
      "保存",
    );
    assert.equal(app.window.document.documentElement.lang, "zh-CN");
    assert.equal(
      app.window.document.documentElement.hasAttribute("data-locale-pending"),
      false,
    );
    failed = false;
    app.setLocale("ja-JP");
    await tick();
    assert.equal(
      app.window.document.querySelector("button").textContent,
      "保存する",
    );
    assert.equal(app.window.document.documentElement.lang, "ja-JP");
  } finally {
    app.close();
  }
});

test("a stale download cannot undo switching back to Chinese", async () => {
  const app = runtime();
  try {
    app.setLocale("ja-JP");
    app.installFrontendLocalization();
    app.setLocale("zh-CN");
    await tick();
    assert.equal(app.window.document.documentElement.lang, "zh-CN");
    assert.equal(
      app.window.document.querySelector("button").textContent,
      "保存",
    );
    assert.equal(
      app.window.document.documentElement.hasAttribute("data-locale-pending"),
      false,
    );
  } finally {
    app.close();
  }
});

test("blocked localStorage and malformed cookies do not break switching", async () => {
  const app = runtime();
  try {
    Object.defineProperty(app.window.Storage.prototype, "getItem", {
      value() {
        throw new Error("blocked");
      },
    });
    Object.defineProperty(app.window.Storage.prototype, "setItem", {
      value() {
        throw new Error("blocked");
      },
    });
    app.window.document.cookie = "hidataai_locale=%invalid; Path=/";
    assert.equal(app.getLocale(), "zh-CN");
    app.installFrontendLocalization();
    app.setLocale("ko-KR");
    await tick();
    assert.equal(
      app.window.document.querySelector("button").textContent,
      "저장",
    );
  } finally {
    app.close();
  }
});

test("returning from another application synchronizes mounted language selectors", async () => {
  const jar = new CookieJar();
  const home = runtime({ jar });
  const admin = runtime({ url: "https://admin.example.com/dashboard", jar });
  const events = [];
  try {
    home.installFrontendLocalization();
    home.window.addEventListener(home.LOCALE_CHANGE_EVENT, (event) =>
      events.push(event.detail),
    );
    admin.setLocale("ko-KR");
    home.window.dispatchEvent(new home.window.Event("focus"));
    await tick();
    assert.equal(home.window.document.documentElement.lang, "ko-KR");
    assert.equal(events.at(-1), "ko-KR");
    admin.setLocale("ja-JP");
    home.window.dispatchEvent(
      new home.window.StorageEvent("storage", {
        key: "hidataai.locale",
        newValue: "ja-JP",
      }),
    );
    await tick();
    assert.equal(home.window.document.documentElement.lang, "ja-JP");
    assert.equal(events.at(-1), "ja-JP");
  } finally {
    home.close();
    admin.close();
  }
});

test("a compact first screen is readable offline and merges the full catalog after reconnect", async () => {
  let offline = true;
  let release;
  const ready = new Promise((resolve) => { release = resolve; });
  const app = runtime({
    download() {
      if (offline) throw new Error("offline");
      return { 保存: "Save", 加载: "Load" };
    },
  });
  try {
    app.setLocale("en-US");
    app.installFrontendLocalization({
      load: async () => ({ 保存: "Save draft" }),
      ready: () => ready,
    });
    await tick();
    const root = app.window.document.documentElement;
    assert.equal(root.hasAttribute("data-locale-pending"), false);
    assert.equal(app.window.document.querySelector("button").textContent, "Save draft");
    assert.deepEqual(app.calls, []);
    release();
    await tick();
    assert.equal(root.lang, "en-US");
    assert.equal(app.localize("保存"), "Save draft");
    offline = false;
    app.window.dispatchEvent(new app.window.Event("online"));
    await tick();
    assert.deepEqual(app.calls, ["en-US", "en-US"]);
    assert.equal(app.localize("加载"), "Load");
    assert.equal(app.localize("保存"), "Save draft");
    app.setLocale("zh-CN");
    assert.equal(app.window.document.querySelector("button").textContent, "保存");
  } finally {
    app.close();
  }
});
