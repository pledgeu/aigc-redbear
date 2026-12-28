import { createAuthClient } from "@hidata/frontend-sdk/auth";

export const mainAppOrigin = (() => {
  const isLocalAdminDev =
    (["127.0.0.1", "localhost"].includes(window.location.hostname) || window.location.hostname.endsWith(".localhost")) &&
    ["18577", "5177", "4177"].includes(window.location.port);
  const configuredOrigin = import.meta.env.VITE_MAIN_APP_ORIGIN as
    string | undefined;
  return (
    configuredOrigin ||
    (isLocalAdminDev
      ? `${window.location.protocol}//${window.location.hostname}:18573`
      : window.location.origin));
})();

export const redirectToLogin = () => {
  // 保留当前管理页面路径与查询参数，登录后可回到原具体页面
  const currentAdminPath = `${window.location.pathname}${window.location.search}`;
  const adminTarget = `${window.location.origin}${currentAdminPath}`;
  const loginUrl = new URL("/login", mainAppOrigin);

  loginUrl.searchParams.set("redirect", adminTarget);
  loginUrl.searchParams.set("reason", "expired");
  window.location.replace(loginUrl.href);
};

const authClient = createAuthClient({
  cookiePrefix: import.meta.env.VITE_HISPEED_COOKIE_PREFIX,
  onExpired: redirectToLogin,
  networkErrorMessage: "无法连接 HiSpeed 管理服务",
});

import { resolveFrontendEnvironment } from "@hidata/frontend-sdk/environment";
const environment = resolveFrontendEnvironment(
  import.meta.env,
  import.meta.env.MODE,
);
export const adminFetch: typeof authClient.fetch = async (url, init) => {
  if (environment.mockEnabled) {
    const { mockFinanceFetch } =
      await import("../features/finance/mocks/finance-mock");
    return mockFinanceFetch(String(url), init);
  }
  return authClient.fetch(url, init);
};
