<template>
  <div class="dev-heading">
    <h1>账单</h1>
  </div>

  <p
    v-if="wallet.error.value || usage.error.value"
    class="dev-alert"
    role="alert"
  >
    {{ wallet.error.value || usage.error.value }}
    <button type="button" @click="refresh">重试</button>
  </p>

  <!-- Top 2-Column Summary Row (HiSpeed /top-up) -->
  <div class="dev-billing-summary">
    <section class="dev-card dev-panel dev-billing-stat">
      <span class="dev-billing-label">{{ brand }} 账户可用余额</span>
      <strong>{{ points(wallet.data.value?.balance) }} 积分</strong>
      <small
        >在途冻结
        {{ points(wallet.data.value?.frozen_balance) }} 积分</small
      >
      <p class="dev-caption">
        {{ hiDataApi
          ? "HiSpeed 网页体验、API 调用与 主站其他服务共用当前账户的积分余额。"
          : "网页体验和 API 调用均从当前 HiSpeed 账户扣费。" }}
        下方用量仅统计当前应用。
      </p>
      <button class="dev-action sm" type="button" :disabled="wallet.loading.value" @click="refresh">
        {{ wallet.loading.value ? "正在更新…" : "刷新余额" }}
      </button>
    </section>

    <section class="dev-card dev-panel dev-billing-stat">
      <span class="dev-billing-label">近 30 天用量</span>
      <strong>{{ points(usage.data.value?.charged_points) }} 积分</strong>
      <div class="dev-billing-pill-row">
        <span class="dev-billing-pill">{{ dailyAverage }} 积分</span>
        <small
          >日均消耗 · 共
          {{ points(usage.data.value?.request_count) }} 次预测</small
        >
      </div>
      <p class="dev-caption">
        按当前应用实时统计调用消耗，查看明细请前往
        <RouterLink :to="go('developer-history')">请求历史</RouterLink>。
      </p>
    </section>
  </div>

  <!-- Middle 2-Column Action Row (Recharge Tiers + Account Ledger Quick Card) -->
  <div class="dev-billing-main dev-gap">
    <section class="dev-card dev-panel">
      <h2 class="dev-gap-bottom">{{ hiDataApi ? "主站统一充值" : "HiSpeed 积分充值" }}</h2>
      <p>充值套餐、金额和到账积分以 {{ brand }} 充值中心的实际报价为准。</p>
      <RouterLink
        class="dev-action brand dev-full-btn dev-gap"
        to="/payment?tab=recharge"
      >
        前往 {{ brand }} 充值中心
      </RouterLink>
      <p class="dev-caption">
        支付核验完成后，积分记入当前 {{ brand }} 账户。返回本页时会自动更新余额，
        充值记录与扣费明细可在账户积分流水中查看。
      </p>
    </section>

    <section class="dev-card dev-panel dev-billing-side">
      <div class="dev-panel-heading compact">
        <h2>账务与对账说明</h2>
        <span class="dev-perm-pill">按应用统计</span>
      </div>
      <div class="dev-info-banner flush">
        <span aria-hidden="true">ⓘ</span>
        <span
          >提交前按实际输入报价。任务失败或取消时通常退回预扣积分。聊天中断时，按核实后的实际费用结算。</span
        >
      </div>
      <div class="dev-billing-kv">
        <div>
          <span>当前工作空间应用</span>
          <strong>{{ active?.name || "未选择" }}</strong>
        </div>
        <div>
          <span>近 30 天活跃模型</span>
          <strong
            >{{
              usage.data.value?.model_count ??
              usage.data.value?.models?.length ??
              usage.data.value?.top_models.length ??
              0
            }}
            个</strong
          >
        </div>
      </div>
      <RouterLink
        class="dev-action primary dev-full-btn"
        to="/payment?tab=transactions"
      >
        打开账户积分流水 <Right />
      </RouterLink>
    </section>
  </div>

  <!-- Bottom Ledger Table (HiSpeed underline tabs) -->
  <section class="dev-gap-lg" aria-label="按模型用量明细">
    <div class="dev-tabs-bar">
      <div class="dev-tabs flush">
        <button type="button" class="selected">按模型用量（近 30 天）</button>
        <RouterLink to="/payment?tab=transactions">充值与积分流水 ↗</RouterLink>
      </div>
      <RouterLink class="dev-action sm" :to="go('developer-history')"
        >查看请求历史</RouterLink
      >
    </div>

    <div class="dev-card dev-panel flush-table">
      <p v-if="usage.loading.value" class="dev-empty padded">用量统计加载中…</p>
      <div v-else-if="usageRows.length" class="dev-scroll">
        <table class="dev-table">
          <thead>
            <tr>
              <th>模型 ID</th>
              <th>调用次数</th>
              <th class="dev-col-right">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in usageRows" :key="m.model">
              <td>
                <RouterLink
                  v-if="visibleIds.has(m.model)"
                  class="dev-underlined-link"
                  :to="go('developer-history', {}, { model: m.model })"
                  >{{ m.model }}</RouterLink
                >
                <span v-else>其他模型</span>
              </td>
              <td class="dev-tabular">{{ points(m.request_count) }}</td>
              <td class="dev-col-right">
                <RouterLink
                  v-if="visibleIds.has(m.model)"
                  class="dev-action sm"
                  :to="go('developer-history', {}, { model: m.model })"
                  >查看调用记录</RouterLink
                >
                <span v-else>—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!usage.error.value" class="dev-empty padded">
        {{
          active
            ? "当前应用近 30 天暂无调用记录。"
            : "选择工作空间应用后即可查看用量。"
        }}
      </p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Right } from "@element-plus/icons-vue";
import { points } from "./api";
import { hiDataApi } from "./hidata-compat";
import { useWorkspace } from "./workspace";

const { wallet, usage, usageRows, visibleIds, active, go } = useWorkspace();
const brand = hiDataApi ? "主站" : "HiSpeed";

const dailyAverage = computed(() => {
  const total = usage.data.value?.charged_points;
  if (typeof total !== "number") return "—";
  return (total / 30).toFixed(1);
});

const refresh = () => {
  wallet.refresh();
  usage.refresh();
};
</script>
