<template>
  <div class="dev-heading">
    <h1>API 密钥</h1>
    <RouterLink class="dev-blue-link" :to="go('developer-docs')"
      >如何使用 API 密钥?</RouterLink
    >
  </div>

  <!-- Balance Guard Banner Card (HiSpeed accesskey top card) -->
  <section class="dev-card dev-guard-banner">
    <div class="dev-guard-left">
      <span class="dev-guard-icon" aria-hidden="true">
        <CreditCard />
      </span>
      <div>
        <strong>避免 API 调用因余额不足中断</strong>
        <p>
          当前账户可用
          {{
            points(wallet.data.value?.balance)
          }}
          积分，可随时充值积分以保障线上调用稳定运行。
        </p>
      </div>
    </div>
    <RouterLink class="dev-action primary sm" to="/payment?tab=recharge"
      >充值积分</RouterLink
    >
  </section>

  <!-- Main Full-Width Single-Column API Keys Card -->
  <section class="dev-card dev-panel flush-table dev-gap">
    <p class="dev-key-explanation">
      Key
      按应用隔离，费用计入当前账户。可单独设置累计消费上限，轮换密钥不重置已用额度。
    </p>

    <div class="dev-keys-toolbar">
      <button
        type="button"
        class="dev-action primary"
        :disabled="!active || busy"
        @click="openCreateKey"
      >
        创建 API 密钥
      </button>

      <div class="dev-keys-app-bar">
        <label v-if="apps.length" class="dev-keys-app-switch">
          <span>当前应用</span>
          <select
            :value="active?.id || ''"
            aria-label="切换工作空间应用"
            @change="selectApp(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="app in apps" :key="app.id" :value="app.id">
              {{ app.name }}
            </option>
          </select>
        </label>
        <button
          type="button"
          class="dev-action sm"
          @click="createAppModal = true"
        >
          <Plus /> 新建应用
        </button>
      </div>
    </div>

    <p
      v-if="message && !createKeyModal && !editingKey"
      class="dev-alert dev-inline-banner"
      role="alert"
    >
      {{ message }}
    </p>

    <p v-if="!active" class="dev-empty padded">
      当前暂无工作空间应用，点击右上角「新建应用」即可开始签发 API 密钥。
    </p>
    <p v-else-if="keysLoading" class="dev-empty padded">正在读取密钥…</p>
    <p v-else-if="keysError" class="dev-alert dev-inline-banner" role="alert">
      {{ keysError }}
      <button type="button" @click="refreshKeys">重试</button>
    </p>
    <div v-else-if="keys?.items.length" class="dev-scroll">
      <table class="dev-table">
        <thead>
          <tr>
            <th>名称</th>
            <th>密钥</th>
            <th>权限</th>
            <th>创建时间</th>
            <th>创建者</th>
            <th>状态</th>
            <th>总调用次数</th>
            <th>累计消费</th>
            <th>消费上限</th>
            <th>最后使用时间</th>
            <th class="dev-col-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="key in keys.items" :key="key.id">
            <td>
              <strong>{{ key.name }}</strong>
            </td>
            <td>
              <code>{{ key.prefix }}••••••••</code>
            </td>
            <td>
              <span class="dev-perm-pill">完整权限</span>
            </td>
            <td class="dev-tabular">{{ dateShort(key.created_at) }}</td>
            <td>
              <div class="dev-creator-cell">
                <span>{{ creatorName }}</span>
                <small>{{ active.name }}</small>
              </div>
            </td>
            <td>
              <span
                class="dev-status pill"
                :data-state="key.active ? 'succeeded' : 'cancelled'"
                >{{ key.active ? "已启用" : "已撤销" }}</span
              >
            </td>
            <td class="dev-tabular">{{ points(key.request_count) }}</td>
            <td class="dev-tabular dev-key-amount">
              <span>{{
                key.spent_cny !== undefined
                  ? money(key.spent_cny)
                  : points(key.charged_points) + " 积分"
              }}</span>
              <small v-if="Number(key.reserved_cny) > 0"
                >预留 {{ money(key.reserved_cny) }}</small
              >
            </td>
            <td class="dev-tabular dev-key-amount">
              <span>{{
                key.spend_limit_cny == null
                  ? "不限额"
                  : money(key.spend_limit_cny)
              }}</span>
              <small v-if="key.remaining_cny != null"
                >可用 {{ money(key.remaining_cny) }}</small
              >
            </td>
            <td class="dev-tabular">
              {{ key.last_used_at ? dateTime(key.last_used_at) : "—" }}
            </td>
            <td class="dev-col-right">
              <div v-if="key.active" class="dev-inline-ops">
                <button
                  v-if="keys.capabilities?.edit_keys"
                  type="button"
                  class="dev-op-btn"
                  :disabled="busy"
                  @click="openEditKey(key)"
                >
                  <Edit /> 编辑
                </button>
                <button
                  type="button"
                  class="dev-op-btn"
                  :disabled="busy"
                  @click="ask(key, 'rotate')"
                >
                  <Refresh /> 轮换
                </button>
                <button
                  type="button"
                  class="dev-op-btn danger"
                  :disabled="busy"
                  @click="ask(key, 'revoke')"
                >
                  <Delete /> 撤销
                </button>
              </div>
              <span v-else class="dev-muted-cell">—</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="dev-empty padded">
      当前应用还没有创建任何 API 密钥，点击上方「创建 API 密钥」立即生成。
    </p>
  </section>

  <!-- Collapsible Webhook Signing Secret Card (HiSpeed accesskey accordion) -->
  <section class="dev-card dev-accordion dev-gap">
    <button
      type="button"
      class="dev-accordion-trigger"
      :aria-expanded="webhookOpen"
      @click="webhookOpen = !webhookOpen"
    >
      <strong>Webhook 签名密钥</strong>
      <ArrowDown :class="{ 'is-rotated': webhookOpen }" />
    </button>
    <div v-if="webhookOpen" class="dev-accordion-body">
      <p class="dev-caption">
        每个 Webhook 请求都使用此签名密钥进行 HMAC-SHA256
        签名，你的服务器可据此确认请求来自 HiSpeed。
        <RouterLink
          class="dev-blue-link"
          :to="{ ...go('developer-docs'), hash: '#webhook' }"
          >如何验证 Webhook</RouterLink
        >
      </p>
      <div class="dev-webhook-secret-row">
        <input
          readonly
          aria-label="Webhook 签名密钥"
          :value="
            webhookSecret ||
            (webhookConfig?.url
              ? 'whsec_••••••••••••••••••••••••••••••'
              : '尚未配置 Webhook 回调地址')
          "
        />
        <RouterLink class="dev-action sm" :to="go('developer-webhooks')"
          >配置回调</RouterLink
        >
        <button
          v-if="webhookConfig?.url"
          type="button"
          class="dev-action sm"
          :disabled="webhookBusy"
          @click="confirmWebhookRotate = true"
        >
          <Refresh /> 轮换密钥
        </button>
        <button
          v-if="webhookSecret"
          type="button"
          class="dev-action primary sm"
          @click="copyText(webhookSecret, 'Webhook 签名密钥已复制。')"
        >
          复制密钥
        </button>
      </div>
      <p v-if="webhookFeedback" class="dev-caption" role="status">
        {{ webhookFeedback }}
      </p>
    </div>
  </section>

  <!-- Bottom Soft-Blue Info Banner -->
  <div class="dev-info-banner">
    <span aria-hidden="true">ⓘ</span>
    <span
      >如需查看每个模型与应用的调用统计与积分消耗，请前往
      <RouterLink :to="go('developer-billing')">账单与用量 ↗</RouterLink>
    </span>
  </div>

  <!-- Collapsible Quick Connection Guide -->
  <section class="dev-card dev-accordion dev-gap">
    <button
      type="button"
      class="dev-accordion-trigger"
      :aria-expanded="guideOpen"
      @click="guideOpen = !guideOpen"
    >
      <strong>快速接入配置（Base URL / 模型名）</strong>
      <ArrowDown :class="{ 'is-rotated': guideOpen }" />
    </button>
    <div v-if="guideOpen" class="dev-accordion-body">
      <ConnectionGuide compact />
    </div>
  </section>

  <!-- Modal 1: Create API Key & One-Time Secret Reveal -->
  <div
    v-if="createKeyModal || editingKey || secret"
    class="dev-modal-backdrop"
    role="dialog"
    aria-modal="true"
    aria-labelledby="create-key-title"
    @click.self="closeKeyModal"
  >
    <div class="dev-modal">
      <template v-if="secret">
        <h2 id="create-key-title">保存您的 API 密钥</h2>
        <p class="dev-modal-desc">
          出于安全原因，完整密钥仅在此处展示一次。关闭后仅可查看前缀，请立即复制并妥善保存。
        </p>
        <label class="dev-modal-field">
          <span>完整 API 密钥</span>
          <input
            readonly
            aria-label="一次性完整密钥"
            :value="secret"
            class="dev-mono-input"
            @focus="($event.target as HTMLInputElement).select()"
          />
        </label>
        <div class="dev-modal-footer">
          <button
            type="button"
            class="dev-action"
            @click="copyText(secret, '密钥已复制到剪贴板。')"
          >
            复制密钥
          </button>
          <button
            type="button"
            class="dev-action primary"
            @click="closeKeyModal"
          >
            已保存，关闭
          </button>
        </div>
      </template>

      <form v-else @submit.prevent="saveKey">
        <p v-if="message" class="dev-alert" role="alert">{{ message }}</p>
        <h2 id="create-key-title">
          {{ editingKey ? "编辑 API 密钥" : "创建 API 密钥" }}
        </h2>
        <p class="dev-modal-desc">
          {{
            editingKey
              ? "修改名称或消费上限，现有密钥值保持不变。"
              : `密钥将绑定到当前应用「${active?.name}」。`
          }}
        </p>
        <label class="dev-modal-field">
          <span>名称</span>
          <input
            v-model.trim="keyName"
            required
            maxlength="100"
            placeholder="例如 production-service"
            autofocus
          />
        </label>
        <label class="dev-key-limit-toggle">
          <input
            v-model="limitEnabled"
            type="checkbox"
            :disabled="!keys?.capabilities?.spend_limits"
          />
          <span>限制累计消费金额</span>
        </label>
        <label v-if="limitEnabled" class="dev-modal-field">
          <span>消费上限（人民币）</span>
          <input
            v-model.trim="limitAmount"
            type="number"
            min="0.01"
            max="999999999.99"
            step="0.01"
            required
            inputmode="decimal"
            placeholder="例如 100.00"
            aria-label="消费上限（人民币）"
          />
        </label>
        <p class="dev-modal-desc">
          {{
            limitEnabled
              ? "已消费金额与在途任务的预留金额合计达到上限后，将停止接受新生成任务。查询和下载不受影响。"
              : "不限额，调用费用仍受账户可用余额限制。"
          }}
        </p>
        <p v-if="editingKey" class="dev-key-usage">
          已消费 {{ money(editingKey.spent_cny) }} · 预留
          {{ money(editingKey.reserved_cny) }}
        </p>
        <div class="dev-modal-footer">
          <button type="button" class="dev-action" @click="closeKeyModal">
            取消
          </button>
          <button
            class="dev-action primary"
            :disabled="busy || !keyName || (limitEnabled && !validLimit)"
          >
            {{ busy ? "保存中…" : editingKey ? "保存修改" : "创建 API 密钥" }}
          </button>
        </div>
      </form>
    </div>
  </div>

  <!-- Modal 2: Create Application -->
  <div
    v-if="createAppModal"
    class="dev-modal-backdrop"
    role="dialog"
    aria-modal="true"
    aria-labelledby="create-app-title"
    @click.self="createAppModal = false"
  >
    <div class="dev-modal">
      <form @submit.prevent="addApp">
        <h2 id="create-app-title">新建工作空间应用</h2>
        <p class="dev-modal-desc">
          每个应用独立隔离 API 密钥、生成历史和 Webhook 回调配置。
        </p>
        <label class="dev-modal-field">
          <span>应用名称</span>
          <input
            v-model.trim="appName"
            required
            maxlength="100"
            placeholder="例如 商品素材服务"
            autofocus
          />
        </label>
        <div class="dev-modal-footer">
          <button
            type="button"
            class="dev-action"
            @click="createAppModal = false"
          >
            取消
          </button>
          <button class="dev-action primary" :disabled="busy || !appName">
            {{ busy ? "创建中…" : "创建应用" }}
          </button>
        </div>
      </form>
    </div>
  </div>

  <!-- Modal 3: Rotate / Revoke Confirmation -->
  <div
    v-if="confirmation"
    class="dev-modal-backdrop"
    role="dialog"
    aria-modal="true"
    aria-labelledby="confirm-key-title"
    @click.self="confirmation = null"
  >
    <div class="dev-modal">
      <h2 id="confirm-key-title">
        {{ confirmation.action === "rotate" ? "轮换" : "撤销" }}密钥「{{
          confirmation.key.name
        }}」？
      </h2>
      <p class="dev-modal-desc">
        {{
          confirmation.action === "rotate"
            ? "旧密钥会立即失效并生成新密钥，请同步更新服务端环境变量。"
            : "撤销后，使用此密钥的所有 API 调用将立即失效且无法恢复。"
        }}
      </p>
      <div class="dev-modal-footer">
        <button
          type="button"
          class="dev-action"
          :disabled="busy"
          @click="confirmation = null"
        >
          取消
        </button>
        <button
          type="button"
          class="dev-action primary"
          :disabled="busy"
          @click="applyChange"
        >
          确认{{ confirmation.action === "rotate" ? "轮换" : "撤销" }}
        </button>
      </div>
    </div>
  </div>

  <!-- Modal 4: Webhook Secret Rotate Confirmation -->
  <div
    v-if="confirmWebhookRotate"
    class="dev-modal-backdrop"
    role="dialog"
    aria-modal="true"
    aria-labelledby="confirm-webhook-title"
    @click.self="confirmWebhookRotate = false"
  >
    <div class="dev-modal">
      <h2 id="confirm-webhook-title">轮换 Webhook 签名密钥？</h2>
      <p class="dev-modal-desc">
        新受理的任务将使用新密钥签名；请确保接收端保留旧密钥直至在途任务投递结束。
      </p>
      <div class="dev-modal-footer">
        <button
          type="button"
          class="dev-action"
          :disabled="webhookBusy"
          @click="confirmWebhookRotate = false"
        >
          取消
        </button>
        <button
          type="button"
          class="dev-action primary"
          :disabled="webhookBusy"
          @click="rotateWebhookSecret"
        >
          确认轮换
        </button>
      </div>
    </div>
  </div>
  <div
    v-if="copyFeedback"
    class="dev-copy-feedback"
    role="status"
    aria-live="polite"
  >
    {{ copyFeedback }}
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  ArrowDown,
  CreditCard,
  Delete,
  Edit,
  Plus,
  Refresh,
} from "@element-plus/icons-vue";
import { getCachedUser } from "@/shared/api/auth";
import ConnectionGuide from "./ConnectionGuide.vue";
import { api, dateTime, humanError, points, type AppKey } from "./api";
import { useWorkspace, useResource } from "./workspace";

const route = useRoute();
const router = useRouter();
const { active, apps, applications, selectApp, wallet, go } = useWorkspace();

const creatorName = computed(
  () => getCachedUser()?.username || getCachedUser()?.account || "当前用户",
);

const appName = ref("");
const keyName = ref("");
const secret = ref("");
const message = ref("");
const copyFeedback = ref("");
let feedbackTimer: number | undefined;
const editingKey = ref<AppKey | null>(null);
const limitEnabled = ref(false);
const limitAmount = ref("100.00");
const validLimit = computed(
  () =>
    /^(?:0|[1-9]\d*)(?:\.\d{1,2})?$/.test(limitAmount.value) &&
    Number(limitAmount.value) >= 0.01 &&
    Number(limitAmount.value) <= 999999999.99,
);
const busy = ref(false);
const createKeyModal = ref(false);
const createAppModal = ref(false);
const webhookOpen = ref(false);
const guideOpen = ref(false);
const webhookSecret = ref("");
const webhookBusy = ref(false);
const webhookFeedback = ref("");
const confirmWebhookRotate = ref(false);

const confirmation = ref<{ key: AppKey; action: "rotate" | "revoke" } | null>(
  null,
);

const {
  data: keys,
  loading: keysLoading,
  error: keysError,
  refresh: refreshKeys,
} = useResource(() => {
  const id = active.value?.id;
  return id ? () => api.keys(id) : null;
});

const { data: webhookConfig, refresh: refreshWebhook } = useResource(() => {
  const id = active.value?.id;
  return id ? () => api.webhook(id) : null;
});

watch(
  () => route.query.createApp,
  (flag) => {
    if (flag === "1") {
      createAppModal.value = true;
      void router.replace({ query: { ...route.query, createApp: undefined } });
    }
  },
  { immediate: true },
);

watch(
  () => active.value?.id,
  () => {
    secret.value = "";
    webhookSecret.value = "";
    webhookFeedback.value = "";
    message.value = "";
    confirmation.value = null;
    keyName.value = "";
    closeKeyModal();
    copyFeedback.value = "";
  },
  { flush: "sync" },
);

function dateShort(date?: string | null) {
  return date ? new Date(date).toLocaleDateString("zh-CN") : "—";
}

function openCreateKey() {
  message.value = "";
  editingKey.value = null;
  limitEnabled.value = false;
  limitAmount.value = "100.00";
  secret.value = "";
  keyName.value = "";
  createKeyModal.value = true;
}

function closeKeyModal() {
  createKeyModal.value = false;
  secret.value = "";
  editingKey.value = null;
}

function money(value?: string | null) {
  return new Intl.NumberFormat("zh-CN", {
    style: "currency",
    currency: "CNY",
    minimumFractionDigits: 2,
    maximumFractionDigits: 6,
  }).format(Number(value || 0));
}

function openEditKey(key: AppKey) {
  message.value = "";
  secret.value = "";
  createKeyModal.value = false;
  keyName.value = key.name;
  limitEnabled.value = key.spend_limit_cny != null;
  limitAmount.value = key.spend_limit_cny || "100.00";
  editingKey.value = key;
}

async function saveKey() {
  if (
    limitEnabled.value &&
    (!validLimit.value || !keys.value?.capabilities?.spend_limits)
  )
    return;
  if (!editingKey.value) return issue();
  const appId = active.value?.id;
  const key = editingKey.value;
  if (!appId || busy.value || !keyName.value) return;
  busy.value = true;
  message.value = "";
  try {
    await api.editKey(appId, key.id, {
      name: keyName.value,
      spend_limit_cny: limitEnabled.value ? limitAmount.value : null,
    });
    if (active.value?.id === appId) {
      closeKeyModal();
      refreshKeys();
    }
  } catch (error) {
    if (active.value?.id === appId) message.value = humanError(error);
  } finally {
    busy.value = false;
  }
}

async function addApp() {
  if (busy.value || !appName.value) return;
  busy.value = true;
  message.value = "";
  try {
    const created = await api.createApp(appName.value);
    appName.value = "";
    createAppModal.value = false;
    applications.refresh();
    await selectApp(created.id);
  } catch (e) {
    message.value = humanError(e);
  } finally {
    busy.value = false;
  }
}

async function issue() {
  const id = active.value?.id;
  if (!id || busy.value || !keyName.value) return;
  busy.value = true;
  secret.value = "";
  message.value = "";
  confirmation.value = null;
  try {
    const result = await api.issueKey(
      id,
      keyName.value,
      keys.value?.capabilities?.spend_limits
        ? limitEnabled.value
          ? limitAmount.value
          : null
        : undefined,
    );
    if (limitEnabled.value && result.spend_limit_cny == null) {
      await api.revoke(id, result.id);
      throw new Error("服务尚未支持消费限额，密钥未启用，请刷新后重试。");
    }
    if (active.value?.id === id) {
      secret.value = result.secret;
      keyName.value = "";
      refreshKeys();
    }
  } catch (e) {
    if (active.value?.id === id) message.value = humanError(e);
    createKeyModal.value = false;
  } finally {
    busy.value = false;
  }
}

function ask(key: AppKey, action: "rotate" | "revoke") {
  secret.value = "";
  confirmation.value = { key, action };
  message.value = "";
}

async function applyChange() {
  const id = active.value?.id;
  const action = confirmation.value;
  if (!id || !action || busy.value) return;
  busy.value = true;
  message.value = "";
  try {
    if (action.action === "rotate") {
      const result = await api.rotate(id, action.key.id);
      if (active.value?.id === id) secret.value = result.secret;
    } else await api.revoke(id, action.key.id);
    if (active.value?.id === id) refreshKeys();
  } catch (e) {
    if (active.value?.id === id) message.value = humanError(e);
  } finally {
    confirmation.value = null;
    busy.value = false;
  }
}

async function rotateWebhookSecret() {
  const id = active.value?.id;
  if (!id || webhookBusy.value) return;
  webhookBusy.value = true;
  webhookFeedback.value = "";
  try {
    const result = await api.rotateWebhook(id);
    if (active.value?.id === id) {
      webhookSecret.value = result.secret || "";
      webhookFeedback.value = "签名密钥已轮换，请立即复制保存。";
      refreshWebhook();
    }
  } catch (e) {
    webhookFeedback.value = humanError(e);
  } finally {
    confirmWebhookRotate.value = false;
    webhookBusy.value = false;
  }
}

async function copyText(val: string, okMsg: string) {
  const appId = active.value?.id;
  try {
    await navigator.clipboard.writeText(val);
    if (appId !== active.value?.id) return;
    copyFeedback.value = okMsg;
    window.clearTimeout(feedbackTimer);
    feedbackTimer = window.setTimeout(() => {
      copyFeedback.value = "";
    }, 2200);
  } catch {
    message.value = "请选中文本手动复制。";
  }
}
onBeforeUnmount(() => window.clearTimeout(feedbackTimer));
</script>
