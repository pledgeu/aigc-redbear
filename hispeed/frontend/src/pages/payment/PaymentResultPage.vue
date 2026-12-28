<template>
  <main class="wallet-page" :data-theme="theme">
    <nav class="wallet-nav">
      <RouterLink to="/payment">返回充值中心</RouterLink>
    </nav>
    <section class="wallet-card payment-result">
      <div
        class="wallet-status-icon"
        :class="{ success: result?.settlement_status === 'credited' }"
      >
        {{ result?.settlement_status === "credited" ? "✓" : "◷" }}
      </div>
      <h1>
        {{
          !paymentNo
            ? "无法查询支付结果"
            : result
              ? viewState.title
              : error
                ? "暂时无法确认到账"
                : "正在确认积分到账"
        }}
      </h1>
      <p class="wallet-muted">
        {{
          result
            ? viewState.description
            : "已付款请勿重复支付，可在充值订单中查看并核实到账状态。"
        }}
      </p>
      <template v-if="result"
        ><div class="wallet-points">
          {{ result.settlement_status === "credited" ? "+" : ""
          }}{{
            (result.settlement_status === "credited"
              ? result.credited_points
              : result.grant_points
            ).toLocaleString("zh-CN")
          }}<small>积分</small>
        </div>
        <dl class="wallet-summary">
          <div>
            <dt>订单编号</dt>
            <dd class="result-order">{{ result.order_no }}</dd>
          </div>
          <div>
            <dt>支付金额</dt>
            <dd>¥ {{ money(result.amount) }}</dd>
          </div>
          <div>
            <dt>当前余额</dt>
            <dd>{{ result.balance.toLocaleString("zh-CN") }} 积分</dd>
          </div>
        </dl></template
      >
      <p v-if="error" class="wallet-alert" role="alert">{{ error }}</p>
      <RouterLink
        v-if="result?.settlement_status === 'credited'"
        to="/home"
        class="wallet-primary"
        >{{ shared ? "回到工作台创作 →" : "返回 HiSpeed 控制台 →" }}</RouterLink
      ><button
        v-else-if="result?.settlement_status !== 'refunded' && paymentNo"
        class="wallet-primary"
        :disabled="loading || !paymentNo"
        @click="refresh"
      >
        {{ loading ? "正在核实支付…" : "重新核实到账状态" }}</button
      ><RouterLink to="/payment?tab=orders" class="wallet-text-button"
        >查看充值记录</RouterLink
      >
    </section>
  </main>
</template>
<script setup lang="ts">
import { useHomeTheme } from "@/shared/lib/use-home-theme";
const theme = useHomeTheme();
const shared = import.meta.env.VITE_HISPEED_HIDATA_AUTH === "true";
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";
import { paymentStatus, money, type Settlement } from "./payment-api";
import { paymentViewState } from "./payment-state";
const route = useRoute();
// Return parameters only locate a user-owned payment; they never prove payment.
const paymentNo = computed(() => {
  const raw = route.query.out_trade_no;
  return typeof raw === "string" && /^PY[A-Za-z0-9]{1,62}$/.test(raw)
    ? raw
    : "";
});
const result = ref<Settlement | null>(null);
const viewState = computed(() => paymentViewState(result.value));
const error = ref("");
const loading = ref(false);
let timer: ReturnType<typeof setTimeout> | undefined;
let active = true;
let count = 0;
let request = 0;
async function refresh() {
  if (!paymentNo.value || loading.value) return;
  const id = ++request;
  clearTimeout(timer);
  loading.value = true;
  error.value = "";
  try {
    const data = await paymentStatus(paymentNo.value, true);
    if (!active || id !== request) return;
    result.value = data;
  } catch (e) {
    if (!active || id !== request) return;
    error.value =
      e instanceof Error ? e.message : "暂时无法核实交易，请稍后重试";
  } finally {
    if (id === request) loading.value = false;
  }
  if (active && id === request && count++ < 12 && !viewState.value.terminal)
    timer = setTimeout(refresh, 10000);
}
watch(
  paymentNo,
  () => {
    request++;
    clearTimeout(timer);
    result.value = null;
    loading.value = false;
    count = 0;
    error.value = paymentNo.value
      ? ""
      : "未找到支付编号，请到充值记录中查看到账状态。";
    void refresh();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  active = false;
  clearTimeout(timer);
});
</script>
<style src="./payment-page.css"></style>
<style src="./payment-theme.css"></style>
<style scoped>
.payment-result {
  max-width: 520px;
  margin: 60px auto;
  padding: 40px;
}
.payment-result h1 {
  font-size: 26px;
  margin: 0 0 12px;
}
.result-order {
  font-size: 11px;
  overflow-wrap: anywhere;
  max-width: 260px;
}
.payment-result > .wallet-text-button {
  display: block;
  text-align: center;
  text-decoration: none;
  margin-top: 15px;
}
@media (max-width: 480px) {
  .payment-result {
    margin: 30px auto;
    padding: 24px;
  }
  .result-order {
    max-width: 170px;
  }
}
</style>
