const localPorts = { common: 5173, canvas: 5174, admin: 5177 };
type Workspace = keyof typeof localPorts;
type WorkspaceEnv = Partial<ImportMetaEnv>;
type Site = Pick<Location, "hostname" | "protocol" | "port" | "origin">;

export function workspaceOrigin(
  app: Workspace,
  env: WorkspaceEnv = import.meta.env,
  site: Site = window.location,
): string {
  const configured = {
    common: env.VITE_COMMON_APP_URL || env.VITE_MAIN_APP_URL || env.VITE_MAIN_APP_ORIGIN,
    canvas: env.VITE_CANVAS_APP_URL,
    admin: env.VITE_ADMIN_APP_URL,
  }[app]?.trim();
  if (configured) return new URL(configured).origin;
  if (env.DEV && ["localhost", "127.0.0.1"].includes(site.hostname)) {
    const port = Number(site.port);
    const offset = port >= 5273 && port <= 5277 ? 100 : 0;
    return `${site.protocol}//${site.hostname}:${localPorts[app] + offset}`;
  }
  return site.origin;
}

export function workspaceUrl(
  path: string,
  env: WorkspaceEnv = import.meta.env,
  site: Site = window.location,
): string {
  if (!path.startsWith("/") || path.startsWith("//") || /[\\\u0000-\u001f]/.test(path))
    throw new Error("无效的工作区地址");
  const app = /^\/canvas(?:[/?#]|$)/.test(path) ? "canvas" : "common";
  return new URL(path, workspaceOrigin(app, env, site)).href;
}
