import assert from "node:assert/strict";
import test from "node:test";
import {
  dashboardProviders,
  isVisibleProvider,
  providerPortal,
} from "../src/pages/provider-balances/providerPresentation.ts";

test("retiring Xiaojuzi hides its account and portal without changing the report", () => {
  const providers = [
    { code: "xiaojuzi", name: "旧账户", call_count_30d: 12, cost_30d: "3.40" },
    { code: "hispeed", name: "HiSpeed" },
  ];
  const original = structuredClone(providers);

  assert.equal(isVisibleProvider("xiaojuzi"), false);
  assert.equal(providerPortal("xiaojuzi"), undefined);
  assert.deepEqual(dashboardProviders(providers), [original[1]]);
  assert.deepEqual(providers, original);
});

test("The console lists only HiSpeed and links to its dashboard", () => {
  const providers = [
    "rayix", "wavespeed", "token6688_video", "tencent_vod", "token6688_audio",
    "hispeed", "token6688", "unknown", "",
  ].map((code) => ({ code }));
  assert.deepEqual(dashboardProviders(providers), [{ code: "hispeed" }]);
  assert.deepEqual(dashboardProviders([]), []);
  assert.equal(providerPortal("wavespeed"), undefined);
  assert.equal(providerPortal("rayix"), undefined);
  assert.equal(providerPortal("hispeed"), "https://hispeed.hidata.art/hispeed/dashboard");
});
