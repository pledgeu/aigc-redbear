<template>
  <section class="points-overview" aria-label="积分概览" :aria-busy="loading">
    <div>
      <span>可用积分</span><strong>{{ number(summary?.balance) }}</strong
      ><small>可用于新的创作</small>
    </div>
    <div>
      <span>累计消耗积分</span
      ><strong>{{ number(summary?.total_consumed) }}</strong
      ><small>含已核账的中断对话费用</small>
    </div>
    <div>
      <span>冻结积分</span><strong>{{ number(summary?.frozen_balance) }}</strong
      ><small>任务预留，按实际消耗结算</small>
    </div>
    <button class="wallet-text-button" :disabled="loading" @click="load">
      {{ loading ? "更新中…" : "刷新积分 ↻" }}
    </button>
    <p v-if="error" class="wallet-alert" role="alert">
      {{ error }} <button @click="load">重试</button>
    </p>
  </section>
</template>
<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { paymentRequest } from "@/entities/payment/payment-api";
const summary = ref<{
  balance: number;
  frozen_balance: number;
  total_consumed: number;
} | null>(null);
const loading = ref(false),
  error = ref("");
const number = (value?: number) =>
  value === undefined ? "—" : value.toLocaleString("zh-CN");
let request = 0;
async function load() {
  const id = ++request;
  loading.value = true;
  error.value = "";
  try {
    const data = await paymentRequest<NonNullable<typeof summary.value>>(
      "/api/billing/points/overview",
    );
    if (id === request) summary.value = data;
  } catch (e) {
    if (id === request) {
      summary.value = null;
      error.value = e instanceof Error ? e.message : "积分概览加载失败";
    }
  } finally {
    if (id === request) loading.value = false;
  }
}
onMounted(() => {
  void load();
  window.addEventListener("hidata:points-updated", load);
  window.addEventListener("focus", load);
});
onBeforeUnmount(() => {
  request++;
  window.removeEventListener("hidata:points-updated", load);
  window.removeEventListener("focus", load);
});
</script>
