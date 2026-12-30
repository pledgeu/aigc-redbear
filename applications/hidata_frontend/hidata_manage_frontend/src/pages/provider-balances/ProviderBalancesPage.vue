<template>
  <section class="balance-page">
    <header class="page-header">
      <div>
        <p class="eyebrow">财务中心</p>
        <h1>供应商余额看板</h1>
        <p class="page-description">
          充值、模型成本与调用记录统一管理，余额不足三日用量时自动发送邮件。
        </p>
      </div>
      <div class="actions">
        <button class="ghost-btn" :disabled="loading || busy" @click="load">
          刷新</button
        ><button class="primary-btn" :disabled="loading || busy" @click="sync">
          {{ busy ? "处理中…" : "同步调用成本" }}
        </button>
      </div>
    </header>
    <p v-if="error" role="alert" class="error">{{ crbDisplayText(error) }}</p>
    <p v-if="notice" role="status" class="notice">{{ notice }}</p>
    <AdminMetricStrip :items="metrics" />
    <p v-if="report && !report.analytics_version" class="note">
      当前后端尚未提供成功率统计，请升级后查看每日成本与模型数据。
    </p>
    <p class="note">
      预警线 = 北京时间近 30 个完整自然日的已记录成本 ÷ 30 ×
      3，零使用日也计入平均。每 5
      分钟同步，持续低余额每天提醒一次。金额均为人民币，含标明的估算成本；成本按调用提交日期归集。页面可见时每分钟刷新，窄屏图表和表格可左右滑动。
    </p>
    <div v-if="loading && !report" class="empty">正在读取供应商余额…</div>
    <div v-else-if="report && !visibleProviders.length" class="empty">
      暂无需要展示的供应商。
    </div>
    <section
      v-if="report?.analytics_version"
      class="admin-panel analytics-panel"
    >
      <header class="card-title">
        <div>
          <h2>调用成功率与每日成本</h2>
          <p class="note">
            所有供应商（含隐藏项），近 30 天（含今天），北京时间；成功率 = 成功
            ÷（成功 +
            失败）。取消与处理中单独统计；按任务最终结果和最终供应商归属统计，不代表每次重试的成功率。
          </p>
        </div>
      </header>
      <AdminMetricStrip :items="activityMetrics" />
      <div
        class="daily-chart"
        role="img"
        aria-label="近30天每日供应商成本柱状图"
      >
        <div
          v-for="day in report.daily"
          :key="day.day"
          class="day-column"
          :title="`${day.day}：${money(day.total_cost_cny)}，成功率 ${rate(day.success_rate)}`"
        >
          <div class="day-track">
            <span
              :style="{ height: `${barHeight(day.total_cost_cny)}%` }"
            ></span>
          </div>
          <small>{{ day.day.slice(5) }}</small>
        </div>
      </div>
      <details class="daily-data">
        <summary>查看每日准确金额与成功率</summary>
        <div class="table-wrap">
          <table class="admin-table">
            <thead>
              <tr>
                <th>日期</th>
                <th>成本（人民币）</th>
                <th>调用</th>
                <th>成功 / 失败</th>
                <th>处理中 / 取消</th>
                <th>成功率</th>
                <th>待核对成本</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="day in [...(report.daily || [])].reverse()"
                :key="day.day"
              >
                <td>{{ day.day }}</td>
                <td>{{ money(day.total_cost_cny) }}</td>
                <td>{{ day.call_count }}</td>
                <td>{{ day.success_count }} / {{ day.failed_count }}</td>
                <td>{{ day.pending_count }} / {{ day.cancelled_count }}</td>
                <td>{{ rate(day.success_rate) }}</td>
                <td>
                  {{ day.missing_cost_tasks }} 条 · 估算
                  {{ money(day.estimated_cost_cny) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>
    </section>
    <div class="filters">
      <label
        >供应商<select v-model="providerFilter" aria-label="供应商筛选">
          <option value="">全部供应商</option>
          <option
            v-for="item in visibleProviders"
            :key="item.code"
            :value="item.code"
          >
            {{ crbDisplayText(item.name) }}
          </option>
        </select></label
      >
      <label
        >搜索<input
          v-model="search"
          type="search"
          placeholder="供应商或模型名称、编码"
      /></label>
    </div>
    <div class="balance-grid">
      <article
        v-for="item in filteredProviders"
        :key="item.code"
        class="admin-panel balance-card"
        :class="{ 'is-warning': item.warning && item.configured }"
      >
        <div class="card-title">
          <div>
            <h2>{{ crbDisplayText(item.name) }}</h2>
            <small>{{ crbDisplayText(item.code) }} · {{ item.model_count }} 个模型</small>
          </div>
          <span
            class="badge"
            :class="{ danger: item.warning && item.configured }"
            >{{
              !item.configured
                ? "待设置"
                : item.warning
                  ? "余额预警"
                  : "余额正常"
            }}</span
          >
        </div>
        <strong class="balance-amount">{{
          item.configured ? money(item.balance) : "未设置余额"
        }}</strong>
        <dl>
          <div>
            <dt>30 日日均成本</dt>
            <dd>{{ money(item.average_30d) }}</dd>
          </div>
          <div>
            <dt>三日预警线</dt>
            <dd>{{ money(item.alert_threshold) }}</dd>
          </div>
          <div>
            <dt>预计可用天数</dt>
            <dd>
              {{
                !item.configured
                  ? "待设置余额"
                  : item.days_remaining == null
                    ? "暂无用量"
                    : `${Math.max(0, item.days_remaining).toFixed(1)} 天`
              }}
            </dd>
          </div>
          <div>
            <dt>近 30 日调用</dt>
            <dd>{{ item.call_count_30d }} 次</dd>
          </div>
          <div>
            <dt>今日成本</dt>
            <dd>
              {{
                item.today_cost_cny == null
                  ? "待升级统计"
                  : money(item.today_cost_cny)
              }}
            </dd>
          </div>
          <div>
            <dt>近 30 天成功率（含今天）</dt>
            <dd>{{ rate(item.activity?.success_rate) }}</dd>
          </div>
        </dl>
        <p v-if="item.activity" class="note">
          成功 {{ item.activity.success_count }} · 失败
          {{ item.activity.failed_count }} · 处理中
          {{ item.activity.pending_count }} · 取消
          {{ item.activity.cancelled_count }}
        </p>
        <p v-if="item.missing_cost_tasks" class="error">
          {{ item.missing_cost_tasks }}
          条调用缺少成本，请核对补录；实际余额可能更低。
        </p>
        <p v-if="Number(item.estimated_cost_cny)" class="note">
          近 30 日含估算成本
          {{ money(item.estimated_cost_cny) }}，可在调用明细中校准。
        </p>
        <p class="note">
          提醒：{{ item.enabled ? item.alert_email || "未配置邮箱" : "已关闭"
          }}<br />上次邮件：{{ dateTime(item.last_alert_at) }}<br />成本同步：{{
            dateTime(item.last_synced_at)
          }}
        </p>
        <p v-if="item.last_alert_error" class="error">
          {{ crbDisplayText(item.last_alert_error) }}，下一轮自动重试。
        </p>
        <div class="actions">
          <button
            class="primary-btn"
            :disabled="busy"
            @click="openForm(item, item.configured ? 'recharge' : 'settings')"
          >
            {{ item.configured ? "充值记账" : "设置期初余额" }}</button
          ><button
            v-if="item.configured"
            class="ghost-btn"
            :disabled="busy"
            @click="openForm(item, 'settings')"
          >
            名称、余额与提醒</button
          ><button
            class="ghost-btn"
            :disabled="busy"
            @click="openDetails(item)"
          >
            查看明细
          </button>
        </div>
      </article>
    </div>
    <section
      v-if="report?.analytics_version"
      class="admin-panel analytics-panel"
    >
      <header class="card-title">
        <div>
          <h2>模型成本与成功率</h2>
          <p class="note">
            {{ filteredModels.length }} 个模型 · 近 30
            天含今天。当前成本配置用于核对；历史实际扣费使用调用时保存的价格和结算回执，配置变更不会重算旧账。
          </p>
        </div>
      </header>
      <div class="table-wrap">
        <table class="admin-table model-table">
          <thead>
            <tr>
              <th>模型 / 供应商</th>
              <th>当前成本配置</th>
              <th>调用</th>
              <th>成功 / 失败</th>
              <th>处理中 / 取消</th>
              <th>成功率</th>
              <th>累计成本</th>
              <th>待核对</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="model in pagedModels"
              :key="`${model.provider_code}:${model.model_code}`"
            >
              <td>
                {{ crbDisplayText(model.model_name) }}<small>{{ crbDisplayText(model.model_code) }}</small
                ><small
                  >{{ crbDisplayText(providerName(model.provider_code)) }} ·
                  {{
                    model.in_catalog
                      ? model.status === 1
                        ? "启用"
                        : "停用"
                      : "历史调用模型"
                  }}</small
                >
              </td>
              <td>
                <span
                  >{{ strategyName(model.pricing.strategy) }} ·
                  {{ model.pricing.currency }}</span
                ><small v-if="!model.pricing.enabled">定价已停用</small>
                <details v-if="model.pricing.prices.length">
                  <summary>
                    查看 {{ model.pricing.prices.length }} 项单价
                  </summary>
                  <small v-for="(price, i) in model.pricing.prices" :key="i"
                    >{{ price.label }}：{{ price.amount }}
                    {{ model.pricing.currency }}</small
                  ><small v-if="model.pricing.unit_characters"
                    >计费单位：{{ model.pricing.unit_characters }} 字符</small
                  ><small>阶梯、倍率及附加规则以模型定价页为准。</small
                  ><router-link to="/biz/pricing">完整定价规则</router-link>
                </details>
                <small v-else>{{
                  model.pricing.strategy === "provider_quote"
                    ? "以供应商报价与回执为准"
                    : "未配置单价，请核对"
                }}</small>
              </td>
              <td>{{ model.call_count }}</td>
              <td>{{ model.success_count }} / {{ model.failed_count }}</td>
              <td>{{ model.pending_count }} / {{ model.cancelled_count }}</td>
              <td>
                <span
                  class="rate-value"
                  :class="{
                    error:
                      model.success_rate != null && model.success_rate < 90,
                  }"
                  >{{ rate(model.success_rate) }}</span
                ><small
                  >{{
                    model.success_count + model.failed_count
                  }}
                  个已完成样本</small
                >
              </td>
              <td>{{ money(model.total_cost_cny) }}</td>
              <td>
                {{ model.missing_cost_tasks }} 条缺失<small
                  >估算 {{ money(model.estimated_cost_cny) }}</small
                >
              </td>
            </tr>
            <tr v-if="!filteredModels.length">
              <td colspan="8" class="empty">没有匹配的模型</td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav class="actions pagination" aria-label="模型分页">
        <button
          class="ghost-btn"
          :disabled="modelPage === 0"
          @click="modelPage--"
        >
          模型上一页</button
        ><span
          >{{ modelPage + 1 }} /
          {{ Math.max(1, Math.ceil(filteredModels.length / 20)) }}</span
        ><button
          class="ghost-btn"
          :disabled="(modelPage + 1) * 20 >= filteredModels.length"
          @click="modelPage++"
        >
          模型下一页
        </button>
      </nav>
    </section>
    <section v-if="selected && detailsOpen" class="admin-panel details">
      <header class="card-title">
        <h2>{{ crbDisplayText(selected.name) }} · 消耗明细</h2>
        <button class="ghost-btn" @click="detailsOpen = false">关闭</button>
      </header>
      <p class="note">
        {{
          selected.tracking_started_at
            ? `自 ${dateTime(selected.tracking_started_at)} 起提交的调用扣减余额，此前调用只用于历史统计。`
            : ""
        }}每个任务记录一次，不包含供应商未返回的重试费用；平台外调用请通过余额校准对账。以下明细为全部已记录历史。
      </p>
      <div v-if="details?.models.length" class="table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>模型</th>
              <th>已记录调用</th>
              <th>成本</th>
              <th>缺少成本</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="model in details.models" :key="model.model_code">
              <td>
                {{ crbDisplayText(model.model_name) }}<small>{{ crbDisplayText(model.model_code) }}</small>
              </td>
              <td>{{ model.call_count }}</td>
              <td>{{ money(model.total_cost_cny) }}</td>
              <td>{{ model.missing_cost_tasks }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav class="actions">
        <button
          :class="detailKind === 'calls' ? 'primary-btn' : 'ghost-btn'"
          :disabled="detailsLoading"
          @click="changeDetail('calls')"
        >
          调用记录</button
        ><button
          :class="detailKind === 'transactions' ? 'primary-btn' : 'ghost-btn'"
          :disabled="detailsLoading"
          @click="changeDetail('transactions')"
        >
          资金流水
        </button>
      </nav>
      <p v-if="detailsLoading" class="note">正在读取明细…</p>
      <div v-else-if="details" class="table-wrap">
        <table v-if="detailKind === 'calls'" class="admin-table">
          <thead>
            <tr>
              <th>时间 / 任务</th>
              <th>模型 / 供应商请求</th>
              <th>状态</th>
              <th>成本 / 来源</th>
              <th>已扣余额</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="call in calls" :key="call.task_id">
              <td>
                {{ dateTime(call.occurred_at)
                }}<small>{{ call.task_id }}</small>
              </td>
              <td>
                {{ crbDisplayText(call.model_code)
                }}<small>{{
                  call.provider_request_id || "未返回请求编号"
                }}</small>
              </td>
              <td>{{ taskStatus(call.status) }}</td>
              <td>
                {{
                  call.cost_cny == null
                    ? call.billable
                      ? "缺少成本"
                      : "尚无计费回执"
                    : money(call.cost_cny)
                }}<small>{{ costSource(call.cost_source) }}</small>
              </td>
              <td>{{ money(call.debited_cny) }}</td>
              <td>
                <button
                  class="ghost-btn"
                  :disabled="busy || !selected.configured"
                  @click="openCost(call)"
                >
                  校准成本
                </button>
              </td>
            </tr>
          </tbody>
        </table>
        <table v-else class="admin-table">
          <thead>
            <tr>
              <th>时间</th>
              <th>类型</th>
              <th>变动</th>
              <th>变动前 → 后</th>
              <th>操作人</th>
              <th>备注 / 任务</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="movement in movements" :key="movement.id">
              <td>{{ dateTime(movement.created_at) }}</td>
              <td>{{ movementKind(movement.kind) }}</td>
              <td>
                {{ Number(movement.amount) > 0 ? "+" : ""
                }}{{ money(movement.amount) }}
              </td>
              <td>
                {{ money(movement.balance_before) }} →
                {{ money(movement.balance_after) }}
              </td>
              <td>{{ movement.actor || "自动核算" }}</td>
              <td>
                {{ movement.note }}<small>{{ movement.task_id }}</small>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!details.items.length" class="empty">暂无记录</p>
      </div>
      <footer v-if="details" class="actions pagination">
        <span>共 {{ details.total }} 条</span
        ><button
          class="ghost-btn"
          :disabled="detailsLoading || offset === 0"
          @click="page(-50)"
        >
          上一页</button
        ><button
          class="ghost-btn"
          :disabled="detailsLoading || offset + 50 >= details.total"
          @click="page(50)"
        >
          下一页
        </button>
      </footer>
    </section>
    <Teleport to="body"
      ><div
        v-if="formOpen && selected"
        class="modal-backdrop"
        @click.self="closeForm"
      >
        <section
          class="balance-modal admin-panel"
          role="dialog"
          aria-modal="true"
          :aria-label="formTitle"
        >
          <h2>{{ crbDisplayText(selected.name) }} · {{ formTitle }}</h2>
          <form @submit.prevent="submit">
            <template v-if="mode === 'settings'"
              ><label
                >供应商名称<input
                  v-model="form.name"
                  required
                  maxlength="100"
                  placeholder="填写运营使用的供应商名称" /></label
              ><label v-if="!selected.configured"
                >期初余额（元）<input
                  v-model="form.balance"
                  required
                  type="text"
                  inputmode="decimal"
                  pattern="[0-9]+([.][0-9]{1,6})?"
                  step="0.000001" /></label
              ><template v-else
                ><label class="check"
                  ><input
                    v-model="adjustBalance"
                    type="checkbox"
                  />校准当前余额</label
                ><label v-if="adjustBalance"
                  >核对后的余额（元）<input
                    v-model="form.balance"
                    required
                    type="text"
                    inputmode="decimal"
                    pattern="[0-9]+([.][0-9]{1,6})?"
                    step="0.000001" /></label></template
              ><label
                >提醒邮箱<input
                  v-model="form.email"
                  type="email"
                  maxlength="254"
                  :required="form.enabled" /></label
              ><label class="check"
                ><input
                  v-model="form.enabled"
                  type="checkbox"
                />启用低余额邮件提醒</label
              >
              <p class="note">
                首次余额填写供应商当前剩余金额；充值请使用充值记账。历史调用导入统计时不追扣期初余额。
              </p></template
            >
            <label v-else
              >{{
                mode === "recharge" ? "充值金额（元）" : "该次调用总成本（元）"
              }}<input
                v-model="form.amount"
                :disabled="mode === 'recharge' && !!pendingRecharge"
                required
                type="text"
                inputmode="decimal"
                pattern="[0-9]+([.][0-9]{1,6})?"
            /></label>
            <label
              >备注<input
                v-model="form.note"
                :disabled="mode === 'recharge' && !!pendingRecharge"
                :required="mode === 'cost' || adjustBalance"
                maxlength="300"
                placeholder="充值凭证或调整原因"
            /></label>
            <p v-if="formError" role="alert" class="error">{{ crbDisplayText(formError) }}</p>
            <div class="actions">
              <button class="primary-btn" :disabled="busy" type="submit">
                {{ busy ? "保存中…" : "保存" }}</button
              ><button
                class="ghost-btn"
                type="button"
                :disabled="busy"
                @click="closeForm"
              >
                取消
              </button>
            </div>
          </form>
        </section>
      </div></Teleport
    >
  </section>
</template>

<script setup lang="ts">
import { crbDisplayText, crbSearchTerm } from "@hidata/frontend-sdk/model-display";
import { computed, onMounted, ref, watch } from "vue";
import { usePageRefresh } from "../../composables/usePageRefresh";
import AdminMetricStrip from "../../components/AdminMetricStrip.vue";
import {
  fetchBalances,
  syncBalances,
  saveBalance,
  rechargeBalance,
  fetchBalanceDetails,
  correctCallCost,
  type BalanceReport,
  type ProviderBalance,
  type BalanceDetails,
  type ProviderCall,
  type BalanceMovement,
} from "../../api/providerBalances";
import {
  dashboardProviders,
  isVisibleProvider,
} from "./providerPresentation";
const providerFilter = ref(""),
  search = ref(""),
  modelPage = ref(0);
const report = ref<BalanceReport | null>(null),
  loading = ref(false),
  busy = ref(false),
  error = ref(""),
  notice = ref("");
const selected = ref<ProviderBalance | null>(null),
  details = ref<BalanceDetails | null>(null),
  detailsOpen = ref(false),
  detailsLoading = ref(false);
const detailKind = ref<"calls" | "transactions">("calls"),
  offset = ref(0);
const formOpen = ref(false),
  mode = ref<"settings" | "recharge" | "cost">("settings"),
  formError = ref(""),
  adjustBalance = ref(false);
const form = ref({
  name: "",
  balance: "",
  email: "",
  enabled: true,
  amount: "",
  note: "",
});
const callId = ref(""),
  rechargeId = ref("");
// Keep the same recharge key and body after an uncertain response.
const pendingRecharge = ref<{
  amount: string;
  request_id: string;
  note: string;
} | null>(null);
const rechargeStorageKey = (code: string) => `hidata:provider-recharge:${code}`;
const money = (value: string | number) =>
  new Intl.NumberFormat("zh-CN", {
    style: "currency",
    currency: "CNY",
    maximumFractionDigits: 6,
  }).format(Number(value));
const dateTime = (value: string | null) =>
  value
    ? new Date(value).toLocaleString("zh-CN", {
        timeZone: "Asia/Shanghai",
        hour12: false,
      })
    : "暂无";
const message = (e: unknown) =>
  e instanceof Error ? e.message : "操作失败，请重试";
const visibleProviders = computed(() =>
  dashboardProviders(report.value?.providers || []),
);
const metrics = computed(() => {
  const items = visibleProviders.value.filter((p) => p.configured);
  return [
    {
      label: "已管理供应商",
      value: items.length,
      hint: `展示 ${visibleProviders.value.length} 家供应商`,
      tone: "blue" as const,
    },
    {
      label: "总剩余余额",
      value: money(items.reduce((sum, p) => sum + Number(p.balance), 0)),
      hint: "按已记录成本扣减",
      tone: "green" as const,
    },
    {
      label: "低余额供应商",
      value: items.filter((p) => p.warning).length,
      hint: "低于近 30 日日均成本 × 3",
      tone: "red" as const,
    },
    {
      label: "缺少成本记录",
      value:
        report.value?.summary?.missing_cost_tasks ??
        (report.value?.providers || []).reduce(
          (sum, p) => sum + p.missing_cost_tasks,
          0,
        ),
      hint: report.value?.analytics_version
        ? "近 30 天含今天 · 所有供应商（含隐藏项）"
        : "近 30 个完整自然日",
      tone: "amber" as const,
    },
  ];
});
const rate = (value: number | null | undefined) =>
  value == null ? "暂无" : `${value.toFixed(2)}%`;
const providerName = (code: string) =>
  report.value?.providers.find((p) => p.code === code)?.name ||
  code ||
  "未归属供应商";
const strategyName = (strategy: string) =>
  ({
    fixed: "按次",
    token: "按Token",
    image: "按图片",
    video_token: "视频Token",
    video_duration: "按视频时长",
    video_per_call: "视频按条",
    character: "按字符",
    provider_quote: "供应商实时报价",
    missing: "未配置",
  })[strategy] || strategy;
const activityMetrics = computed(() => {
  const summary = report.value?.summary;
  return [
    {
      label: "总调用",
      value: summary?.call_count || 0,
      hint: "近 30 天含今天",
      tone: "blue" as const,
    },
    {
      label: "调用成功率",
      value: rate(summary?.success_rate),
      hint: `${summary?.success_count || 0} 成功 / ${summary?.failed_count || 0} 失败`,
      tone: "green" as const,
    },
    {
      label: "累计成本",
      value: money(summary?.total_cost_cny || "0"),
      hint: "实际结算及已标明估算",
      tone: "amber" as const,
    },
    {
      label: "处理中 / 取消",
      value: `${summary?.pending_count || 0} / ${summary?.cancelled_count || 0}`,
      hint: "不计入成功率分母",
      tone: "blue" as const,
    },
  ];
});
const barHeight = (value: string) => {
  const maximum = Math.max(
    0,
    ...(report.value?.daily || []).map((day) => Number(day.total_cost_cny)),
  );
  return maximum ? (Number(value) / maximum) * 100 : 0;
};
const searchTerm = computed(() => crbSearchTerm(search.value.trim()).toLowerCase());
const matches = (...values: string[]) =>
  values.join(" ").toLowerCase().includes(searchTerm.value);
const filteredModels = computed(() =>
  (report.value?.models || []).filter(
    (model) =>
      isVisibleProvider(model.provider_code) &&
      (!providerFilter.value || model.provider_code === providerFilter.value) &&
      matches(
        model.model_code,
        model.model_name,
        model.provider_code,
        providerName(model.provider_code),
      ),
  ),
);
const pagedModels = computed(() =>
  filteredModels.value.slice(modelPage.value * 20, modelPage.value * 20 + 20),
);
const filteredProviders = computed(() =>
  visibleProviders.value.filter(
    (p) =>
      (!providerFilter.value || p.code === providerFilter.value) &&
      (matches(p.name, p.code) ||
        filteredModels.value.some((m) => m.provider_code === p.code)),
  ),
);
watch([providerFilter, search], () => {
  modelPage.value = 0;
});
watch(filteredModels, (models) => {
  modelPage.value = Math.min(
    modelPage.value,
    Math.max(0, Math.ceil(models.length / 20) - 1),
  );
});
const calls = computed(() => (details.value?.items || []) as ProviderCall[]);
const movements = computed(
  () => (details.value?.items || []) as BalanceMovement[],
);
const formTitle = computed(() =>
  mode.value === "settings"
    ? "余额与提醒设置"
    : mode.value === "recharge"
      ? "充值记账"
      : "调用成本校准",
);
const costSource = (v: string) =>
  ({
    settled: "结算成本",
    estimated: "估算成本",
    manual: "人工核对",
    missing: "未记录成本",
  })[v] || v;
const taskStatus = (v: string) =>
  ({
    success: "成功",
    failed: "失败",
    cancelled: "已取消",
    pending: "等待中",
    processing: "处理中",
  })[v] || v;
const movementKind = (v: string) =>
  ({
    opening: "期初余额",
    adjustment: "余额校准",
    recharge: "充值",
    usage: "调用扣费",
    cost_correction: "成本更正",
  })[v] || v;
async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = "";
  try {
    report.value = await fetchBalances();
    if (selected.value)
      selected.value =
        report.value.providers.find((p) => p.code === selected.value?.code) ||
        selected.value;
  } catch (e) {
    error.value = message(e);
  } finally {
    loading.value = false;
  }
}
async function sync() {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    report.value = await syncBalances();
    notice.value = "调用成本已同步，自动邮件由后台定时检查。";
    if (detailsOpen.value) await loadDetails();
  } catch (e) {
    error.value = message(e);
  } finally {
    busy.value = false;
  }
}
function openForm(item: ProviderBalance, nextMode: "settings" | "recharge") {
  if (selected.value?.code !== item.code) {
    detailsOpen.value = false;
    details.value = null;
    detailRequest++;
  }
  selected.value = item;
  mode.value = nextMode;
  formError.value = "";
  adjustBalance.value = false;
  form.value = {
    name: selected.value?.name || "",
    balance: item.balance,
    email: item.alert_email,
    enabled: item.enabled,
    amount: "",
    note: "",
  };
  rechargeId.value = crypto.randomUUID();
  pendingRecharge.value = null;
  if (nextMode === "recharge") {
    try {
      const saved = JSON.parse(
        sessionStorage.getItem(rechargeStorageKey(item.code)) || "null",
      );
      if (
        saved &&
        typeof saved.amount === "string" &&
        typeof saved.request_id === "string" &&
        typeof saved.note === "string"
      ) {
        pendingRecharge.value = saved;
        form.value.amount = saved.amount;
        form.value.note = saved.note;
        formError.value =
          "上次充值结果尚未确认，请重试同一笔充值。系统会防止重复入账。";
      }
    } catch {
      /* A missing saved request does not prevent a new recharge. */
    }
  }
  formOpen.value = true;
}
function closeForm() {
  if (!busy.value) formOpen.value = false;
}
function openCost(call: ProviderCall) {
  mode.value = "cost";
  formError.value = "";
  callId.value = call.task_id;
  adjustBalance.value = false;
  form.value = {
    name: selected.value?.name || "",
    balance: "",
    email: "",
    enabled: false,
    amount: call.cost_cny ?? "",
    note: "",
  };
  formOpen.value = true;
}
async function submit() {
  if (!selected.value || busy.value) return;
  formError.value = "";
  if (mode.value === "settings" && !form.value.name.trim()) {
    formError.value = "请输入供应商名称。";
    return;
  }
  const validAmount = /^[0-9]{1,14}([.][0-9]{1,6})?$/;
  const value =
    mode.value === "settings" ? form.value.balance : form.value.amount;
  if (
    (mode.value !== "settings" ||
      !selected.value.configured ||
      adjustBalance.value) &&
    (!validAmount.test(value) ||
      (mode.value === "recharge" && Number(value) <= 0))
  ) {
    formError.value = "请输入有效金额，最多保留六位小数；充值金额必须大于零。";
    return;
  }
  busy.value = true;
  notice.value = "";
  const code = selected.value.code;
  let saved = false;
  try {
    if (mode.value === "settings")
      await saveBalance(code, {
        name: form.value.name.trim(),
        alert_email: form.value.email,
        enabled: form.value.enabled,
        note: form.value.note,
        ...(!selected.value.configured || adjustBalance.value
          ? {
              balance: form.value.balance,
              expected_balance: selected.value.balance,
            }
          : {}),
      });
    else if (mode.value === "recharge") {
      pendingRecharge.value ??= {
        amount: form.value.amount,
        request_id: rechargeId.value,
        note: form.value.note,
      };
      sessionStorage.setItem(
        rechargeStorageKey(code),
        JSON.stringify(pendingRecharge.value),
      );
      await rechargeBalance(code, pendingRecharge.value);
      sessionStorage.removeItem(rechargeStorageKey(code));
      pendingRecharge.value = null;
    } else
      await correctCallCost(code, callId.value, {
        cost_cny: form.value.amount,
        note: form.value.note,
      });
    saved = true;
    formOpen.value = false;
    notice.value = "已保存。";
    await load();
    if (detailsOpen.value) await loadDetails();
  } catch (e) {
    if (saved) error.value = message(e);
    else
      formError.value =
        message(e) +
        (mode.value === "recharge" && pendingRecharge.value
          ? "；请重试同一笔充值以确认结果。"
          : "");
  } finally {
    busy.value = false;
  }
}
let detailRequest = 0;
async function loadDetails() {
  if (!selected.value) return;
  const request = ++detailRequest;
  detailsLoading.value = true;
  details.value = null;
  try {
    const result = await fetchBalanceDetails(
      selected.value.code,
      detailKind.value,
      offset.value,
    );
    if (request === detailRequest) details.value = result;
  } catch (e) {
    if (request === detailRequest) error.value = message(e);
  } finally {
    if (request === detailRequest) detailsLoading.value = false;
  }
}
async function openDetails(item: ProviderBalance) {
  selected.value = item;
  detailsOpen.value = true;
  offset.value = 0;
  await loadDetails();
}
async function changeDetail(kind: "calls" | "transactions") {
  detailKind.value = kind;
  offset.value = 0;
  await loadDetails();
}
async function page(delta: number) {
  offset.value += delta;
  await loadDetails();
}
onMounted(() => void load());
usePageRefresh(60_000, loading, () => {
  if (!busy.value && !formOpen.value) void load();
});
</script>

<style scoped>
.analytics-panel {
  margin: 22px 0;
  padding: 22px;
  min-width: 0;
}
.filters {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  margin: 22px 0;
}
.filters label {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 13px;
  min-width: 0;
}
.filters input,
.filters select {
  max-width: 100%;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid #424d60;
  background: #171e29;
  color: #edf2fa;
  font: inherit;
}
.daily-chart {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding: 22px 0 10px;
}
.day-column {
  flex: 1;
  min-width: 28px;
  text-align: center;
}
.day-track {
  height: 130px;
  display: flex;
  align-items: end;
  border-bottom: 1px solid #424d60;
}
.day-track span {
  display: block;
  width: 100%;
  border-radius: 4px 4px 0 0;
  background: #69b4e8;
}
.day-column small {
  display: block;
  font-size: 10px;
  margin-top: 8px;
  color: var(--text-muted, #9ba5b7);
}
summary {
  cursor: pointer;
  font-size: 13px;
  margin: 10px 0;
}
.rate-value {
  font-weight: 600;
}
.model-table td:first-child {
  min-width: 200px;
  max-width: 260px;
  overflow-wrap: anywhere;
}
.model-table td:nth-child(2) {
  min-width: 180px;
  max-width: 320px;
  overflow-wrap: anywhere;
}

.balance-page {
  max-width: 1500px;
  margin: auto;
}
.actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.note {
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-muted, #9ba5b7);
  margin: 14px 0;
}
.error {
  color: #f28d86;
  font-size: 13px;
  line-height: 1.6;
}
.notice {
  color: #7bdbb2;
}
.empty {
  padding: 28px;
  color: var(--text-muted, #9ba5b7);
  text-align: center;
}
.balance-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 350px), 1fr));
  gap: 18px;
}
.balance-card {
  padding: 22px;
  border: 1px solid #303747;
  border-radius: 14px;
}
.is-warning {
  border-color: #c96c64;
  background: linear-gradient(145deg, #b3564e15, transparent);
}
.card-title {
  display: flex;
  justify-content: space-between;
  align-items: start;
  gap: 12px;
}
.card-title > div {
  min-width: 0;
}
.card-title > button,
.badge {
  flex-shrink: 0;
  white-space: nowrap;
}
.card-title h2 {
  overflow-wrap: anywhere;
  min-width: 0;
  font-size: 17px;
  margin: 0 0 6px;
}
.card-title small,
td small {
  display: block;
  color: var(--text-muted, #9ba5b7);
  font-size: 12px;
  margin-top: 5px;
  overflow-wrap: anywhere;
}
.badge {
  white-space: nowrap;
  font-size: 12px;
  padding: 4px 9px;
  border-radius: 20px;
  background: #7bdbb218;
  color: #7bdbb2;
}
.badge.danger {
  background: #f28d8618;
  color: #f28d86;
}
.balance-amount {
  display: block;
  font-size: 30px;
  margin: 22px 0;
  font-variant-numeric: tabular-nums;
}
dl {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin: 0;
}
dt {
  color: var(--text-muted, #9ba5b7);
  font-size: 12px;
}
dd {
  margin: 6px 0 0;
  font-size: 16px;
  font-variant-numeric: tabular-nums;
}
.details {
  margin-top: 24px;
  padding: 22px;
}
.table-wrap {
  overflow: auto;
  margin: 16px 0;
}
.table-wrap td {
  min-width: 100px;
}
.pagination {
  justify-content: flex-end;
  margin-top: 16px;
}
.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1000;
  background: #0009;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}
.balance-modal {
  background: #171e29;
  width: min(100%, 500px);
  padding: 26px;
  border: 1px solid #424d60;
  border-radius: 16px;
  max-height: 90vh;
  overflow: auto;
}
.balance-modal h2 {
  overflow-wrap: anywhere;
  font-size: 19px;
  margin: 0 0 24px;
}
.balance-modal label {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 18px 0;
  font-size: 14px;
}
.balance-modal input {
  width: 100%;
  box-sizing: border-box;
  padding: 10px;
  border: 1px solid #424d60;
  border-radius: 8px;
  background: #111824;
  color: #edf2fa;
  font: inherit;
}
.balance-modal label.check {
  flex-direction: row;
  align-items: center;
}
.balance-modal .check input {
  width: 16px;
  height: 16px;
}
@media (max-width: 600px) {
  .page-header {
    display: block;
  }
  .page-header > .actions {
    margin: 16px 0;
  }
  .balance-amount {
    font-size: 26px;
  }
}
</style>
