import type { RouteRecordRaw } from "vue-router";
import "./console.css";

export const dedicatedHiSpeedHost = false;
export const hiSpeedBase = "/hispeed";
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
  return [
    {
      path: hiSpeedBase || "/",
      component: () => import("./DeveloperConsole.vue"),
      meta: { requiresAuth: true, title: "HiSpeed", hispeed: true },
      beforeEnter: async (to) => {
        const home = () => "/unavailable";
        try {
          const result = await fetch("/api/developers/entitlement", {
            credentials: "include",
          });
          if (result.status === 401)
            return { path: "/login", query: { redirect: to.fullPath } };
          if (result.status === 403)
            return { path: home(), query: { reason: "access" } };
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
        ...(["image", "video", "audio"] as const).map((category) => ({
          path: `${category}-generator`,
          name: `developer-generator-${category}`,
          component: () => import("./DeveloperPlayground.vue"),
          meta: {
            title: {
              image: "图片生成器",
              video: "视频生成器",
              audio: "音频生成器",
            }[category],
            generatorModality: category,
          },
        })),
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
