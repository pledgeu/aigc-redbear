import assert from "node:assert/strict";
import { test, afterEach } from "node:test";
import {
  HOME_THEME_KEY,
  SIDEBAR_COLLAPSED_KEY,
  readStoredHomeTheme,
  writeStoredHomeTheme,
  readStoredSidebarCollapsed,
  writeStoredSidebarCollapsed,
} from "../src/theme.js";
afterEach(() => {
  delete globalThis.document;
  delete globalThis.localStorage;
  delete globalThis.location;
});
test("preferences work without browser globals", () => {
  assert.equal(readStoredHomeTheme(), "light");
  assert.equal(readStoredSidebarCollapsed(), false);
  writeStoredHomeTheme("dark");
});
test("cookies share preferences across application ports and override stale local storage", () => {
  globalThis.document = {
    cookie: `${HOME_THEME_KEY}=dark; ${SIDEBAR_COLLAPSED_KEY}=1`,
  };
  globalThis.localStorage = { getItem: () => "light" };
  assert.equal(readStoredHomeTheme(), "dark");
  assert.equal(readStoredSidebarCollapsed(), true);
});
test("malformed cookie falls back to local storage", () => {
  globalThis.document = { cookie: `${HOME_THEME_KEY}=%E0%A4%A` };
  globalThis.localStorage = { getItem: () => "dark" };
  assert.equal(readStoredHomeTheme(), "dark");
});
test("blocked browser storage does not stop rendering or preference changes", () => {
  globalThis.document = Object.defineProperty({}, "cookie", {
    get() {
      throw new Error("blocked");
    },
    set() {
      throw new Error("blocked");
    },
  });
  globalThis.localStorage = {
    getItem() {
      throw new Error("blocked");
    },
    setItem() {
      throw new Error("blocked");
    },
  };
  assert.equal(readStoredHomeTheme(), "light");
  writeStoredHomeTheme("dark");
});
test("invalid stored values use safe defaults", () => {
  globalThis.localStorage = { getItem: () => "unexpected" };
  assert.equal(readStoredHomeTheme(), "light");
  assert.equal(readStoredSidebarCollapsed(), false);
});
test("writes whitelist theme and add secure cookie attributes on https", () => {
  const values = new Map();
  globalThis.localStorage = { setItem: (key, value) => values.set(key, value) };
  globalThis.document = { cookie: "" };
  globalThis.location = { protocol: "https:" };
  writeStoredHomeTheme("dark");
  assert.equal(values.get(HOME_THEME_KEY), "dark");
  assert.match(document.cookie, /SameSite=Lax; Secure$/);
  writeStoredSidebarCollapsed(true);
  assert.equal(values.get(SIDEBAR_COLLAPSED_KEY), "1");
  writeStoredHomeTheme("invalid");
  assert.equal(values.get(HOME_THEME_KEY), "light");
});
