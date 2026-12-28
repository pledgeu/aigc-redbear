import { workspaceUrl } from "@hidata/frontend-sdk/workspace-navigation";
import { defineComponent } from "vue";
import {
  getActiveLogger,
  logRouteTransition,
} from "@hidata/frontend-sdk/logger";
import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
} from "vue-router";

import {
  clearRouteLoading,
  hideRouteLoading,
} from "@/shared/lib/route-loading";
import { integrationDemoEnabled } from "@/shared/config/runtime";
import { ensureAuthSession } from "@/shared/api/auth";

const Canvas = () => import("@/pages/canvas/CanvasPage.vue");
const Integration = () => import("@/pages/integration/IntegrationPage.vue");
const ExternalRedirect = defineComponent(() => () => null);

// The separate Canvas origin has no cached identity after signing in on the
// main site. Restore the shared cookie session before the editor captures its
// user-scoped draft key and decides whether to load a saved cloud canvas.
const restoreCanvasSession = async () => {
  void Canvas().catch(() => undefined)
  await ensureAuthSession({ verify: true }).catch(() => null);
  return true;
};

const redirectToCommon = (route: RouteLocationNormalized) => {
  window.location.assign(workspaceUrl(route.fullPath));
  return false;
};

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", redirect: "/canvas" },
    { path: "/canvas", component: Canvas, beforeEnter: restoreCanvasSession },
    { path: "/canvas/new", component: Canvas, beforeEnter: restoreCanvasSession },
    {
      path: "/integration",
      component: Integration,
      beforeEnter: () => (integrationDemoEnabled ? true : "/canvas"),
    },
    {
      path: "/canvas/:canvasId",
      component: Canvas,
      beforeEnter: restoreCanvasSession,
    },
    {
      path: "/canvas/:pathMatch(.*)*",
      redirect: "/canvas",
    },
    {
      path: "/:pathMatch(.*)*",
      component: ExternalRedirect,
      beforeEnter: redirectToCommon,
    },
  ],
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

export default router;
