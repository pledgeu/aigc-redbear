import { workspaceOrigin } from "@hidata/frontend-sdk/workspace-navigation";
import { createAuthClient } from "@hidata/frontend-sdk/auth";

export function mainAppOrigin() {
  return workspaceOrigin("common");
}

export const redirectToLogin = () => {
  // 保留当前管理页面路径与查询参数，登录后可回到原具体页面
  const currentAdminPath = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  const adminTarget = `${window.location.origin}${currentAdminPath}`;
  const loginUrl = new URL("/login", mainAppOrigin());

  loginUrl.searchParams.set("redirect", adminTarget);
  loginUrl.searchParams.set("reason", "expired");
  window.location.replace(loginUrl.href);
};

const authClient = createAuthClient({
  onExpired: redirectToLogin,
  networkErrorMessage: "无法连接管理服务",
});

import { resolveFrontendEnvironment } from "@hidata/frontend-sdk/environment";
const environment = resolveFrontendEnvironment(
  import.meta.env,
  import.meta.env.MODE,
);
export const adminFetch: typeof authClient.fetch = async (url, init) => {
  if (import.meta.env.DEV && environment.mockEnabled) {
    const { mockFinanceFetch } =
      await import("../features/finance/mocks/finance-mock");
    return mockFinanceFetch(String(url), init);
  }
  return authClient.fetch(url, init);
};
