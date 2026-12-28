const defaultRedactedKeys = [
  "authorization",
  "cookie",
  "password",
  "token",
  "secret",
  "api_key",
  "access_token",
  "refresh_token",
  "prompt",
  "messages",
  "signature",
  "idempotency_key",
];

const levelWeights = {
  debug: 10,
  info: 20,
  warn: 30,
  error: 40,
};

let activeLogger = null;

function isBrowser() {
  return typeof window !== "undefined";
}

function randomId() {
  const cryptoApi = isBrowser() ? window.crypto : undefined;
  if (cryptoApi?.randomUUID) return cryptoApi.randomUUID().replace(/-/g, "");
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
}

function normalizeLevel(value, fallback = "info") {
  const level = String(value || fallback).toLowerCase();
  return Object.hasOwn(levelWeights, level) ? level : fallback;
}

function redact(value, redactedKeys = defaultRedactedKeys) {
  if (Array.isArray(value))
    return value.map((item) => redact(item, redactedKeys));
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(
    Object.entries(value).map(([key, item]) => {
      const normalized = key.toLowerCase().replace(/-/g, "_");
      const shouldRedact = redactedKeys.some((sensitive) =>
        normalized.includes(sensitive),
      );
      return [
        key,
        shouldRedact ? "***REDACTED***" : redact(item, redactedKeys),
      ];
    }),
  );
}

function safePath(value) {
  if (!value) return "";
  try {
    const base = isBrowser() ? window.location.origin : "https://local.invalid";
    const url = new URL(value, base);
    // External storage paths and signed query strings are capabilities.
    if (url.origin !== base || !/^https?:$/.test(url.protocol)) return "[external]";
    return url.pathname;
  } catch {
    return "[invalid]";
  }
}

function makePayload(logger, level, event, fields) {
  return {
    timestamp: new Date().toISOString(),
    level,
    service: logger.serviceName,
    environment: logger.environment,
    event,
    request_id: fields?.request_id || logger.getRequestId(),
    page_path: isBrowser() ? window.location.pathname : "",
    ...redact(fields || {}, logger.redactedKeys),
  };
}

function emitToConsole(level, payload) {
  const method =
    level === "debug" ? "debug" : level === "warn" ? "warn" : level;
  const writer = console[method] || console.info;
  writer.call(console, JSON.stringify(payload));
}

function uploadLog(logger, payload) {
  if (!logger.uploadEnabled || !logger.uploadUrl || !isBrowser()) return;
  const body = JSON.stringify(payload);
  try {
    void fetch(logger.uploadUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Request-ID": payload.request_id,
      },
      body,
      credentials: "include",
      keepalive: true,
    }).catch(() => undefined);
  } catch {
    // Logging must never break user workflows.
  }
}

export function createRequestId(prefix = "web") {
  return `${prefix}_${randomId()}`;
}

export function getOrCreateRequestId() {
  if (!isBrowser()) return createRequestId();
  const existing =
    window.sessionStorage?.getItem("hidata.request_id") ||
    window.localStorage?.getItem("hidata.request_id");
  if (existing) return existing;
  const requestId = createRequestId();
  window.sessionStorage?.setItem("hidata.request_id", requestId);
  return requestId;
}

export function createFrontendLogger(options = {}) {
  const logger = {
    serviceName: options.serviceName || "hidata_frontend",
    environment: options.environment || "development",
    minLevel: normalizeLevel(options.minLevel, "info"),
    consoleEnabled: options.console !== false,
    uploadUrl: options.uploadUrl || "",
    uploadEnabled: Boolean(options.uploadEnabled && options.uploadUrl),
    redactedKeys: options.redactedKeys || defaultRedactedKeys,
    getRequestId: options.getRequestId || getOrCreateRequestId,
    emit(level, event, fields = {}) {
      const normalizedLevel = normalizeLevel(level);
      if (levelWeights[normalizedLevel] < levelWeights[this.minLevel]) return;
      const payload = makePayload(this, normalizedLevel, event, fields);
      if (this.consoleEnabled) emitToConsole(normalizedLevel, payload);
      uploadLog(this, payload);
      return payload;
    },
    debug(event, fields) {
      return this.emit("debug", event, fields);
    },
    info(event, fields) {
      return this.emit("info", event, fields);
    },
    warn(event, fields) {
      return this.emit("warn", event, fields);
    },
    error(event, fields) {
      return this.emit("error", event, fields);
    },
  };
  return logger;
}

export function setActiveLogger(logger) {
  activeLogger = logger;
  return logger;
}

export function getActiveLogger() {
  if (!activeLogger) activeLogger = createFrontendLogger();
  return activeLogger;
}

export function installBrowserLogging(logger = getActiveLogger()) {
  if (!isBrowser() || window.__hidataBrowserLoggingInstalled) return;
  window.__hidataBrowserLoggingInstalled = true;

  window.addEventListener("error", (event) => {
    logger.error("browser_error", {
      filename: safePath(event.filename),
      lineno: event.lineno,
      colno: event.colno,
    });
  });

  window.addEventListener("unhandledrejection", (event) => {
    logger.error("browser_unhandled_rejection", {
      aborted: event.reason?.name === "AbortError",
    });
  });
}

export function logRouteTransition(logger, to, from, fields = {}) {
  logger.info("route_transition", {
    from_path: safePath(from?.fullPath),
    to_path: safePath(to?.fullPath),
    route_name: to?.name ? String(to.name) : "",
    ...fields,
  });
}

export async function loggedFetch(input, init = {}, options = {}) {
  const logger = options.logger || getActiveLogger();
  const startedAt = performance.now();
  const headers = new Headers(init.headers || {});
  const requestId =
    headers.get("X-Request-ID") || options.requestId || createRequestId();
  headers.set("X-Request-ID", requestId);
  const method = String(init.method || "GET").toUpperCase();
  const url = safePath(
    typeof input === "string"
      ? input
      : input instanceof URL
        ? input.href
        : input.url,
  );

  try {
    const response = await fetch(input, { ...init, method, headers });
    const elapsedMs = Math.round((performance.now() - startedAt) * 100) / 100;
    const trace = response.headers?.get("X-Request-ID") || "";
    const fields = {
      request_id: /^[a-f0-9-]{32,36}$/i.test(trace) ? trace : requestId,
      http_method: method,
      url,
      status_code: response.status,
      elapsed_ms: elapsedMs,
    };
    if (!response.ok) logger.warn("frontend_request_rejected", fields);
    else logger.info("frontend_request_completed", fields);
    return response;
  } catch (error) {
    logger.error("frontend_request_failed", {
      request_id: requestId,
      http_method: method,
      url,
      elapsed_ms: Math.round((performance.now() - startedAt) * 100) / 100,
      aborted: error?.name === "AbortError",
    });
    throw error;
  }
}
