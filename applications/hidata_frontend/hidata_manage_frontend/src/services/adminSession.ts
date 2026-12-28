import { createAuthClient } from "@hidata/frontend-sdk/auth";

export function createAdminSession(onLoginRequired: () => void) {
  // Never replay a request belonging to a previous account after a refresh.
  let generation = 0;
  const client = createAuthClient({
    getSessionScope: () => generation,
    networkErrorMessage: "无法连接管理服务，请稍后重试",
  });

  function endSession() {
    generation++;
    onLoginRequired();
  }

  const request: typeof client.fetch = async (url, init) => {
    const started = generation;
    const response = await client.fetch(url, init);
    if (started !== generation) throw new Error("登录状态已变更");
    // The SDK has already tried to refresh the session before returning a 401.
    if (response.status === 401) endSession();
    return response;
  };

  async function login(account: string, password: string) {
    const response = await client.fetch("/api/auth/login", {
      method: "POST",
      redirect: "error",
      signal: AbortSignal.timeout(20000),
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account: account.trim(), password }),
    });
    const data = await response.json().catch(() => null);
    if (response.status === 429 || response.status === 423)
      throw new Error("登录尝试过于频繁，请稍后再试");
    if (!response.ok || data?.success !== true || data?.data?.authenticated !== true) {
      // Never echo a submitted credential or an arbitrary server error into the page.
      if ([400, 401, 403, 422].includes(response.status))
        throw new Error("登录失败，请检查账号和密码");
      throw new Error("登录服务暂时不可用，请稍后再试");
    }
    generation++;
  }

  async function logout() {
    const response = await client.fetch("/api/auth/logout", {
      method: "POST",
      redirect: "error",
      signal: AbortSignal.timeout(15000),
    });
    if (response.status !== 401 && response.status !== 204) {
      const payload = await response.json().catch(() => null);
      if (!response.ok || payload?.success !== true) throw new Error("退出失败，请重试");
    }
    endSession();
  }

  return { request, login, logout };
}
