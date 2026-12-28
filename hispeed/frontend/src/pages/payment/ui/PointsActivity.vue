<template>
  <section
    class="wallet-card wallet-history points-activity"
    :aria-busy="loading"
  >
    <header>
      <div>
        <h2>
          {{ kind === "consumption" ? "每一笔创作消耗" : "积分账户流水" }}
        </h2>
        <p class="wallet-muted">
          {{
            kind === "consumption"
              ? "查看任务编号、最终扣费与处理状态。累计消耗不受分页或搜索影响。"
              : "记录充值、任务预扣、差额返还等每一次余额变化。预扣不等于最终消耗。"
          }}
        </p>
      </div>
      <button class="wallet-text-button" :disabled="loading" @click="load">
        刷新记录 ↻
      </button>
    </header>
    <form
      v-if="kind === 'consumption'"
      class="points-search"
      @submit.prevent="search"
    >
      <input
        v-model="searchInput"
        aria-label="搜索消耗记录"
        placeholder="搜索任务名称、任务编号或模型"
        maxlength="100"
      />
      <button class="wallet-secondary" :disabled="loading">搜索</button>
    </form>
    <div v-if="error" class="wallet-alert" role="alert">
      {{ modelDisplayText(error) }} <button @click="load">重试</button>
    </div>
    <p v-else-if="loading" class="wallet-empty" role="status">
      正在加载积分记录…
    </p>
    <div v-else-if="items.length" class="wallet-table-scroll">
      <table v-if="kind === 'consumption'">
        <thead>
          <tr>
            <th>任务 / 编号</th>
            <th>模型</th>
            <th>实际消耗</th>
            <th>状态</th>
            <th>时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in tasks" :key="item.number">
            <td data-label="任务 / 编号">
              <strong class="points-task-title">{{ item.title }}</strong
              ><small>{{ item.number }}</small>
            </td>
            <td data-label="模型">{{
              isVisibleBillingModel(item.model_name) ? modelDisplayLabel(item.model_name) : "其他模型"
            }}</td>
            <td data-label="实际消耗">
              <strong>{{ item.costLabel }}</strong>
              <small v-if="item.quoteLabel">{{ item.quoteLabel }}</small>
            </td>
            <td data-label="状态">
              <span
                class="wallet-badge"
                :class="{ paid: item.status === 'success' }"
                >{{ item.statusLabel }}</span
              >
            </td>
            <td data-label="时间">{{ dateLabel(item.created_at) }}</td>
          </tr>
        </tbody>
      </table>
      <table v-else>
        <thead>
          <tr>
            <th>类型 / 流水号</th>
            <th>积分变动</th>
            <th>变动后可用余额</th>
            <th>说明</th>
            <th>时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in transactions" :key="item.transaction_no">
            <td data-label="类型 / 流水号">
              <strong>{{ transactionLabel(item) }}</strong
              ><small>{{ item.transaction_no }}</small>
            </td>
            <td data-label="积分变动">
              <strong :class="{ 'points-positive': item.change_amount > 0 }"
                >{{ item.change_amount > 0 ? "+" : ""
                }}{{ item.change_amount.toLocaleString("zh-CN") }}</strong
              >
            </td>
            <td data-label="变动后可用余额">
              {{ item.balance_after.toLocaleString("zh-CN") }}
            </td>
            <td data-label="说明">
              <span class="points-task-title">{{
                modelDisplayText(item.description || "积分账户变动")
              }}</span
              ><small v-if="taskNumber(item.metadata)">{{
                taskNumber(item.metadata)
              }}</small>
              <small v-if="item.metadata?.payment_no"
                >支付：{{ item.metadata.payment_no }}</small
              >
              <small v-if="item.metadata?.third_party_trade_no"
                >渠道交易：{{ item.metadata.third_party_trade_no }}</small
              >
            </td>
            <td data-label="时间">{{ dateLabel(item.created_at) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="wallet-empty">
      {{
        keyword
          ? "没有找到匹配的消耗记录，试试其他关键词。"
          : kind === "consumption"
            ? "还没有创作消耗，完成创作后可以在这里查看每笔扣费。"
            : "暂无积分流水，充值和创作后的余额变化会显示在这里。"
      }}
    </p>
    <footer v-if="!error" class="points-pagination">
      <span
        >共 {{ total }} 条 · 第 {{ page }} /
        {{ Math.max(1, Math.ceil(total / pageSize)) }} 页</span
      >
      <div>
        <button :disabled="loading || page <= 1" @click="page--">上一页</button
        ><button
          :disabled="loading || page * pageSize >= total"
          @click="page++"
        >
          下一页
        </button>
      </div>
    </footer>
  </section>
</template>
<script setup lang="ts">
import {
  modelDisplayLabel,
  modelDisplayText,
} from "@hidata/frontend-sdk/model-display";

import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { dateLabel, paymentRequest } from "../payment-api";
import { isVisibleBillingModel } from "../../developers/model-access";
import {
  displayTask,
  taskNumber,
  transactionLabel,
  type Task,
  type Transaction,
} from "./points-display";

const props = defineProps<{ kind: "consumption" | "transactions" }>();
const items = ref<(Task | Transaction)[]>([]);
const tasks = computed(() => (items.value as Task[]).map(displayTask));
const transactions = computed(() => items.value as Transaction[]);
const page = ref(1),
  total = ref(0),
  loading = ref(false),
  error = ref(""),
  searchInput = ref(""),
  keyword = ref("");
const pageSize = 20;
let request = 0;
async function load() {
  const id = ++request;
  loading.value = true;
  error.value = "";
  items.value = [];
  total.value = 0;
  try {
    const path =
      props.kind === "consumption"
        ? "points/consumption"
        : "point-transactions";
    const query = new URLSearchParams({
      offset: String((page.value - 1) * pageSize),
      limit: String(pageSize),
      keyword: keyword.value,
    });
    const data = await paymentRequest<{
      items: (Task | Transaction)[];
      total: number;
    }>(`/api/billing/${path}?${query}`);
    if (id !== request) return;
    items.value = data.items;
    total.value = data.total;
  } catch (e) {
    if (id === request)
      error.value = e instanceof Error ? e.message : "加载失败，请重试";
  } finally {
    if (id === request) loading.value = false;
  }
}
function search() {
  keyword.value = searchInput.value.trim();
  if (page.value !== 1) page.value = 1;
  else void load();
}
watch(page, load);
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
