import { createRouter, createWebHistory } from "vue-router";
import { developerRoutes, syncHiSpeedAppearance } from "./pages/developers/routes";
import { ensureAuthSession, setAuthExpiredHandler } from "./shared/api/auth";
const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", redirect: "/hispeed/dashboard" },
    { path: "/home", redirect: "/hispeed/dashboard" },
    {
      path: "/login",
      component: () => import("./pages/login/HiDataLogin.vue"),
    },
    { path: "/register", redirect: to => ({ path: "/login", query: { ...to.query, mode: "register" } }) },
    { path: "/unavailable", component: () => import("./Unavailable.vue") },
    { path: "/payment", component: () => import("./pages/payment/PaymentPage.vue"), meta: { requiresAuth: true } },
    { path: "/payment/result", component: () => import("./pages/payment/PaymentResultPage.vue") },
    { path: "/settings/sessions", component: () => import("./pages/security/SessionsPage.vue"), meta: { requiresAuth: true } },
    ...developerRoutes(),
    { path: "/:pathMatch(.*)*", redirect: "/hispeed/dashboard" },
  ],
  scrollBehavior: (_to, _from, saved) => saved || { top: 0 },
});
router.beforeEach(async to => {
  syncHiSpeedAppearance(to.path);
  if (!to.meta.requiresAuth) return true;
  try { await ensureAuthSession({ verify: true, silent: true }); return true; }
  catch { return { path: "/login", query: { redirect: to.fullPath } }; }
});
setAuthExpiredHandler(redirect => { void router.replace({ path: "/login", query: { redirect } }); });
export default router;
