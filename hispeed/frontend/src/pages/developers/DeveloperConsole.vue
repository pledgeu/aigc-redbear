<template>
  <div class="dev-console" data-ws-theme="dark">
    <div v-if="!preferences.bannerHidden" class="dev-announcement">
      <RouterLink :to="go('developer-docs')">
        <span
          >多模态开放平台 · 图片、视频、音频模型一站式 API 接入</span
        >
        <span aria-hidden="true">→</span>
      </RouterLink>
      <button
        type="button"
        aria-label="关闭公告"
        @click="preferences.bannerHidden = true"
      >
        <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <circle
            cx="10"
            cy="10"
            r="8"
            stroke="currentColor"
            stroke-width="1.4"
          />
          <path
            d="M7.2 7.2l5.6 5.6M12.8 7.2l-5.6 5.6"
            stroke="currentColor"
            stroke-width="1.4"
            stroke-linecap="round"
          />
        </svg>
      </button>
    </div>

    <header class="dev-shell">
      <div class="dev-brandbar-wrap">
        <div class="dev-brandbar">
          <div class="dev-brand-cluster">
            <RouterLink
              :to="go('developer-dashboard')"
              class="dev-ws-logo"
              aria-label="控制台首页"
            >
              <span class="dev-ws-wordmark">控制台</span>
            </RouterLink>

            <nav class="dev-top-links" aria-label="产品导航">
              <RouterLink :to="go('developer-models')">探索</RouterLink>
              <RouterLink :to="go('developer-billing')">定价</RouterLink>
              <RouterLink :to="go('developer-docs')">文档</RouterLink>
              <details class="dev-menu">
                <summary>资源 <ArrowDown /></summary>
                <div class="dev-dropdown-panel dev-mega-menu">
                  <div class="dev-mega-col">
                    <div class="dev-mega-group">
                      <span class="dev-mega-title">产品</span>
                      <RouterLink :to="go('developer-generator-image')">
                        <strong>图片生成器</strong>
                        <small>用 AI 创建与编辑高质量图片</small>
                      </RouterLink>
                      <RouterLink :to="go('developer-generator-video')">
                        <strong>视频生成器</strong>
                        <small>文生视频、图生视频与首尾帧</small>
                      </RouterLink>
                      <RouterLink :to="go('developer-generator-audio')">
                        <strong>音频生成器</strong>
                        <small>语音合成与音乐音频创作</small>
                      </RouterLink>
                      <RouterLink to="/home">
                        <strong>HiSpeed 控制台</strong>
                        <small>返回开放平台仪表板</small>
                      </RouterLink>
                    </div>
                    <div class="dev-mega-group">
                      <span class="dev-mega-title">支持</span>
                      <RouterLink :to="go('developer-billing')">
                        <strong>账单与积分</strong>
                        <small>查看余额、消费统计与充值</small>
                      </RouterLink>
                      <RouterLink :to="go('developer-history')">
                        <strong>请求历史</strong>
                        <small>按任务 ID 追踪状态与复用参数</small>
                      </RouterLink>
                    </div>
                  </div>
                  <div class="dev-mega-col">
                    <div class="dev-mega-group">
                      <span class="dev-mega-title">开发者</span>
                      <RouterLink :to="go('developer-docs')">
                        <strong>API 文档</strong>
                        <small>REST 接口参考与快速接入指南</small>
                      </RouterLink>
                      <RouterLink
                        :to="{ ...go('developer-docs'), hash: '#protocol' }"
                      >
                        <strong>媒体 API 接入</strong>
                        <small>图片、视频与音频的统一 API</small>
                      </RouterLink>
                      <RouterLink :to="go('developer-keys')">
                        <strong>API 密钥</strong>
                        <small>按应用隔离签发、轮换与撤销密钥</small>
                      </RouterLink>
                      <RouterLink :to="go('developer-webhooks')">
                        <strong>Webhook 回调</strong>
                        <small>任务终态签名推送与失败重试</small>
                      </RouterLink>
                      <a
                        href="/api/open/v1/openapi.json"
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        <strong>OpenAPI 协议 ↗</strong>
                        <small>查看完整机器可读接口定义</small>
                      </a>
                    </div>
                  </div>
                </div>
              </details>
            </nav>
          </div>

          <div class="dev-header-controls">
            <form
              class="dev-global-search"
              role="search"
              @submit.prevent="searchModels"
            >
              <Search />
              <input
                ref="searchInput"
                v-model="search"
                type="search"
                aria-label="搜索模型"
                placeholder="搜索"
              />
              <kbd>⌘K</kbd>
            </form>

            <LanguageSwitcher />

            <div class="dev-wallet-pill">
              <RouterLink
                :to="go('developer-billing')"
                class="dev-balance"
                aria-label="查看账户积分"
              >
                <Lightning />
                <span>{{ points(wallet.data.value?.balance) }} 积分</span>
              </RouterLink>
              <RouterLink
                to="/payment?tab=recharge"
                class="dev-recharge-plus"
                aria-label="充值积分"
                title="充值积分"
              >
                <Plus />
              </RouterLink>
            </div>

            <details class="dev-menu dev-account-menu" @toggle="refreshLimits">
              <summary class="dev-avatar-trigger" aria-label="账户与空间菜单">
                <span class="dev-avatar-square">{{ userInitial }}</span>
                <span class="dev-tier-badge">{{
                  entitlement.data.value?.name || "等级"
                }}</span>
              </summary>
              <div
                class="dev-dropdown-panel dev-dropdown-right dev-ws-account-menu"
              >
                <div class="dev-account-header">
                  <div class="dev-account-title-row">
                    <strong>{{ userName }}</strong>
                    <span class="dev-tier-inline">{{
                      entitlement.data.value?.name || "读取中"
                    }}</span>
                  </div>
                  <small>{{ userAccount }}</small>
                  <p v-if="entitlement.data.value && !entitlement.error.value" class="dev-caption">
                    <template v-if="entitlement.data.value.custom_limits">
                      当前使用单独设置的额度<br />
                    </template>
                    账号并发 {{ entitlement.data.value.account_concurrency }} ·
                    应用并发 {{ entitlement.data.value.application_concurrency
                    }}<br />
                    每应用每分钟
                    {{ entitlement.data.value.submissions_per_minute }} 次提交
                  </p>
                  <p v-if="entitlement.error.value" class="dev-error">
                    额度读取失败
                    <button @click="entitlement.refresh">重试</button>
                  </p>
                  <div class="dev-account-balance">
                    {{ points(wallet.data.value?.balance) }} 积分 可用
                  </div>
                </div>
                <div class="dev-dropdown-divider"></div>
                <RouterLink to="/settings/sessions" class="dev-account-link">
                  <User />
                  <span>登录设备与会话</span>
                </RouterLink>
                <RouterLink
                  :to="go('developer-billing')"
                  class="dev-account-link"
                >
                  <CreditCard />
                  <span>账单</span>
                </RouterLink>
                <RouterLink :to="go('developer-keys')" class="dev-account-link">
                  <Key />
                  <span>API 密钥</span>
                </RouterLink>
                <RouterLink
                  :to="go('developer-history')"
                  class="dev-account-link"
                >
                  <Clock />
                  <span>请求历史</span>
                </RouterLink>
                <RouterLink
                  :to="go('developer-keys', {}, { createApp: '1' })"
                  class="dev-account-link"
                >
                  <Plus />
                  <span>创建应用</span>
                </RouterLink>
                <div class="dev-dropdown-divider"></div>
                <a v-if="hiDataAuth" :href="mainOrigin + '/home'" class="dev-account-link">
                  返回主站首页
                </a>
                <a v-else-if="adminUrl" :href="adminUrl" class="dev-account-link">
                  HiSpeed 管理后台 ↗
                </a>
                <button
                  class="dev-account-link danger"
                  type="button"
                  :disabled="loggingOut"
                  @click="logout"
                >
                  {{ loggingOut ? "正在退出…" : "退出登录" }}
                </button>
                <p v-if="logoutFailed" class="dev-error" role="alert">
                  退出失败，请重试
                </p>
              </div>
            </details>
          </div>
        </div>
      </div>

      <div class="dev-navrow-wrap">
        <div class="dev-navrow">
          <nav aria-label="开发者平台导航">
            <RouterLink
              :to="go('developer-dashboard')"
              :class="{ current: route.name === 'developer-dashboard' }"
            >
              仪表板
            </RouterLink>
            <RouterLink
              :to="go('developer-models')"
              :class="{
                current:
                  route.name === 'developer-models' ||
                  route.name === 'developer-model',
              }"
            >
              探索
            </RouterLink>
            <RouterLink
              :to="go('developer-history')"
              :class="{ current: route.name === 'developer-history' }"
            >
              历史
            </RouterLink>
            <RouterLink
              :to="go('developer-generator-image')"
              :class="{
                current: String(route.name).startsWith('developer-generator-'),
              }"
              >AI 生成器 <span class="dev-badge">热门</span></RouterLink
            >

            <RouterLink
              :to="go('developer-keys')"
              :class="{ current: route.name === 'developer-keys' }"
            >
              API 密钥
            </RouterLink>
            <RouterLink
              :to="go('developer-billing')"
              :class="{ current: route.name === 'developer-billing' }"
            >
              账单
            </RouterLink>
            <RouterLink
              :to="go('developer-docs')"
              :class="{ current: route.name === 'developer-docs' }"
            >
              接入指南
            </RouterLink>
            <details
              class="dev-menu dev-subnav-menu"
              :class="{ current: route.name === 'developer-webhooks' }"
            >
              <summary>设置 <ArrowDown /></summary>
              <div class="dev-dropdown-panel dev-rich-menu">
                <RouterLink :to="go('developer-keys')">
                  <strong>API 密钥</strong>
                  <small>管理您的 API 密钥和访问令牌</small>
                </RouterLink>
                <RouterLink :to="go('developer-billing')">
                  <strong>用量与账单</strong>
                  <small>查看您的用量统计、积分和充值设置</small>
                </RouterLink>
                <RouterLink :to="go('developer-webhooks')">
                  <strong>Webhook 回调</strong>
                  <small>配置任务完成事件通知与签名密钥</small>
                </RouterLink>
                <RouterLink to="/settings/sessions">
                  <strong>登录设备与会话</strong>
                  <small>管理您的个人账号与安全会话</small>
                </RouterLink>
                <div class="dev-dropdown-divider"></div>
              </div>
            </details>
          </nav>

          <details class="dev-menu dev-workspace-menu">
            <summary
              class="dev-workspace-trigger"
              aria-label="切换工作空间应用"
            >
              <span class="dev-workspace-name">{{
                active?.name ||
                (applications.loading.value ? "正在加载…" : "默认空间")
              }}</span>
              <span class="dev-workspace-tag">个人</span>
              <ArrowDown />
            </summary>
            <div
              class="dev-dropdown-panel dev-dropdown-right dev-workspace-panel"
            >
              <div class="dev-workspace-panel-title">工作空间应用</div>
              <button
                v-for="app in apps"
                :key="app.id"
                type="button"
                class="dev-workspace-option"
                :class="{ active: active?.id === app.id }"
                @click="chooseWorkspace(app.id, $event)"
              >
                <span class="dev-workspace-option-name">{{ app.name }}</span>
                <Check v-if="active?.id === app.id" />
              </button>
              <p v-if="!apps.length" class="dev-workspace-empty">
                {{
                  applications.loading.value
                    ? "正在加载应用…"
                    : "暂无已创建应用"
                }}
              </p>
              <div class="dev-dropdown-divider"></div>
              <RouterLink
                :to="go('developer-keys', {}, { createApp: '1' })"
                class="dev-account-link"
              >
                <Plus />
                <span>新建应用</span>
              </RouterLink>
            </div>
          </details>
        </div>
      </div>
    </header>

    <main class="dev-main">
      <p v-if="applications.error.value" class="dev-alert" role="alert">
        {{ applications.error.value }}
        <button type="button" @click="applications.refresh">
          重试加载应用
        </button>
      </p>
      <p
        v-else-if="!applications.loading.value && selectionError"
        class="dev-alert"
        role="alert"
      >
        {{ selectionError }} 请从右上工作空间切换，或前往
        <RouterLink :to="go('developer-keys')">API 密钥</RouterLink>。
      </p>
      <p v-if="preferenceError" class="dev-alert" role="status">
        {{ preferenceError }}
      </p>
      <RouterView />
    </main>

    <footer class="dev-footer">
      <div class="dev-footer-inner">
        <div class="dev-footer-top">
          <RouterLink :to="go('developer-dashboard')" class="dev-footer-brand">
            <span>控制台</span>
          </RouterLink>
          <RouterLink
            class="dev-service-status"
            :to="{ ...go('developer-docs'), hash: '#protocol' }"
          >
            API 接入与排错
          </RouterLink>
        </div>

        <div class="dev-footer-grid">
          <div class="dev-footer-col">
            <h3>产品</h3>
            <RouterLink :to="go('developer-dashboard')">仪表板</RouterLink>
            <RouterLink :to="go('developer-models')">探索模型</RouterLink>
            <RouterLink :to="go('developer-generator-image')"
              >图片生成器</RouterLink
            >
            <RouterLink :to="go('developer-generator-video')"
              >视频生成器</RouterLink
            >
            <RouterLink :to="go('developer-generator-audio')"
              >音频生成器</RouterLink
            >
          </div>
          <div class="dev-footer-col">
            <h3>开发者</h3>
            <RouterLink :to="go('developer-docs')">API 接入指南</RouterLink>
            <RouterLink :to="{ ...go('developer-docs'), hash: '#protocol' }"
              >媒体 API 接入</RouterLink
            >
            <RouterLink
              :to="{ ...go('developer-docs'), hash: '#direct-upload' }"
              >文件直传协议</RouterLink
            >
            <RouterLink :to="{ ...go('developer-docs'), hash: '#setup' }"
              >Python / Node.js SDK</RouterLink
            >
            <a
              href="/api/open/v1/openapi.json"
              target="_blank"
              rel="noopener noreferrer"
              >OpenAPI JSON ↗</a
            >
          </div>
          <div class="dev-footer-col">
            <h3>工作台</h3>
            <RouterLink :to="go('developer-keys')">API 密钥管理</RouterLink>
            <RouterLink :to="go('developer-history')">请求历史记录</RouterLink>
            <RouterLink :to="go('developer-webhooks')">Webhook 回调</RouterLink>
            <RouterLink :to="go('developer-billing')">账单与用量</RouterLink>
            <RouterLink to="/payment?tab=recharge">积分充值</RouterLink>
          </div>
          <div class="dev-footer-col">
            <h3>{{ hiDataAuth ? "主站" : "HiSpeed" }}</h3>
            <template v-if="hiDataAuth">
              <a :href="mainOrigin + '/home'">创作工作台首页</a>
              <a :href="mainOrigin + '/projects'">我的项目</a>
            </template>
            <template v-else>
              <RouterLink to="/hispeed/dashboard">控制台首页</RouterLink>
              <a v-if="adminUrl" :href="adminUrl">管理后台 ↗</a>
              <a href="/legal/terms.html">用户协议</a>
              <a href="/legal/privacy.html">隐私政策</a>
            </template>
            <RouterLink to="/settings/sessions">登录设备与会话</RouterLink>
          </div>
        </div>

        <div class="dev-footer-bottom">
        </div>
      </div>
    </footer>

    <button
      type="button"
      class="dev-help-toggle"
      :aria-expanded="helpOpen"
      aria-controls="developer-help"
      aria-label="打开接入帮助"
      @click="helpOpen = !helpOpen"
    >
      <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path
          d="M20 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 20.5l1.4-4.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5Z"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </button>

    <aside
      v-if="helpOpen"
      id="developer-help"
      class="dev-help-panel"
      aria-label="接入帮助"
    >
      <div class="dev-panel-heading">
        <h2>需要帮助？</h2>
        <button
          type="button"
          class="dev-icon-button"
          aria-label="关闭帮助"
          @click="helpOpen = false"
        >
          <Close />
        </button>
      </div>
      <p>快速查阅 SDK 接入文档、API 密钥配置和回调验签说明。</p>
      <RouterLink :to="go('developer-docs')" @click="helpOpen = false"
        ><span>SDK 与 API 接入指南</span> <Right
      /></RouterLink>
      <RouterLink :to="go('developer-keys')" @click="helpOpen = false"
        ><span>管理应用与 API 密钥</span> <Right
      /></RouterLink>
      <RouterLink :to="go('developer-webhooks')" @click="helpOpen = false"
        ><span>检查 Webhook 回调投递</span> <Right
      /></RouterLink>
    </aside>
  </div>
</template>

<script setup lang="ts">
import { computed, provide, ref, watch, onMounted, onBeforeUnmount } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  Right,
  Close,
  ArrowDown,
  Plus,
  Lightning,
  Search,
  User,
  CreditCard,
  Key,
  Clock,
  Check,
} from "@element-plus/icons-vue";
import LanguageSwitcher from "@hidata/frontend-sdk/language-switcher";
import { logoutAuthSession, getCachedUser } from "@/shared/api/auth";
import { managementUrl } from "@/shared/config/admin";
import { points } from "./api";
import { createWorkspace, workspaceKey } from "./workspace";
import "./console.css";

const route = useRoute();
const mainOrigin = import.meta.env.VITE_MAIN_APP_URL || window.location.origin;
const hiDataAuth = import.meta.env.VITE_HISPEED_HIDATA_AUTH === "true";
const previousTitle = document.title;
watch(
  () => route.meta.title,
  (title) => {
    const name = typeof title === "string" && title !== "HiSpeed" ? `HiSpeed · ${title}` : "HiSpeed";
    document.title = name;
  },
  { immediate: true },
);

const workspace = createWorkspace();
provide(workspaceKey, workspace);
const {
  active,
  apps,
  wallet,
  entitlement,
  go,
  applications,
  selectApp,
  preferences,
  preferenceError,
  selectionError,
} = workspace;

const router = useRouter();
const search = ref("");
const searchInput = ref<HTMLInputElement>();
const helpOpen = ref(false);
const loggingOut = ref(false);
const logoutFailed = ref(false);

function refreshLimits(event: Event) {
  // Admin changes are effective on the next submission even in an already-open tab.
  if ((event.currentTarget as HTMLDetailsElement).open && !entitlement.loading.value)
    entitlement.refresh();
}

async function logout() {
  if (loggingOut.value) return;
  loggingOut.value = true;
  logoutFailed.value = false;
  try {
    await logoutAuthSession();
    window.location.replace("/login");
  } catch {
    logoutFailed.value = true;
  } finally {
    loggingOut.value = false;
  }
}

const cachedUser = computed(() => getCachedUser());
const adminUrl = computed(() => {
  if (hiDataAuth || !["admin", "super_admin"].includes(cachedUser.value?.role || "")) return "";
  return new URL("ai/open-platform", managementUrl(window.location.origin)).href;
});
const userName = computed(
  () => cachedUser.value?.username || cachedUser.value?.account || "开发者",
);
const userAccount = computed(
  () => cachedUser.value?.account || active.value?.name || "HiSpeed 工作空间",
);
const userInitial = computed(() =>
  (userName.value.trim()[0] || "H").toLowerCase(),
);

watch(
  () => route.query.q,
  (value) => {
    search.value = typeof value === "string" ? value : "";
  },
  { immediate: true },
);

function searchModels() {
  router.push(go("developer-models", {}, { q: search.value.trim() }));
}

function chooseWorkspace(id: string, event: MouseEvent) {
  void selectApp(id);
  const details = (event.currentTarget as HTMLElement | null)?.closest(
    "details",
  );
  if (details) details.open = false;
}

function shortcut(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    searchInput.value?.focus();
  }
  if (event.key === "Escape") {
    helpOpen.value = false;
    document
      .querySelectorAll<HTMLDetailsElement>(
        ".dev-console details.dev-menu[open]",
      )
      .forEach((item) => (item.open = false));
  }
}

function closeMenus(event: MouseEvent) {
  document
    .querySelectorAll<HTMLDetailsElement>(".dev-console details.dev-menu[open]")
    .forEach((item) => {
      if (
        !item.contains(event.target as Node) ||
        (event.target as Element).closest("a")
      )
        item.open = false;
    });
}

onMounted(() => {
  window.addEventListener("keydown", shortcut);
  document.addEventListener("click", closeMenus);
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", shortcut);
  document.removeEventListener("click", closeMenus);
  if (document.title.startsWith("HiSpeed")) document.title = previousTitle;
});
</script>

<style scoped>
.dev-ws-account-menu {
  max-height: calc(100dvh - 160px);
  overflow-y: auto;
}
.dev-ws-account-menu button.dev-account-link {
  width: 100%;
  padding: 8px 10px;
  text-align: left;
  font-size: 13px;
  border: 0;
  border-radius: 4px;
  background: transparent;
}
.dev-ws-account-menu button.dev-account-link:hover {
  background: var(--ws-control-bg);
}
</style>
