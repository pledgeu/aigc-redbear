import { developerRoutes, syncHiSpeedAppearance } from "@/pages/developers/routes";
import { paymentsEnabled } from "@hidata/frontend-sdk/environment";
import { defineComponent } from "vue";
import { workspaceDestination } from "@/features/channel/api/channel-api";
import { workspaceOrigin, workspaceUrl } from "@hidata/frontend-sdk/workspace-navigation";
import { isAdminRedirectTarget } from "@/features/auth/model/auth-redirect";
import {
  getActiveLogger,
  logRouteTransition,
} from "@hidata/frontend-sdk/logger";
import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
} from "vue-router";

import { ensureAuthSession, setAuthExpiredHandler } from "@/shared/api/auth";
import {
  guestPreviewEnabled,
  integrationDemoEnabled,
  mockEnabled,
} from "@/shared/config/runtime";
import {
  clearRouteLoading,
  hideRouteLoading,
  showRouteLoading,
} from "@/shared/lib/route-loading";

const Landing = () => import("@/pages/landing/LandingPage.vue");
const Login = () => import("@/pages/login/LoginPage.vue");
const Home = () => import("@/pages/home/HomePage.vue");
const Projects = () => import("@/pages/projects/ProjectsPage.vue");
const Quantity = () => import("@/pages/quantity/QuantityPage.vue");
const Payment = () => import("@/pages/payment/PaymentPage.vue");
const PaymentResult = () => import("@/pages/payment/PaymentResultPage.vue");
const Integration = () => import("@/pages/integration/IntegrationPage.vue");
const ShowcaseDetail = () => import("@/pages/showcase/ShowcaseDetailPage.vue");
const ShowcaseReplay = () => import("@/pages/showcase/ShowcaseReplayPage.vue");
const ExternalRedirect = defineComponent(() => () => null);

const redirectToWorkspace = (route: RouteLocationNormalized) => {
  window.location.assign(workspaceUrl(route.fullPath));
  return false;
};

const waitForLoadingPaint = () =>
  new Promise<void>((resolve) => {
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => resolve());
    });
  });

const authenticatedWorkspaceRedirect = (value: unknown) => {
  const target = typeof value === "string" ? value.trim() : "";
  if (
    !target ||
    /^\/(?:[?#]|$)/.test(target) ||
    /^\/login(?:[/?#]|$)/.test(target) ||
    target.startsWith("//")
  )
    return "/home";
  return target.startsWith("/") ? target : "/home";
};

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior: (to, _from, savedPosition) => {
    if (savedPosition) return savedPosition;
    if (to.name === "developer-docs" && ["#quickstart", "#publish", "#protocol", "#compat", "#direct-upload", "#setup", "#generate", "#webhook"].includes(to.hash)) return { el: to.hash };
    return { left: 0, top: 0 };
  },
  routes: [
    { path: "/", component: Home },
    { path: "/official", component: Landing },
    {
      path: "/models",
      name: "public-models",
      component: () => import("@/pages/models/PublicModelsPage.vue"),
    },
    { path: "/login/:referralCode", component: Login },
    { path: "/login", component: Login },
    ...developerRoutes(),
    {
      path: "/settings/sessions",
      component: () => import("@/pages/security/SessionsPage.vue"),
      meta: { requiresAuth: true },
    },
    {
      path: "/group",
      component: () => import("@/pages/group/GroupPage.vue"),
      meta: { requiresAuth: true },
    },
    {
      path: "/channel",
      component: () => import("@/pages/channel/ChannelPage.vue"),
      meta: { requiresAuth: true },
    },
    {
      path: "/project-review",
      component: () => import("@/pages/project-review/ProjectReviewPage.vue"),
      meta: { requiresAuth: true },
    },
    {
      path: "/home",
      component: Home,
      meta: { requiresAuth: true, fastWorkspaceTransition: true },
    },
    {
      path: "/projects",
      component: Projects,
      meta: { requiresAuth: true, fastWorkspaceTransition: true },
    },
    {
      path: "/showcase/publish",
      component: () => import("@/pages/showcase/ShowcasePublishPage.vue"),
      meta: { requiresAuth: true },
    },
    {
      path: "/showcase/:publicId",
      component: ShowcaseDetail,
      meta: { requiresAuth: true, fastWorkspaceTransition: true },
    },
    {
      path: "/showcase/:publicId/replay",
      component: ShowcaseReplay,
      meta: { requiresAuth: true, fastWorkspaceTransition: true },
    },
    {
      path: "/quantity",
      component: Quantity,
      meta: { requiresAuth: true },
    },
    {
      path: "/payment",
      component: Payment,
      meta: { requiresAuth: true },
    },
    {
      path: "/payment/result",
      component: PaymentResult,
      meta: { requiresAuth: false },
    },
    {
      path: "/coupons",
      component: () => import("@/pages/coupons/CouponsPage.vue"),
      meta: { requiresAuth: true },
    },
    {
      path: "/integration",
      component: Integration,
      beforeEnter: () => (integrationDemoEnabled ? true : "/home"),
      meta: { requiresAuth: false },
    },
    {
      path: "/canvas/:pathMatch(.*)*",
      component: ExternalRedirect,
      beforeEnter: redirectToWorkspace,
      meta: { requiresAuth: true },
    },
    { path: "/:pathMatch(.*)*", redirect: "/home" },
  ],
});

router.afterEach(to => syncHiSpeedAppearance(to.path));

router.beforeEach(async (to, from) => {
  if (paymentsEnabled && !mockEnabled && to.path === "/coupons")
    return { path: "/payment", query: { tab: "recharge" }, replace: true };
  if (!paymentsEnabled && (
    to.path === "/payment/result" || to.path === "/coupons" ||
    (to.path === "/payment" && !["transactions", "consumption"].includes(String(to.query.tab)))
  )) return { path: "/payment", query: { tab: "consumption" }, replace: true };
  if (to.path === "/") {
    clearRouteLoading();
    return true;
  }

  if (from.matched.length === 0 || to.fullPath !== from.fullPath) {
    showRouteLoading();
    await waitForLoadingPaint();
  }

  if (to.path === "/login" || to.path.startsWith("/login/")) {
    if (guestPreviewEnabled) return true;
    try {
      await ensureAuthSession({ silent: true });
      const target = typeof to.query.redirect === "string" ? to.query.redirect : "";
      const adminOrigin = workspaceOrigin("admin");
      if (isAdminRedirectTarget(target, adminOrigin)) {
        window.location.replace(new URL(target, window.location.origin).href);
        return false;
      }
      return await workspaceDestination(authenticatedWorkspaceRedirect(to.query.redirect));
    } catch {
      return true;
    }
  }

  if (!to.meta.requiresAuth || guestPreviewEnabled) return true;

  try {
    await ensureAuthSession();
    if (to.path === "/home" && await workspaceDestination("/home") === "/group") return "/group";
    return true;
  } catch {
    return {
      path: "/login",
      query: { redirect: to.fullPath, reason: "expired" },
    };
  }
});

router.afterEach(() => {
  hideRouteLoading();
});

router.afterEach((to, from) => {
  logRouteTransition(getActiveLogger(), to, from);
});

router.onError(() => {
  clearRouteLoading();
});

setAuthExpiredHandler((redirect) => {
  if (
    window.location.pathname === "/login" ||
    window.location.pathname.startsWith("/login/") ||
    router.currentRoute.value.path === "/login" ||
    redirect.startsWith("/login")
  )
    return;
  void router.replace({
    path: "/login",
    query: {
      redirect: authenticatedWorkspaceRedirect(redirect),
      reason: "expired",
    },
  });
});

export default router;
