import {
  getActiveLogger,
  logRouteTransition,
} from "@hidata/frontend-sdk/logger";
import { createRouter, createWebHistory } from "vue-router";

const viewLoaders = {
  pricing: () => import("../pages/pricing/PricingPage.vue"),
  providerBalances: () => import("../pages/provider-balances/ProviderBalancesPage.vue"),
  providerUsage: () => import("../pages/provider-usage/ProviderUsagePage.vue"),
  dashboard: () => import("../pages/dashboard/DashboardPage.vue"),
  users: () => import("../views/UserManage.vue"),
  content: () => import("../views/ContentManage.vue"),
  aiModels: () => import("../pages/models/ModelsPage.vue"),
  aiProviders: () => import("../views/AiProviders.vue"),
  aiCalls: () => import("../views/AiCalls.vue"),
  points: () => import("../views/PointsManage.vue"),
  systemConfig: () => import("../views/SystemConfig.vue"),
  systemLogs: () => import("../views/AdminLogs.vue"),
  operations: () => import("../views/OperationLogs.vue"),
  operationsCenter: () => import("../pages/operations/OperationsPage.vue"),
};

const routes = [
  { path: "/ai/open-platform", redirect: "/ai/providers" },
  { path: "/users/internal-staff", component: () => import("../views/InternalStaff.vue"), meta: { title: "内部员工" } },
  { path: "/", redirect: "/dashboard" },

  // 运营概览
  {
    path: "/dashboard",
    name: "dashboard",
    component: viewLoaders.dashboard,
    meta: { title: "运营概览" },
  },

  // 用户管理
  {
    path: "/users",
    name: "users",
    component: viewLoaders.users,
    meta: { title: "用户管理" },
  },

  {
    path: "/content/showcase",
    name: "showcase-review",
    component: () => import("../features/showcase/ui/ShowcaseReviewPanel.vue"),
    meta: { title: "作品审核" },
  },

  // 内容管理
  {
    path: "/content/:type",
    name: "content",
    component: viewLoaders.content,
    meta: { title: "内容管理" },
  },

  // AI 服务
  {
    path: "/ai/models",
    name: "ai-models",
    component: viewLoaders.aiModels,
    meta: { title: "模型管理" },
  },
  {
    path: "/ai/providers",
    name: "ai-providers",
    component: viewLoaders.aiProviders,
    meta: { title: "服务商管理" },
  },
  {
    path: "/ai/calls",
    name: "ai-calls",
    component: viewLoaders.aiCalls,
    meta: { title: "调用记录" },
  },

  {
    path: "/biz/pricing",
    component: viewLoaders.pricing,
    meta: { title: "模型定价" },
  },
  {
    path: "/biz/provider-usage",
    component: viewLoaders.providerUsage,
    meta: { title: "服务商消耗与成本" },
  },
  {
    path: "/biz/provider-balances",
    component: viewLoaders.providerBalances,
    meta: { title: "供应商余额看板" },
  },
  {
    path: "/biz/operations-center",
    name: "operations-center",
    component: viewLoaders.operationsCenter,
    meta: { title: "运营中心" },
  },

  // 商业
  {
    path: "/biz/points",
    name: "biz-points",
    component: viewLoaders.points,
    meta: { title: "积分管理" },
  },

  // 系统
  {
    path: "/system/config",
    name: "system-config",
    component: viewLoaders.systemConfig,
    meta: { title: "系统配置" },
  },
  {
    path: "/system/logs",
    name: "system-logs",
    component: viewLoaders.systemLogs,
    meta: { title: "系统日志" },
  },
  {
    path: "/system/operations",
    name: "system-operations",
    component: viewLoaders.operations,
    meta: { title: "操作记录" },
  },

  // 兜底
  { path: "/:pathMatch(.*)*", redirect: "/dashboard" },
];

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
  scrollBehavior: () => ({ top: 0 }),
});

router.afterEach((to) => {
  document.title = to.meta.title
    ? `${String(to.meta.title)} · 管理后台`
    : "管理后台";
});

router.afterEach((to, from) => {
  logRouteTransition(getActiveLogger(), to, from);
});

// 首屏稳定后在后台预取其余管理页面的小型代码块，避免第一次点击导航时
// 再等待组件脚本下载与解析。失败会由真正导航时的动态导入正常重试。
if (typeof window !== "undefined") {
  window.addEventListener(
    "load",
    () => {
      window.setTimeout(() => {
        void Promise.allSettled(
          Object.values(viewLoaders).map((load) => load()),
        );
      }, 200);
    },
    { once: true },
  );
}

export default router;
