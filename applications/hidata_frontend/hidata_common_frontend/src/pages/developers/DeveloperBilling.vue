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
      <span class="dev-billing-label">当前余额</span>
      <strong>{{ points(wallet.data.value?.balance) }} 积分</strong>
      <small
        >当前账户共享可用余额 · 在途冻结
        {{ points(wallet.data.value?.frozen_balance) }} 积分</small
      >
      <p class="dev-caption">
        同一账户的所有应用、网页试用与 API
        推理共用积分余额；下方用量仅统计当前应用。
      </p>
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
      <h2 class="dev-gap-bottom">充值</h2>
      <div
        class="dev-tier-list"
        role="radiogroup"
        aria-label="选择充值额度参考"
      >
        <label
          v-for="tier in rechargeTiers"
          :key="tier.points"
          class="dev-tier-row"
          :class="{ selected: selectedTier === tier.points }"
        >
          <span class="dev-tier-left">
            <input
              v-model="selectedTier"
              type="radio"
              name="recharge-tier"
              :value="tier.points"
            />
            <strong>{{ tier.label }}</strong>
          </span>
          <small>{{ tier.desc }}</small>
        </label>
      </div>
      <RouterLink
        class="dev-action brand dev-full-btn dev-gap"
        to="/payment?tab=recharge"
      >
        前往充值（{{ selectedTierLabel }}）
      </RouterLink>
      <p class="dev-caption">
        点击后将跳转至统一收银台完成安全支付，充值即时到账并同步更新
        HiSpeed 余额。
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
      <div v-else-if="usage.data.value?.top_models.length" class="dev-scroll">
        <table class="dev-table">
          <thead>
            <tr>
              <th>模型 ID</th>
              <th>调用次数</th>
              <th class="dev-col-right">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in usage.data.value.top_models" :key="m.model">
              <td>
                <RouterLink
                  class="dev-underlined-link"
                  :to="go('developer-history', {}, { model: m.model })"
                  >{{ m.model }}</RouterLink
                >
              </td>
              <td class="dev-tabular">{{ points(m.request_count) }}</td>
              <td class="dev-col-right">
                <RouterLink
                  class="dev-action sm"
                  :to="go('developer-history', {}, { model: m.model })"
                  >查看调用记录</RouterLink
                >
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
import { computed, ref } from "vue";
import { Right } from "@element-plus/icons-vue";
import { points } from "./api";
import { useWorkspace } from "./workspace";

const { wallet, usage, active, go } = useWorkspace();

const rechargeTiers = [
  { points: 500, label: "500 积分", desc: "适合日常模型体验与联调" },
  { points: 1000, label: "1,000 积分", desc: "适合小型项目与高频测试" },
  { points: 5000, label: "5,000 积分", desc: "适合线上业务稳定调用" },
  { points: 10000, label: "10,000 积分", desc: "适合批量媒体生产任务" },
  { points: 0, label: "自定义额度", desc: "前往收银台自由选择套餐" },
];
const selectedTier = ref(1000);
const selectedTierLabel = computed(
  () =>
    rechargeTiers.find((t) => t.points === selectedTier.value)?.label ||
    "充值积分",
);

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
