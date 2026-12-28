<template>
  <header class="unified-nav" :data-theme="displayTheme" @click="accountOpen = false">
    <nav class="unified-nav__links" aria-label="主导航">
      <a :class="{ 'is-active': active === 'home' }" :href="url('/home')"
        ><House /><span>首页</span></a
      >
      <a
        :class="{ 'is-active': active === 'projects' }"
        :href="url('/projects')"
        ><Folder /><span>项目</span></a
      >
      <a :href="url('/home#skills')"><MagicStick /><span>技能</span></a>
      <i aria-hidden="true"></i>
      <a :class="{ 'is-active': active === 'canvas' }" :href="newCanvasUrl"
        ><Brush /><span>万能画布</span></a
      >
      <a v-if="user && showHiSpeed" :href="url('/hispeed/dashboard')"><Connection /><span>HiSpeed</span></a>
    </nav>
    <button
      class="unified-nav__mobile-toggle"
      type="button"
      aria-label="打开工作区导航"
      :aria-expanded="mobileOpen"
      aria-controls="unified-mobile-nav"
      @click.stop="mobileOpen = !mobileOpen"
    >
      ☰
    </button>
    <div class="unified-nav__account">
      <button
        v-if="themeSwitchEnabled"
        class="unified-nav__icon"
        type="button"
        :aria-label="theme === 'dark' ? '切换为浅色' : '切换为深色'"
        @click="toggleTheme"
      >
        <Sunny v-if="theme === 'dark'" /><Moon v-else />
      </button>
      <template v-if="user">
        <a
          class="unified-nav__icon unified-nav__optional"
          :href="url('/payment?tab=transactions')"
          aria-label="积分流水"
          ><Present
        /></a>
        <WorkspaceNotificationBell :user-id="user.id" :notices="notices" :theme="displayTheme"
          @action="openNotification" />
        <div class="unified-nav__profile" @click.stop>
          <div class="unified-nav__pill">
            <a
              :href="url('/payment?tab=consumption')"
              :aria-label="
                pointBalance === null
                  ? '查看积分详情，积分加载中'
                  : `查看积分详情，剩余 ${balanceText} 积分`
              "
              :title="
                pointBalance === null ? '积分加载中' : `${balanceText} 积分`
              "
              ><Lightning />{{ shortBalanceText }}</a
            >
            <span aria-hidden="true"></span>
            <a :href="url('/payment?tab=recharge')">会员中心</a>
            <button
              type="button"
              aria-label="打开账号菜单"
              aria-haspopup="menu"
              :aria-expanded="accountOpen"
              @click="accountOpen = !accountOpen"
            >
              <User /><ArrowDown />
            </button>
          </div>
          <div
            v-if="accountOpen"
            class="unified-nav__menu"
            role="menu"
            aria-label="账号菜单"
          >
            <div class="unified-nav__summary">
              <span>{{ initial }}</span>
              <div>
                <strong>{{ user.username || user.account }}</strong
                ><small>ID: {{ user.id }}</small>
              </div>
            </div>
            <StorageQuotaCard @upgrade="openStorageMembership" />
            <a role="menuitem" :href="url('/settings/sessions')">账号设置</a>
            <a role="menuitem" :href="url('/payment?tab=recharge')">会员中心</a>
            <a role="menuitem" :href="url('/payment?tab=consumption')"
              >积分与用量</a
            >
            <button type="button" role="menuitem" @click="logout">
              退出登录
            </button>
          </div>
        </div>
      </template>
      <a v-else class="unified-nav__login" :href="loginUrl">注册 / 登录</a>
    </div>
    <nav
      v-if="mobileOpen"
      id="unified-mobile-nav"
      class="unified-nav__mobile"
      aria-label="移动端工作区导航"
    >
      <a :href="url('/home')">首页</a><a :href="url('/projects')">项目</a
      ><a :href="url('/home#skills')">技能</a
      ><a :href="newCanvasUrl">万能画布</a>
      <a v-if="user && showHiSpeed" :href="url('/hispeed/dashboard')">HiSpeed</a>
    </nav>
  </header>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import {
  ArrowDown,
  Brush,
  Connection,
  Folder,
  House,
  Lightning,
  MagicStick,
  Moon,
  Present,
  Sunny,
  User,
} from "@element-plus/icons-vue";
import { clearStoredAuthUser, createAuthClient, readStoredAuthUser } from "./auth.js";
import WorkspaceNotificationBell from "./WorkspaceNotificationBell.vue";
import StorageQuotaCard from "./StorageQuotaCard.vue";
import { accountNotices, type NoticeUser } from "./workspace-notifications";

type NavUser = NoticeUser & { account?: string; username?: string };
type Workspace = "common" | "canvas";
const props = withDefaults(defineProps<{ themeSwitchEnabled?: boolean }>(), {
  themeSwitchEnabled: true,
});
const showHiSpeed = import.meta.env.VITE_HISPEED_ENABLED === 'true'
const user = ref<NavUser | null>(readStoredUser());
const pointBalance = ref<number | null>(null);
const theme = ref(readTheme());
const displayTheme = computed(() => props.themeSwitchEnabled ? theme.value : "light");
const accountOpen = ref(false);
const mobileOpen = ref(false);
const notices = computed(() => accountNotices(user.value));
function openNotification() {
  window.location.assign(url('/home?panel=account'));
}
function openStorageMembership() {
  window.location.assign(url('/payment?tab=recharge&mode=plan_purchase'));
}
const path = window.location.pathname;
const active = computed(() =>
  path.startsWith("/canvas")
    ? "canvas"
    : path.startsWith("/projects")
      ? "projects"
      : path === "/home"
        ? "home"
        : "",
);
const initial = computed(() =>
  (user.value?.username || user.value?.account || "H")
    .slice(0, 1)
    .toUpperCase(),
);
const balanceText = computed(() =>
  pointBalance.value === null
    ? "—"
    : pointBalance.value.toLocaleString("zh-CN", { maximumFractionDigits: 2 }),
);
const shortBalanceText = computed(() =>
  pointBalance.value === null
    ? "—"
    : pointBalance.value.toLocaleString("zh-CN", {
        notation: "compact",
        maximumFractionDigits: 1,
      }),
);

function readStoredUser(): NavUser | null {
  return readStoredAuthUser<NavUser>();
}
function workspace(pathname: string): Workspace {
  if (pathname.startsWith("/canvas")) return "canvas";
  return "common";
}
function url(pathname: string): string {
  const app = workspace(pathname);
  const configured: Record<Workspace, string | undefined> = {
    common:
      import.meta.env.VITE_COMMON_APP_URL || import.meta.env.VITE_MAIN_APP_URL,
    canvas: import.meta.env.VITE_CANVAS_APP_URL,
  };
  const local = ["localhost", "127.0.0.1"].includes(window.location.hostname);
  const port = { common: 5173, canvas: 5174 }[app];
  const base =
    configured[app]?.trim() ||
    (local
      ? `${window.location.protocol}//${window.location.hostname}:${port}`
      : window.location.origin);
  return new URL(pathname, `${base.replace(/\/$/, "")}/`).href;
}
const newCanvasUrl = computed(() => url(`/canvas?new=${Date.now()}`));
const loginUrl = computed(() => {
  if (window.location.pathname === "/login") return window.location.href;
  return url(
    `/login?redirect=${encodeURIComponent(window.location.pathname + window.location.search)}`,
  );
});
const authClient = createAuthClient();
let disposed = false;
async function refreshPoints() {
  const currentId = user.value?.id;
  if (!currentId) return;
  try {
    const response = await authClient.fetch("/api/billing/points/overview");
    const payload = await response.json();
    const value = Number(payload?.data?.balance ?? payload?.balance);
    if (!disposed && user.value?.id === currentId)
      pointBalance.value = response.ok && Number.isFinite(value) ? value : null;
  } catch {
    if (!disposed && user.value?.id === currentId) pointBalance.value = null;
  }
}
async function verifyUser() {
  try {
    const response = await authClient.fetch("/api/auth/me");
    const payload = await response.json();
    const data = payload?.data?.user ?? payload?.data ?? payload;
    const next = response.ok && payload?.code === 200 && Number(data?.id) > 0
      ? ({ id: Number(data.id), account: data.account, username: data.username, needs_credentials: data.needs_credentials === true } as NavUser)
      : null;
    if (!disposed) {
      user.value = next;
      if (next) void refreshPoints();
      else pointBalance.value = null;
    }
  } catch {
    /* Keep the cached identity while a service is temporarily unavailable. */
  }
}
function readTheme(): "dark" | "light" {
  const cookie = document.cookie.split("; ").find((part) => part.startsWith("hidataai_workspace_theme="));
  const stored = cookie?.split("=")[1] || localStorage.getItem("hidataai.workspace.theme");
  return stored === "light" ? "light" : "dark";
}
function toggleTheme() {
  if (!props.themeSwitchEnabled) return;
  theme.value = theme.value === "dark" ? "light" : "dark";
  document.cookie = `hidataai_workspace_theme=${theme.value}; Path=/; SameSite=Lax; Max-Age=31536000`;
  localStorage.setItem("hidataai.workspace.theme", theme.value);
  window.dispatchEvent(new CustomEvent("hidata:theme-change", { detail: theme.value }));
}
async function logout() {
  try {
    await authClient.fetch("/api/auth/logout", { method: "POST" });
  } finally {
    clearStoredAuthUser();
    window.location.assign(url("/login"));
  }
}
function updateFromStorage(event: StorageEvent) {
  if (event.key === "user") {
    user.value = readStoredUser();
    pointBalance.value = null;
    if (user.value) void refreshPoints();
  }
  if (event.key === "hidataai.workspace.theme")
    theme.value = readTheme();
}
function syncTheme() {
  theme.value = readTheme();
}
onMounted(() => {
  void verifyUser();
  if (user.value) void refreshPoints();
  window.addEventListener("storage", updateFromStorage);
  window.addEventListener("hidata:points-updated", refreshPoints);
  window.addEventListener("hidata:theme-change", syncTheme);
});
onBeforeUnmount(() => {
  disposed = true;
  window.removeEventListener("storage", updateFromStorage);
  window.removeEventListener("hidata:points-updated", refreshPoints);
  window.removeEventListener("hidata:theme-change", syncTheme);
});
</script>

<style>
.unified-nav {
  --nav-text: #f7f7f8;
  --nav-muted: #c4c4c8;
  --nav-line: #ffffff38;
  --nav-surface: #242327f5;
  --nav-hover: #ffffff1b;
  position: fixed;
  inset: 0 0 auto;
  z-index: 1600;
  height: 72px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 20px;
  padding: 12px clamp(20px, 2.5vw, 48px);
  color: var(--nav-text);
  background: #16151aef;
  border-bottom: 1px solid var(--nav-line);
  backdrop-filter: blur(28px);
  font:
    14px Inter,
    "PingFang SC",
    system-ui,
    sans-serif;
  box-sizing: border-box;
}
.unified-nav[data-theme="light"] {
  --nav-text: #24242a;
  --nav-muted: #66666d;
  --nav-line: #00000024;
  --nav-surface: #fffffff7;
  --nav-hover: #0000000c;
  background: #fffffff0;
}
.unified-nav * {
  box-sizing: border-box;
}
.unified-nav a {
  color: inherit;
  text-decoration: none;
}
.unified-nav button {
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
  font: inherit;
}
.unified-nav svg {
  width: 16px;
  height: 16px;
  flex: none;
}
.unified-nav__links {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: clamp(14px, 1.6vw, 28px);
  min-width: 0;
}
.unified-nav__links a {
  display: flex;
  align-items: center;
  gap: 7px;
  min-height: 40px;
  white-space: nowrap;
  color: var(--nav-muted);
}
.unified-nav__links a:hover,
.unified-nav__links a.is-active {
  color: var(--nav-text);
}
.unified-nav__links a.is-active {
  font-weight: 600;
}
.unified-nav__links i {
  width: 1px;
  height: 16px;
  flex: none;
  background: var(--nav-line);
}
.unified-nav__account {
  display: flex;
  align-items: center;
  justify-self: end;
  gap: 14px;
  position: relative;
  white-space: nowrap;
}
.unified-nav__icon {
  display: grid;
  place-items: center;
  width: 24px;
  height: 32px;
  padding: 0;
}
.unified-nav__icon:hover {
  color: #b69ae7;
}
.unified-nav__pill,
.unified-nav__login {
  display: flex;
  align-items: center;
  min-height: 38px;
  border: 1px solid var(--nav-line);
  border-radius: 50px;
  background: var(--nav-hover);
}
.unified-nav__pill {
  gap: 9px;
  padding: 5px 12px;
  font-size: 13px;
}
.unified-nav__pill > a,
.unified-nav__pill > button {
  display: flex;
  align-items: center;
  gap: 4px;
  min-height: 24px;
  padding: 0;
}
.unified-nav__pill > span {
  height: 13px;
  width: 1px;
  background: var(--nav-line);
}
.unified-nav__login {
  padding: 9px 20px;
  font-weight: 600;
}
.unified-nav__profile {
  position: relative;
}
.unified-nav__menu,
.unified-nav__notice {
  position: absolute;
  right: 0;
  top: calc(100% + 12px);
  z-index: 2;
  width: min(300px, calc(100vw - 32px));
  padding: 12px;
  border: 1px solid var(--nav-line);
  border-radius: 17px;
  background: var(--nav-surface);
  box-shadow: 0 20px 60px #0003;
}
.unified-nav__menu {
  top: calc(100% + 12px);
}
.unified-nav__notice {
  text-align: center;
}
.unified-nav__summary {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px;
  border-radius: 10px;
  background: var(--nav-hover);
}
.unified-nav__summary > span {
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  flex: none;
  border-radius: 50%;
  background: linear-gradient(135deg, #597aec, #9265c5);
  color: white;
  font-size: 20px;
}
.unified-nav__summary strong,
.unified-nav__summary small {
  display: block;
  overflow: hidden;
  max-width: 190px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.unified-nav__summary small {
  margin-top: 4px;
  color: var(--nav-muted);
}
.unified-nav__menu > a,
.unified-nav__menu > button {
  display: flex;
  width: 100%;
  padding: 12px 10px;
  border-radius: 8px;
  text-align: left;
}
.unified-nav__menu > a:hover,
.unified-nav__menu > button:hover {
  background: var(--nav-hover);
}
.unified-nav__mobile-toggle {
  display: none;
}
.unified-nav__mobile {
  position: absolute;
  top: 72px;
  right: 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 190px;
  padding: 10px;
  border: 1px solid var(--nav-line);
  border-radius: 12px;
  background: var(--nav-surface);
  box-shadow: 0 20px 60px #0003;
}
.unified-nav__mobile a {
  padding: 9px 12px;
  border-radius: 6px;
}
.unified-nav__mobile a:hover {
  background: var(--nav-hover);
}
.unified-nav :is(a, button):focus-visible {
  outline: 2px solid #bba0ff;
  outline-offset: 3px;
}
@media (max-width: 1360px) {
  .unified-nav {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 16px;
  }
  .unified-nav__links {
    justify-content: flex-start;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .unified-nav__links::-webkit-scrollbar {
    display: none;
  }
}
@media (max-width: 900px) {
  .unified-nav__optional {
    display: none;
  }
}
@media (max-width: 720px) {
  .unified-nav {
    grid-template-columns: auto 1fr;
    gap: 8px;
    padding-inline: 12px;
  }
  .unified-nav__links {
    display: none;
  }
  .unified-nav__mobile-toggle {
    display: block;
    justify-self: end;
    font-size: 22px !important;
  }
  .unified-nav__account {
    gap: 8px;
  }
  .unified-nav__pill > a:nth-of-type(2),
  .unified-nav__pill > span {
    display: none;
  }
}
</style>
