import { workspaceOrigin } from "@hidata/frontend-sdk/workspace-navigation";
import { resolveFrontendEnvironment } from "@hidata/frontend-sdk/environment";
import { createAdminSession } from "./adminSession";

const environment = resolveFrontendEnvironment(import.meta.env, import.meta.env.MODE);
export const adminMock = import.meta.env.DEV && environment.mockEnabled;
export const localAdminLogin = !adminMock && import.meta.env.VITE_ADMIN_LOCAL_LOGIN === "true";

export function mainAppOrigin() {
  return workspaceOrigin("common");
}

let showLocalLogin: (() => void) | undefined;
export function setAdminLoginHandler(handler: () => void) {
  showLocalLogin = handler;
}

export function redirectToLogin() {
  if (localAdminLogin) {
    // Keep the deep link, query and fragment on this host.
    showLocalLogin?.();
    return;
  }
  const loginUrl = new URL("/login", mainAppOrigin());
  loginUrl.searchParams.set("redirect", window.location.href);
  loginUrl.searchParams.set("reason", "expired");
  window.location.replace(loginUrl.href);
}

const session = createAdminSession(redirectToLogin);
export const loginAdmin = session.login;
export const logoutAdmin = session.logout;

export const adminFetch: typeof session.request = async (url, init) => {
  if (adminMock) {
    const { mockFinanceFetch } = await import("../features/finance/mocks/finance-mock");
    return mockFinanceFetch(String(url), init);
  }
  return session.request(url, init);
};
