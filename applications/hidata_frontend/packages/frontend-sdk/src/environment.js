const environments = new Set([
  "development",
  "integration",
  "staging",
  "production",
]);

// A single build switch keeps purchases and upgrade links in sync across apps.
export const paymentsEnabled = import.meta.env?.VITE_PAYMENTS_ENABLED === "true";

function booleanValue(values, key, fallback) {
  const raw = values[key];
  if (raw === undefined || raw === "") return fallback;
  if (typeof raw === "boolean") return raw;
  const value = String(raw).trim().toLowerCase();
  if (["1", "true", "yes", "on"].includes(value)) return true;
  if (["0", "false", "no", "off"].includes(value)) return false;
  throw new Error(`${key} must be a boolean`);
}

/** Pure policy shared by Vite startup/build and browser entrypoints. */
export function resolveFrontendEnvironment(values = {}, mode = "production") {
  const environment = String(values.VITE_APP_ENV || mode)
    .trim()
    .toLowerCase();
  if (!environments.has(environment)) {
    throw new Error(
      "VITE_APP_ENV must be development, integration, staging, or production",
    );
  }
  if (mode === "production" && environment !== "production") {
    throw new Error("Production mode requires VITE_APP_ENV=production");
  }
  const mockEnabled = booleanValue(
    values,
    "VITE_MOCK_ENABLED",
    environment === "development",
  );
  const guestPreviewEnabled = booleanValue(
    values,
    "VITE_GUEST_PREVIEW",
    mockEnabled,
  );
  const integrationDemoEnabled = booleanValue(
    values,
    "VITE_INTEGRATION_DEMO",
    mockEnabled,
  );
  const enabled = Object.entries({
    VITE_MOCK_ENABLED: mockEnabled,
    VITE_GUEST_PREVIEW: guestPreviewEnabled,
    VITE_INTEGRATION_DEMO: integrationDemoEnabled,
  })
    .filter(([, value]) => value)
    .map(([key]) => key);
  if (environment !== "development" && enabled.length) {
    throw new Error(
      `${environment} forbids Mock/preview: ${enabled.join(", ")}`,
    );
  }
  if (!mockEnabled && (guestPreviewEnabled || integrationDemoEnabled)) {
    throw new Error("Preview and demo require VITE_MOCK_ENABLED=true");
  }
  return Object.freeze({
    environment,
    mockEnabled,
    guestPreviewEnabled,
    integrationDemoEnabled,
  });
}

export function installEnvironmentNotice(config) {
  if (!config.mockEnabled || typeof document === "undefined") return;
  const show = () => {
    if (document.getElementById("hidata-environment-notice")) return;
    const notice = document.createElement("aside");
    notice.id = "hidata-environment-notice";
    notice.setAttribute("role", "status");
    notice.textContent = "本地 Mock · 演示数据";
    notice.style.cssText =
      "position:fixed;bottom:12px;left:12px;z-index:10000;padding:8px 12px;border-radius:8px;background:#153d2c;color:#fff;font:12px/1.5 sans-serif;pointer-events:none;box-shadow:0 2px 12px #0003";
    document.body.appendChild(notice);
  };
  if (document.body) show();
  else document.addEventListener("DOMContentLoaded", show, { once: true });
}
