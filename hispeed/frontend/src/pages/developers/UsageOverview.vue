<template>
  <section class="usage-overview" aria-label="使用情况与各模型用量">
    <div class="usage-heading">
      <h2>
        使用情况 <small>近 {{ days }} 天</small>
      </h2>
      <div class="dev-actions compact">
        <select v-model.number="days" aria-label="使用情况统计周期">
          <option :value="7">近 7 天</option>
          <option :value="30">近 30 天</option>
          <option :value="90">近 90 天</option>
        </select>
        <button
          class="dev-icon-button"
          :disabled="currentLoading"
          aria-label="刷新使用情况"
          @click="refresh"
        >
          <Refresh />
        </button>
        <RouterLink
          v-if="!billingPage"
          :to="go('developer-billing')"
          class="dev-link"
          >查看全部用量 <Right
        /></RouterLink>
      </div>
    </div>
    <p v-if="currentError" class="dev-alert" role="alert">
      {{ currentError }} <button @click="refresh">重试</button>
    </p>
    <p v-if="!active" class="dev-empty">选择工作空间后即可查看真实使用情况。</p>
    <p v-else-if="currentLoading && !report" class="dev-empty">
      正在读取使用明细…
    </p>
    <template v-else-if="report">
      <div class="usage-panels">
        <div class="dev-card usage-panel usage-chart-panel">
          <div class="dev-panel-heading compact">
            <h3>使用明细</h3>
            <div class="dev-tabs flush" role="group" aria-label="使用趋势指标">
              <button
                :class="{ selected: metric === 'charged_points' }"
                :aria-pressed="metric === 'charged_points'"
                @click="metric = 'charged_points'"
              >
                费用（积分）
              </button>
              <button
                :class="{ selected: metric === 'request_count' }"
                :aria-pressed="metric === 'request_count'"
                @click="metric = 'request_count'"
              >
                请求次数
              </button>
            </div>
          </div>
          <p class="dev-caption">
            {{ report.timezone || "Asia/Shanghai" }} ·
            按任务创建时间归集已结算用量
          </p>
          <p v-if="!report.daily" class="dev-empty">
            当前环境暂无按日统计，可通过请求历史查看明细。
          </p>
          <template v-else>
            <div class="usage-selected-day" role="status">
              <strong>{{ highlighted?.date || "全部日期" }}</strong
              ><span
                >{{
                  points(highlighted?.request_count ?? report.request_count)
                }}
                次请求</span
              ><span
                >{{
                  points(highlighted?.charged_points ?? report.charged_points)
                }}
                积分</span
              >
            </div>
            <div class="usage-chart-scroll">
              <svg
                viewBox="0 0 800 290"
                class="usage-chart"
                role="img"
                :aria-label="`近 ${days} 天${metric === 'charged_points' ? '实扣积分' : '请求次数'}趋势`"
              >
                <g
                  v-for="tick in [0, 1, 2, 3, 4]"
                  :key="tick"
                  class="usage-axis"
                >
                  <line
                    x1="52"
                    x2="786"
                    :y1="248 - tick * 54"
                    :y2="248 - tick * 54"
                  />
                  <text x="44" :y="252 - tick * 54" text-anchor="end">
                    {{ points((axisMax * tick) / 4) }}
                  </text>
                </g>
                <g
                  v-for="(day, index) in chartDays"
                  :key="day.date"
                  class="usage-day"
                  tabindex="0"
                  role="button"
                  :aria-label="`${day.date}：${day.request_count} 次请求，${day.charged_points} 积分`"
                  @mouseenter="highlightedDate = day.date"
                  @focus="highlightedDate = day.date"
                  @click="highlightedDate = day.date"
                  @keydown.enter.prevent="highlightedDate = day.date"
                >
                  <rect
                    :x="52 + index * barStep"
                    y="28"
                    :width="barStep"
                    height="220"
                    :fill="
                      highlightedDate === day.date
                        ? 'var(--ws-row-hover)'
                        : 'transparent'
                    "
                  />
                  <rect
                    v-for="segment in day.stacks.filter(
                      (item) => item.value > 0,
                    )"
                    :key="segment.model"
                    :x="52 + index * barStep + Math.max(1, barStep * 0.1)"
                    :y="248 - ((segment.start + segment.value) / axisMax) * 216"
                    :width="Math.max(1, barStep * 0.8)"
                    :height="Math.max(1, (segment.value / axisMax) * 216)"
                    :fill="segment.color"
                  >
                    <title>
                      {{ day.date }} ·
                      {{
                        segment.model === "__other__"
                          ? "其他模型"
                          : segment.model
                      }}
                      · {{ points(segment.value) }}
                      {{ metric === "charged_points" ? "积分" : "次" }}
                    </title>
                  </rect>
                  <text
                    v-if="
                      index === 0 ||
                      index === chartDays.length - 1 ||
                      index % labelStep === 0
                    "
                    :x="52 + (index + 0.5) * barStep"
                    y="273"
                    text-anchor="middle"
                    class="usage-date-label"
                  >
                    {{ day.date.slice(5).replace("-", "/") }}
                  </text>
                </g>
              </svg>
            </div>
            <p v-if="!report.request_count" class="usage-empty-caption">
              此周期没有请求记录，图表显示实际零用量。
            </p>
            <div class="usage-legend" aria-label="模型图例">
              <span
                v-for="(model, index) in chartModels"
                :key="model"
                :title="model === '__other__' ? '其他模型' : model"
                ><i
                  :style="{
                    background: usageColors[index % usageColors.length],
                  }"
                />{{ model === "__other__" ? "其他模型" : model }}</span
              >
            </div>
          </template>
        </div>
        <div class="dev-card usage-panel">
          <div class="dev-panel-heading compact">
            <h3>各模型用量</h3>
            <span class="dev-caption"
              >总计 {{ points(report.request_count) }} 次请求 ·
              {{ points(report.charged_points) }} 积分</span
            >
          </div>
          <div class="usage-model-scroll">
            <table class="dev-table usage-model-table">
              <thead>
                <tr>
                  <th>模型</th>
                  <th>请求次数</th>
                  <th>费用（积分）</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="model in visibleModels" :key="model.model">
                  <td>
                    <RouterLink
                      v-if="visibleIds.has(model.model)"
                      :to="go('developer-history', {}, { model: model.model })"
                      :title="model.model"
                      >{{ modelPath({ id: model.model }) }}</RouterLink
                    >
                    <span v-else>其他模型</span>
                  </td>
                  <td class="dev-tabular">{{ points(model.request_count) }}</td>
                  <td class="dev-tabular">
                    {{ points(model.charged_points) }}
                  </td>
                </tr>
              </tbody>
            </table>
            <p v-if="!allModels.length" class="dev-empty">
              此周期暂无模型调用记录。
            </p>
          </div>
          <button
            v-if="allModels.length > 10"
            class="dev-link usage-expand"
            @click="expanded = !expanded"
          >
            {{ expanded ? "收起明细" : `展开全部 ${allModels.length} 个模型` }}
          </button>
          <div class="usage-status-counts">
            <span>成功 {{ points(report.succeeded_count) }}</span
            ><span>失败 {{ points(report.failed_count) }}</span
            ><span>进行中 {{ points(report.active_count) }}</span
            ><span
              >使用
              {{ points(report.model_count ?? allModels.length) }} 个模型</span
            >
          </div>
        </div>
      </div>
    </template>
  </section>
</template>
<script setup lang="ts">
import { modelPath } from "./model-access";
import { computed, ref, watch } from "vue";
import { Refresh, Right } from "@element-plus/icons-vue";
import { api, points } from "./api";
import { useResource, useWorkspace } from "./workspace";
import {
  groupUsage,
  usageAxis,
  usageColors,
  usageStacks,
  type UsageMetric,
} from "./dashboard-data";
defineProps<{ billingPage?: boolean }>();
const { usage, active, go, visibleIds } = useWorkspace();
const days = ref(30),
  metric = ref<UsageMetric>("charged_points"),
  expanded = ref(false),
  highlightedDate = ref("");
const otherQuery = computed(() => {
  const app = active.value?.id,
    period = days.value;
  return app && period !== 30
    ? (signal: AbortSignal) => api.usage(app, period, signal)
    : null;
});
const other = useResource(() => otherQuery.value, { keepDataOnRefresh: true });
const report = computed(() =>
  days.value === 30 ? usage.data.value : other.data.value,
);
const currentError = computed(() =>
  days.value === 30 ? usage.error.value : other.error.value,
);
const currentLoading = computed(() =>
  days.value === 30 ? usage.loading.value : other.loading.value,
);
const refresh = () => (days.value === 30 ? usage.refresh() : other.refresh());
defineExpose({
  refresh,
  refreshAlternate: () => {
    if (days.value !== 30) other.refresh();
  },
});
const chartModels = computed(() => [
  ...new Set((report.value?.chart_models ?? []).map((id) =>
    visibleIds.value.has(id) ? id : "__other__",
  )),
]);
const chartDays = computed(() =>
  (report.value?.daily || []).map((day) => ({
    ...day,
    stacks: usageStacks(groupUsage(day.models, visibleIds.value), chartModels.value, metric.value),
  })),
);
const axisMax = computed(() =>
  usageAxis(Math.max(0, ...chartDays.value.map((day) => day[metric.value]))),
);
const barStep = computed(() => 734 / Math.max(1, chartDays.value.length));
const labelStep = computed(() =>
  Math.max(1, Math.ceil(chartDays.value.length / 7)),
);
const highlighted = computed(() =>
  report.value?.daily?.find((day) => day.date === highlightedDate.value),
);
const allModels = computed(
  () => groupUsage(report.value?.models ?? report.value?.top_models ?? [], visibleIds.value),
);
const visibleModels = computed(() =>
  expanded.value ? allModels.value : allModels.value.slice(0, 10),
);
watch([days, () => active.value?.id], () => {
  expanded.value = false;
  highlightedDate.value = "";
});
</script>
<style scoped>
.usage-overview {
  margin-top: 38px;
  min-width: 0;
}
.usage-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 16px;
  margin-bottom: 18px;
}
.usage-heading h2 {
  font-size: 24px;
  font-weight: 650;
  margin: 0;
}
.usage-heading h2 small {
  font-size: 13px;
  font-weight: 400;
  color: var(--ws-muted);
  margin-left: 8px;
}
.usage-heading .dev-link {
  display: flex;
  gap: 4px;
  align-items: center;
}
.usage-heading .dev-link svg {
  width: 14px;
  height: 14px;
}
.usage-heading select {
  background: var(--ws-control-bg);
  border: 1px solid var(--ws-line-strong);
  padding: 7px 10px;
  border-radius: 4px;
  font-size: 12px;
}
.usage-panels {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
}
.usage-panel {
  padding: 20px;
  min-width: 0;
}
.usage-panel h3 {
  font-size: 16px;
  font-weight: 600;
  margin: 0;
}
.usage-panel .dev-panel-heading {
  gap: 12px;
  flex-wrap: wrap;
}
.usage-panel .dev-tabs button {
  font-size: 11px;
  padding: 7px 8px;
}
.usage-selected-day {
  display: flex;
  gap: 14px;
  align-items: center;
  margin: 14px 0 4px;
  font-size: 11px;
  color: var(--ws-muted);
  min-height: 20px;
}
.usage-selected-day strong {
  font-weight: 500;
  color: var(--ws-ink);
}
.usage-chart-scroll {
  overflow-x: auto;
}
.usage-chart {
  display: block;
  width: 100%;
  min-width: 440px;
  height: auto;
}
.usage-axis line {
  stroke: var(--ws-line);
  stroke-width: 1;
}
.usage-axis text,
.usage-date-label {
  fill: var(--ws-muted);
  font-size: 11px;
}
.usage-day {
  cursor: pointer;
  outline: none;
}
.usage-day:focus-visible > rect:first-child {
  stroke: var(--ws-primary);
  stroke-width: 2;
}
.usage-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-top: 12px;
  font-size: 10px;
  color: var(--ws-muted);
}
.usage-legend span {
  max-width: 210px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  display: flex;
  align-items: center;
  gap: 5px;
}
.usage-legend i {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  flex: none;
}
.usage-empty-caption {
  color: var(--ws-muted);
  font-size: 12px;
  text-align: center;
  margin: 4px 0;
}
.usage-model-scroll {
  overflow: auto;
  max-height: 370px;
  margin-top: 14px;
}
.usage-model-table {
  font-size: 12px;
  min-width: 360px;
}
.usage-model-table th {
  position: sticky;
  top: 0;
  background: var(--ws-surface);
  z-index: 1;
}
.usage-model-table td {
  padding: 12px 8px;
}
.usage-model-table td:first-child {
  max-width: 260px;
}
.usage-model-table a {
  display: block;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.usage-model-table th:not(:first-child),
.usage-model-table td:not(:first-child) {
  text-align: right;
  white-space: nowrap;
}
.usage-status-counts {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  color: var(--ws-muted);
  font-size: 11px;
  border-top: 1px solid var(--ws-line);
  padding-top: 14px;
  margin-top: 14px;
}
.usage-expand {
  margin-top: 12px;
}
@media (max-width: 1050px) {
  .usage-panels {
    grid-template-columns: 1fr;
  }
  .usage-chart {
    min-width: 420px;
  }
}
@media (max-width: 600px) {
  .usage-panel {
    padding: 14px;
  }
  .usage-selected-day {
    gap: 10px;
  }
  .usage-heading h2 {
    font-size: 21px;
  }
  .usage-model-table {
    min-width: 320px;
  }
}
</style>
