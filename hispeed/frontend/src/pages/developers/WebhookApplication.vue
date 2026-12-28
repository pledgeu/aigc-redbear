<template>
  <section class="dev-card dev-panel dev-gap-bottom">
    <div class="dev-panel-heading">
      <h2>回调配置</h2>
      <span
        v-if="config"
        class="dev-status"
        :data-state="config.enabled ? 'succeeded' : 'cancelled'"
        >{{
          config.enabled ? "已启用" : config.url ? "已暂停" : "未配置"
        }}</span
      >
    </div>
    <p v-if="loading" class="dev-empty">正在读取配置…</p>
    <p v-else-if="error" class="dev-alert" role="alert">
      {{ error }} <button @click="refresh">重试</button>
    </p>
    <form
      v-else-if="config"
      class="dev-form dev-hook-form"
      @submit.prevent="save"
    >
      <label
        >回调地址<input
          v-model.trim="url"
          type="url"
          required
          placeholder="https://example.com/hidata/events"
          spellcheck="false"
          :disabled="busy"
      /></label>
      <label
        >投递状态<select v-model="enabled" :disabled="busy">
          <option :value="true">启用</option>
          <option :value="false">暂停</option>
        </select></label
      >
      <p class="dev-caption">
        地址变更仅对新受理的任务生效，已受理任务仍会向原地址发送通知。接收端需提供可从公网访问的
        HTTPS 地址，使用默认的 443
        端口。暂停将取消待投递事件，已发出的请求仍可能到达。
      </p>
      <div class="dev-actions">
        <button class="dev-action primary" :disabled="busy || !url">
          保存配置
        </button>
        <button
          v-if="config.url"
          type="button"
          class="dev-action"
          :disabled="busy"
          @click="askRotate"
        >
          轮换签名密钥
        </button>
        <span v-if="config.updated_at" class="dev-caption"
          >版本 {{ config.version }} · {{ dateTime(config.updated_at) }}</span
        >
      </div>
    </form>
    <div v-if="confirmRotate" class="dev-confirm" role="alert">
      <strong>轮换此应用的签名密钥？</strong>
      <p>新受理的任务使用新密钥。接收端需保留旧密钥，直至旧任务的投递结束。</p>
      <div class="dev-actions">
        <button
          class="dev-action"
          :disabled="busy"
          @click="confirmRotate = false"
        >
          取消</button
        ><button class="dev-action" :disabled="busy" @click="rotate">
          确认轮换
        </button>
      </div>
    </div>
    <div v-if="secret" class="dev-reveal" role="status">
      <strong>保存 Webhook 签名密钥</strong>
      <p>此密钥只显示一次。请保存到接收服务的密钥配置中。</p>
      <input
        readonly
        aria-label="一次性 Webhook 签名密钥"
        :value="secret"
        @focus="($event.target as HTMLInputElement).select()"
      />
      <div class="dev-actions">
        <button class="dev-action" @click="copySecret">复制</button
        ><button class="dev-action" @click="secret = ''">已保存，关闭</button>
      </div>
    </div>
    <p
      v-if="feedback"
      :class="failure ? 'dev-alert' : 'dev-caption'"
      :role="failure ? 'alert' : 'status'"
    >
      {{ feedback }}
    </p>
  </section>
  <section class="dev-card dev-panel">
    <div class="dev-panel-heading">
      <h2>投递记录</h2>
      <button
        class="dev-action"
        :disabled="listLoading || busy"
        @click="refreshList"
      >
        刷新记录
      </button>
    </div>
    <p class="dev-caption">
      重投只重新发送同一个终态事件。模型仅执行原任务，积分按该任务结算一次。
    </p>
    <p v-if="listLoading" class="dev-empty">正在读取投递记录…</p>
    <p v-else-if="listError" class="dev-alert" role="alert">
      {{ listError }} <button @click="refreshList">重试</button>
    </p>
    <div v-else-if="deliveries?.items.length" class="dev-scroll">
      <table class="dev-table">
        <thead>
          <tr>
            <th>事件与任务</th>
            <th>投递状态</th>
            <th>尝试次数</th>
            <th>最近响应</th>
            <th>时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in deliveries.items" :key="item.event_id">
            <td>
              <strong>{{ item.event_type }}</strong
              ><small>事件 {{ item.event_id }}</small
              ><RouterLink
                :to="go('developer-history', { taskId: item.task_id })"
                >{{ item.task_id }}</RouterLink
              >
            </td>
            <td>
              <span
                class="dev-status"
                :data-state="
                  item.status === 'delivered' ? 'succeeded' : item.status
                "
                >{{ deliveryLabels[item.status] }}</span
              >
            </td>
            <td>
              {{ item.attempts }}<small>配置 v{{ item.config_version }}</small>
            </td>
            <td>
              {{ item.http_status ? "HTTP " + item.http_status : "—"
              }}<small v-if="item.last_error">{{
                displayMessage(item.last_error, "投递失败")
              }}</small>
            </td>
            <td>
              {{ dateTime(item.created_at)
              }}<small v-if="item.next_attempt_at"
                >下次 {{ dateTime(item.next_attempt_at) }}</small
              ><small v-if="item.delivered_at"
                >送达 {{ dateTime(item.delivered_at) }}</small
              >
            </td>
            <td>
              <button
                v-if="item.status === 'failed'"
                class="dev-link"
                :disabled="busy || !config?.enabled"
                @click="retry(item.event_id)"
              >
                重新投递</button
              ><span v-else>—</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="dev-empty">当前应用暂无投递记录。</p>
    <p
      v-if="retryFeedback"
      :class="retryFailed ? 'dev-alert' : 'dev-caption'"
      :role="retryFailed ? 'alert' : 'status'"
    >
      {{ retryFeedback }}
    </p>
    <div v-if="deliveries && deliveries.total > limit" class="dev-pager">
      <button :disabled="page === 1" @click="page--">上一页</button
      ><span>第 {{ page }} 页，共 {{ deliveries.total }} 条</span
      ><button :disabled="page * limit >= deliveries.total" @click="page++">
        下一页
      </button>
    </div>
  </section>
</template>
<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from "vue";
import {
  api,
  dateTime,
  displayMessage,
  humanError,
  type Delivery,
  type WebhookChange,
} from "./api";
import { useResource, useWorkspace } from "./workspace";
const props = defineProps<{ app: string }>();
const { go } = useWorkspace();
const {
  data: config,
  loading,
  error,
  refresh,
} = useResource(() => () => api.webhook(props.app));
const page = ref(1),
  limit = 20;
const {
  data: deliveries,
  loading: listLoading,
  error: listError,
  refresh: refreshList,
} = useResource(() => {
  const offset = (page.value - 1) * limit;
  return () => api.deliveries(props.app, offset, limit);
});
const deliveryLabels: Record<Delivery["status"], string> = {
  pending: "待投递",
  delivering: "投递中",
  retrying: "等待重试",
  delivered: "已送达",
  failed: "失败",
  cancelled: "已取消",
};
const url = ref(""),
  enabled = ref(false),
  busy = ref(false),
  feedback = ref(""),
  failure = ref(false),
  confirmRotate = ref(false),
  secret = ref(""),
  retryFeedback = ref(""),
  retryFailed = ref(false);
let current = true;
onBeforeUnmount(() => {
  current = false;
  secret.value = "";
});
watch(config, (value) => {
  if (value) {
    url.value = value.url || "";
    enabled.value = value.url ? value.enabled : true;
  }
});
function askRotate() {
  secret.value = "";
  feedback.value = "";
  confirmRotate.value = true;
}
async function change(fn: () => Promise<WebhookChange>, message: string) {
  if (busy.value) return;
  busy.value = true;
  confirmRotate.value = false;
  secret.value = "";
  feedback.value = "";
  failure.value = false;
  try {
    const result = await fn();
    if (!current) return;
    secret.value = result.secret || "";
    feedback.value = message;
    refresh();
    refreshList();
  } catch (e) {
    if (current) {
      failure.value = true;
      feedback.value = humanError(e);
    }
  } finally {
    if (current) busy.value = false;
  }
}
function save() {
  if (!url.value.toLowerCase().startsWith("https://")) {
    feedback.value = "请填写使用 HTTPS 的公网回调地址。";
    failure.value = true;
    return;
  }
  return change(
    () => api.setWebhook(props.app, { url: url.value, enabled: enabled.value }),
    "回调配置已保存。",
  );
}
function rotate() {
  return change(() => api.rotateWebhook(props.app), "签名密钥已轮换。");
}
async function copySecret() {
  try {
    await navigator.clipboard.writeText(secret.value);
    if (current) feedback.value = "签名密钥已复制。";
  } catch {
    if (current) feedback.value = "请选中签名密钥并手动复制。";
  }
}
async function retry(id: string) {
  if (busy.value) return;
  busy.value = true;
  retryFeedback.value = "";
  retryFailed.value = false;
  try {
    await api.retryDelivery(props.app, id);
    if (current) {
      retryFeedback.value = "已将此事件加入投递队列。";
      refreshList();
    }
  } catch (e) {
    if (current) {
      retryFailed.value = true;
      retryFeedback.value = humanError(e);
      refreshList();
    }
  } finally {
    if (current) busy.value = false;
  }
}
</script>
