import { guestPreviewEnabled } from "@/shared/config/runtime";
import {
  clearLegacyAuthTokens,
  createAuthClient,
  type AuthApiResponse,
} from "@hidata/frontend-sdk/auth";

export type CurrentUser = {
  id: number;
  account: string;
  username: string;
  role: string;
  point?: number;
  status: number;
  phone_masked?: string;
  needs_credentials?: boolean;
  create_time?: string;
};

type ApiResponse<T> = AuthApiResponse<T>;
type AuthExpiredHandler = (redirect: string) => void;

const guestPreviewUser: CurrentUser = {
  id: 0,
  account: "guest-preview",
  username: "本地预览",
  role: "guest",
  point: 100_000,
  status: 1,
};

const SESSION_CHECK_INTERVAL_MS = 5 * 60_000;
// Route changes should not repeat the same /api/auth/me request every minute.
// The foreground/session monitor already verifies the cookie on this cadence,
// while every authenticated API request still handles a 401 immediately.
const USER_CACHE_TTL_MS = SESSION_CHECK_INTERVAL_MS;

let cachedUser: CurrentUser | null = null;
let cachedUserAt = 0;
let currentUserRequest: Promise<CurrentUser> | null = null;
let authExpiredHandler: AuthExpiredHandler | null = null;
let authExpiryHandled = false;
let crossTabAuthTransition = false;

const readStoredUser = (): CurrentUser | null => {
  try {
    const value = localStorage.getItem("user");
    return value ? (JSON.parse(value) as CurrentUser) : null;
  } catch {
    return null;
  }
};

const clearUnscopedDrafts = () => {
  localStorage.removeItem("hidataai.canvas.draft.v1");
  localStorage.removeItem("hidataai.canvas.home-handoff.v1");
};

const reconcileCrossTabAccount = () => {
  const previousUserId = Number(cachedUser?.id || 0);
  const nextUserId = Number(readStoredUser()?.id || 0);
  if (previousUserId && previousUserId !== nextUserId) {
    crossTabAuthTransition = true;
    cachedUser = null;
    cachedUserAt = 0;
    currentUserRequest = null;
    window.location.replace(nextUserId ? "/home" : "/login");
    return;
  }
  crossTabAuthTransition = false;
};

if (typeof window !== "undefined") {
  clearLegacyAuthTokens();
  window.addEventListener("storage", (event) => {
    if (event.storageArea !== localStorage || event.key !== "user") return;
    crossTabAuthTransition = true;
    window.setTimeout(reconcileCrossTabAccount, 0);
  });
}

// Authentication state is represented by the server session cookie. This
// helper deliberately returns only a boolean and never exposes a credential.
export const hasAuthSession = () => Boolean(getCachedUser());

export const saveAuthSession = (user?: CurrentUser) => {
  let previousUserId = 0;
  try {
    previousUserId = Number(
      JSON.parse(localStorage.getItem("user") || "{}")?.id || 0,
    );
  } catch {
    previousUserId = 0;
  }
  if (user && previousUserId !== Number(user.id)) {
    clearUnscopedDrafts();
  }
  authExpiryHandled = false;
  crossTabAuthTransition = false;
  if (user) {
    cachedUser = user;
    cachedUserAt = Date.now();
    localStorage.setItem("user", JSON.stringify(user));
  }
};

export const getCachedUser = (): CurrentUser | null => {
  if (guestPreviewEnabled) return guestPreviewUser;
  const storedUser = readStoredUser();
  if (cachedUser && Number(storedUser?.id || 0) !== cachedUser.id) {
    reconcileCrossTabAccount();
    return null;
  }
  if (cachedUser) return cachedUser;
  cachedUser = storedUser;
  return cachedUser;
};

export const clearAuthSession = () => {
  cachedUser = null;
  cachedUserAt = 0;
  currentUserRequest = null;
  clearLegacyAuthTokens();
  localStorage.removeItem("user");
  clearUnscopedDrafts();
};

export const hasFreshCachedUser = () =>
  Boolean(getCachedUser() && Date.now() - cachedUserAt < USER_CACHE_TTL_MS);

export const setAuthExpiredHandler = (handler: AuthExpiredHandler) => {
  authExpiredHandler = handler;
};

const currentRedirect = () =>
  `${window.location.pathname}` +
  `${window.location.search}` +
  `${window.location.hash}`;

const handleAuthExpired = () => {
  clearAuthSession();
  if (authExpiryHandled) return;
  authExpiryHandled = true;
  authExpiredHandler?.(currentRedirect());
};

const authClient = createAuthClient<CurrentUser>({
  cookiePrefix: import.meta.env.VITE_HISPEED_COOKIE_PREFIX,
  onSession: (session) => {
    saveAuthSession(session.user);
  },
  onExpired: handleAuthExpired,
  networkErrorMessage: "无法连接 HiSpeed 服务，请稍后重试",
});

export const refreshAuthSession = async () => authClient.refresh();

export const ensureAuthSession = async (
  options: {
    verify?: boolean;
    silent?: boolean;
  } = {},
): Promise<CurrentUser | null> => {
  if (guestPreviewEnabled) return guestPreviewUser;
  try {
    const user = getCachedUser();
    // A user restored from localStorage is identity context only; it does not
    // prove that the HttpOnly access cookie is still valid. Verify once before
    // rendering a protected workspace so authenticated <img>/<video> requests
    // cannot race ahead of session refresh and remain permanently broken.
    if (options.verify || !user || !hasFreshCachedUser()) {
      return await fetchCurrentUser({ force: true });
    }
    return user;
  } catch (error) {
    if (options.silent) clearAuthSession();
    else handleAuthExpired();
    throw error;
  }
};

export const authFetch = async (
  input: RequestInfo | URL,
  init: RequestInit = {},
) => {
  if (crossTabAuthTransition) {
    throw new Error("检测到账号已在其他标签页切换，" + "已停止提交旧账号数据");
  }
  return authClient.fetch(input, init);
};

export const logoutAuthSession = async () => {
  const response = await authFetch("/api/auth/logout", { method: "POST" });
  if (!response.ok || !(await response.json()).success)
    throw new Error("未能退出登录，请重试。");
  clearAuthSession();
};

export const fetchCurrentUser = async (
  options: { force?: boolean } = {},
): Promise<CurrentUser> => {
  if (guestPreviewEnabled) return guestPreviewUser;
  const localUser = getCachedUser();
  if (
    !options.force &&
    localUser &&
    Date.now() - cachedUserAt < USER_CACHE_TTL_MS
  )
    return localUser;
  if (!options.force && currentUserRequest) {
    return currentUserRequest;
  }

  currentUserRequest = authFetch("/api/auth/me")
    .then(async (response) => {
      const result = (await response.json()) as ApiResponse<CurrentUser | { user: CurrentUser }>;
      if (!response.ok || result.code !== 200 || !result.data) {
        throw new Error(result.message || "登录状态已失效");
      }
      const user = "user" in result.data ? result.data.user : result.data;
      if (!user || !(Number(user.id) > 0)) throw new Error("用户资料无效，请重新登录");
      // Account balance belongs to billing, not the canonical user identity schema.
      const previous = getCachedUser();
      const balanceResponse = await authFetch("/api/billing/points/overview").catch(() => null);
      const balancePayload = await balanceResponse?.json().catch(() => null);
      const balance = balancePayload?.data?.balance ?? balancePayload?.balance;
      const point = balanceResponse?.ok && typeof balance === "number" && Number.isFinite(balance)
        ? balance : previous?.id === user.id ? previous.point : undefined;
      const identity = { ...user, point };
      saveAuthSession(identity);
      return identity;
    })
    .finally(() => {
      currentUserRequest = null;
    });
  return currentUserRequest;
};

export const startAuthSessionMonitor = (shouldCheck: () => boolean) => {
  let checking = false;
  const check = async () => {
    if (checking || !shouldCheck() || !getCachedUser()) {
      return;
    }
    checking = true;
    try {
      await ensureAuthSession({ verify: true });
    } catch {
      // The auth client performs the single expiry redirect.
    } finally {
      checking = false;
    }
  };

  const onFocus = () => {
    void check();
  };
  const onVisibility = () => {
    if (document.visibilityState === "visible") {
      void check();
    }
  };
  window.addEventListener("focus", onFocus);
  document.addEventListener("visibilitychange", onVisibility);
  const timer = window.setInterval(
    () => void check(),
    SESSION_CHECK_INTERVAL_MS,
  );

  return () => {
    window.removeEventListener("focus", onFocus);
    document.removeEventListener("visibilitychange", onVisibility);
    window.clearInterval(timer);
  };
};
