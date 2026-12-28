import type { ProviderBalance } from "../../api/providerBalances";

// Pin the five accounts identified on the 2026-12-02 dashboard by stable code.
// Renaming an account or adding a supplier must not change this priority.
const preferredCodes = [
  "token6688",
  "token6688_audio",
  "token6688_video",
  "wavespeed",
  "xiaojuzi",
];
const hiddenCodes = new Set([
  "",
  "tencent",
  "tencent_tokenhub",
  "tencent_vod",
  "xai",
  "spacex_ai",
  "ecloud",
  "moma",
]);

export const isVisibleProvider = (code: string) => !hiddenCodes.has(code);
const priority = (code: string) => {
  const index = preferredCodes.indexOf(code);
  return index < 0 ? preferredCodes.length : index;
};
export const dashboardProviders = (providers: ProviderBalance[]) =>
  providers
    .filter((provider) => isVisibleProvider(provider.code))
    .sort((a, b) => priority(a.code) - priority(b.code));

const portals: Record<string, string> = {
  xiaojuzi: "https://api.xjzapi.cc/profile",
  wavespeed: "https://wavespeed.ai/zh-CN/",
  rayix: "https://rayix.ruiyiqx.com/console.html",
};
export const providerPortal = (code: string) => portals[code];
