import type { RouteRecordRaw } from "vue-router";
import "./console.css";

// The dedicated host is reserved until DNS and HTTPS have been configured.
export const dedicatedHiSpeedHost =
  typeof window !== "undefined" &&
  window.location.hostname === import.meta.env.VITE_HISPEED_HOST;
export const hiSpeedBase = dedicatedHiSpeedHost ? "" : "/hispeed";
export function isHiSpeedPath(path: string) {
  return dedicatedHiSpeedHost || /^\/(?:hispeed|developers)(?:\/|$)/.test(path);
}
export function syncHiSpeedAppearance(path: string) {
  if (typeof document !== "undefined")
    document.documentElement.classList.toggle(
      "hispeed-page",
      isHiSpeedPath(path),
    );
}
if (typeof window !== "undefined")
  syncHiSpeedAppearance(window.location.pathname);

export function developerRoutes(): RouteRecordRaw[] {
  // This workspace consumes the external HiSpeed API. It does not host its console.
  if (import.meta.env.VITE_HISPEED_ENABLED !== "true") return [];
  return [
    {
      path: hiSpeedBase || "/",
      component: () => import("./DeveloperConsole.vue"),
      meta: { requiresAuth: true, title: "HiSpeed", hispeed: true },
      beforeEnter: async (to) => {
        const home = () => {
          if (dedicatedHiSpeedHost) {
            window.location.replace(new URL("/home", import.meta.env.VITE_MAIN_APP_URL || window.location.origin).href);
            return false;
          }
          return "/home";
        };
        try {
          const result = await fetch("/api/developers/entitlement", {
            credentials: "include",
          });
          if (result.status === 401)
            return { path: "/login", query: { redirect: to.fullPath } };
          return result.ok ? true : home();
        } catch {
          return home();
        }
      },
      children: [
        { path: "", redirect: { name: "developer-dashboard" } },
        {
          path: "dashboard",
          name: "developer-dashboard",
          component: () => import("./DeveloperDashboard.vue"),
          meta: { title: "仪表板" },
        },
        {
          path: "models",
          name: "developer-models",
          component: () => import("./DeveloperModels.vue"),
          meta: { title: "探索模型" },
        },
        {
          path: "models/:modelId",
          name: "developer-model",
          component: () => import("./DeveloperPlayground.vue"),
          meta: { title: "模型试用" },
        },
        {
          path: "accesskey",
          name: "developer-keys",
          component: () => import("./DeveloperKeys.vue"),
          meta: { title: "API 密钥" },
        },
        {
          path: "history/:taskId?",
          name: "developer-history",
          component: () => import("./DeveloperHistory.vue"),
          meta: { title: "请求历史" },
        },
        {
          path: "docs",
          name: "developer-docs",
          component: () => import("./DeveloperDocs.vue"),
          meta: { title: "接入指南" },
        },
        {
          path: "webhooks",
          name: "developer-webhooks",
          component: () => import("./DeveloperWebhook.vue"),
          meta: { title: "Webhook" },
        },
        {
          path: "billing",
          name: "developer-billing",
          component: () => import("./DeveloperBilling.vue"),
          meta: { title: "积分与用量" },
        },
      ],
    },
    {
      path: "/developers/:pathMatch(.*)*",
      redirect: (to) => {
        const tail = to.path
          .replace(/^\/developers\/?/, "")
          .replace(/^\/+/, "");
        const path = tail.replace(/^keys(?:\/|$)/, "accesskey") || "dashboard";
        return {
          path: `${hiSpeedBase}/${path}`,
          query: to.query,
          hash: to.hash,
        };
      },
    },
  ];
}
