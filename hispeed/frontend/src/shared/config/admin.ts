/** Local previews run on two ports. Production serves both apps on one origin. */
export function managementUrl(origin: string, configured = import.meta.env?.VITE_MANAGE_APP_URL) {
  const base = new URL(configured || "/admin/", origin);
  if (!configured && base.port === "18573" &&
      (["127.0.0.1", "localhost"].includes(base.hostname) || base.hostname.endsWith(".localhost"))) {
    base.port = "18577";
    base.pathname = "/";
  }
  if (!base.pathname.endsWith("/")) base.pathname += "/";
  return base;
}

export function managementDestination(target: unknown, origin: string) {
  if (typeof target !== "string" || /[\\\x00-\x1f\x7f]/.test(target)) return;
  if (!/^(?:https?:\/\/|\/(?!\/))/.test(target)) return;
  const path = target.split(/[?#]/, 1)[0] || "";
  if (/(?:^|\/)\.{1,2}(?:\/|$)|%(?:2e|2f|5c|0d|0a)/i.test(path)) return;
  try {
    const base = managementUrl(origin);
    const url = new URL(target, origin);
    if (!url.username && !url.password && url.origin === base.origin &&
        url.pathname.startsWith(base.pathname)) return url.href;
  } catch {
    // Invalid targets fall back to the console.
  }
}
