import { loggedFetch } from "./logger.js";

let refreshInFlight = null;

const unsafeMethods = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function readCookie(name) {
  if (typeof document === "undefined") return "";
  const prefix = `${encodeURIComponent(name)}=`;
  const item = document.cookie
    .split(";")
    .map((value) => value.trim())
    .find((value) => value.startsWith(prefix));
  return item ? decodeURIComponent(item.slice(prefix.length)) : "";
}

function requestInit(init = {}, cookiePrefix) {
  const method = String(init.method || "GET").toUpperCase();
  const headers = new Headers(init.headers || {});
  const csrfToken = getCsrfToken(cookiePrefix);
  if (unsafeMethods.has(method) && csrfToken && !headers.has("X-CSRF-Token")) {
    headers.set("X-CSRF-Token", csrfToken);
  }
  return { ...init, method, headers, credentials: "include" };
}

export function clearLegacyAuthTokens() {
  if (typeof localStorage === "undefined") return;
  ["access_token", "refresh_token", "token", "auth_token"].forEach((key) =>
    localStorage.removeItem(key),
  );
}

export function createAuthClient(options = {}) {
  const expired = () => options.onExpired?.();

  const perform = async (input, init = {}) => {
    try {
      return await loggedFetch(input, requestInit(init, options.cookiePrefix));
    } catch (error) {
      throw new Error(options.networkErrorMessage || "网络请求失败", {
        cause: error,
      });
    }
  };

  const refresh = async () => {
    if (!refreshInFlight) {
      refreshInFlight = (async () => {
        const response = await perform("/api/auth/refresh", { method: "POST" });
        const payload = await response
          .clone()
          .json()
          .catch(() => null);
        // A concurrent tab may have just rotated the shared HttpOnly cookie.
        // Retry the original request once, without clearing that new session.
        if (
          !response.ok &&
          !(response.status === 409 && payload?.code === 40901)
        ) {
          const error = new Error(
            [401, 403].includes(response.status)
              ? "登录状态已失效"
              : "登录服务暂时不可用，请稍后重试",
          );
          error.sessionExpired = [401, 403].includes(response.status);
          throw error;
        }
        return { response, session: payload?.data };
      })().finally(() => {
        refreshInFlight = null;
      });
    }
    try {
      const { response, session } = await refreshInFlight;
      if (session?.user) options.onSession?.(session);
      return response;
    } catch (error) {
      if (error.sessionExpired) expired();
      throw error;
    }
  };

  const authFetch = async (input, init = {}) => {
    const scope = options.getSessionScope?.();
    let response = await perform(input, init);
    const url = typeof input === "string" ? input : String(input);
    if (
      response.status !== 401 ||
      /\/api\/auth\/(?:refresh|login|register|logout)(?:[?#]|$)/.test(url)
    ) {
      return response;
    }
    let refreshed = false;
    try {
      await refresh();
      refreshed = true;
    } catch (error) {
      if (!error.sessionExpired) throw error;
      // A confirmed expired session was already reported by refresh.
    }
    if (
      options.getSessionScope &&
      scope != null &&
      scope !== options.getSessionScope()
    ) {
      throw new Error("登录账号已切换，请在新账号页面重新操作");
    }
    if (refreshed) response = await perform(input, init);
    return response;
  };

  return { fetch: authFetch, refresh };
}

// Parent-domain cookies can coexist with host-only HiSpeed sessions.
// Never fall back to a different application's token, including on refresh.
export function getCsrfToken(cookiePrefix = "") {
  return readCookie(`${cookiePrefix}csrf_token`);
}
export function readStoredAuthUser(key = "user") {
  if (typeof localStorage === "undefined") return null;
  try { return JSON.parse(localStorage.getItem(key) || "null"); } catch { return null; }
}
export function writeStoredAuthUser(user, key = "user") {
  if (typeof localStorage !== "undefined") localStorage.setItem(key, JSON.stringify(user));
}
export function clearStoredAuthUser(key = "user") {
  if (typeof localStorage !== "undefined") localStorage.removeItem(key);
}
