<template>
  <section>
    <header class="page-header">
      <div>
        <p class="eyebrow">商业 · 支付与入账</p>
        <h1>订单与支付</h1>
        <p class="page-description">
          实时查看充值订单、每次支付尝试及对应积分流水
        </p>
      </div>
      <button class="refresh-btn" :disabled="loading" @click="refresh">
        <Refresh :class="{ spinning: loading }" /><span>刷新数据</span>
      </button>
    </header>
    <AdminMetricStrip :items="metrics" />
    <div class="admin-toolbar payment-toolbar">
      <label class="search-box"
        ><Search /><input
          v-model.trim="keyword"
          type="search"
          placeholder="订单号 / 支付流水号 / 渠道交易号 / 账号"
          @keyup.enter="search" /></label
      ><select v-model="status" aria-label="订单状态" @change="search">
        <option value="">全部订单状态</option>
        <option value="pending">待支付</option>
        <option value="paid">已支付</option>
        <option value="expired">已过期</option>
        <option value="cancelled">已取消</option>
        <option value="refunded">已退款</option></select
      ><select v-model="channel" aria-label="支付渠道" @change="search">
        <option value="">全部支付渠道</option>
        <option value="alipay">支付宝</option>
        <option value="wechat_pay">微信支付</option>
        <option value="sandbox">测试支付</option></select
      ><select
        v-model="settlementFilter"
        aria-label="积分到账状态"
        @change="search"
      >
        <option value="">全部入账状态</option>
        <option value="credited">积分已到账</option>
        <option value="pending_credit">已支付待入账</option></select
      ><button class="refresh-btn" @click="search">查询</button>
    </div>
    <div class="admin-panel payment-panel">
      <table
        v-if="rows.length && !notFound && !error"
        class="admin-table"
        :aria-busy="loading"
      >
        <thead>
          <tr>
            <th>订单 / 商品</th>
            <th>账号</th>
            <th>金额</th>
            <th>订单状态</th>
            <th>积分入账</th>
            <th>下单时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="order in rows" :key="order.order_no"
            ><tr>
              <td>
                <strong>{{ order.subject || "积分充值" }}</strong
                ><small class="payment-subline">{{ order.order_no }}</small
                ><small class="payment-subline"
                  >{{ order.payments.length }} 次支付尝试</small
                >
              </td>
              <td>{{ order.account }}</td>
              <td class="payment-money">
                {{ order.currency === "CNY" ? "¥" : order.currency }}
                {{ order.amount.toFixed(2) }}
                <small class="payment-subline">实付合计 {{ order.paid_amount }} · {{ order.successful_payments }} 笔</small>
              </td>
              <td>
                <span
                  class="badge"
                  :class="
                    order.status === 'paid'
                      ? 'badge--enabled'
                      : 'badge--neutral'
                  "
                  >{{ statusLabel(order.status) }}</span
                >
              </td>
              <td>
                <span
                  class="badge"
                  :class="
                    order.settlement_status === 'credited'
                      ? 'badge--enabled'
                      : order.settlement_status === 'pending_credit'
                        ? 'badge--pending'
                        : 'badge--neutral'
                  "
                  >{{ settlementLabel(order.settlement_status) }}</span
                ><small class="payment-subline"
                  >已发 {{ order.credited_points }} / 应发
                  {{ order.expected_points }}</small
                >
              </td>
              <td>{{ order.created_at }}</td>
              <td>
                <button
                  class="ghost-btn"
                  :aria-expanded="expanded === order.order_no"
                  @click="
                    expanded = expanded === order.order_no ? '' : order.order_no
                  "
                >
                  {{ expanded === order.order_no ? "收起" : "支付明细" }}
                </button>
              </td>
            </tr>
            <tr v-if="expanded === order.order_no" class="payment-detail-row">
              <td colspan="7">
                <div class="payment-detail">
                  <h3>支付流水</h3>
                  <p v-if="!order.payments.length" class="payment-subline">
                    订单已创建，尚未发起支付。
                  </p>
                  <article
                    v-for="payment in order.payments"
                    :key="payment.payment_no"
                    class="payment-attempt"
                  >
                    <header>
                      <strong
                        >{{ channelLabel(payment.channel) }} ·
                        {{ statusLabel(payment.status) }}</strong
                      ><span>{{ payment.currency }} {{ payment.amount }}</span
                      ><button
                        v-if="
                          ['alipay', 'wechat_pay'].includes(payment.channel) &&
                          order.status !== 'refunded'
                        "
                        class="ghost-btn"
                        :disabled="syncing === payment.payment_no"
                        @click="sync(payment.payment_no)"
                      >
                        {{
                          syncing === payment.payment_no
                            ? "正在核实…"
                            : "核实支付并同步积分"
                        }}
                      </button>
                    </header>
                    <dl>
                      <div>
                        <dt>积分入账</dt>
                        <dd>{{ settlementLabel(payment.settlement_status) }} · 已发 {{ payment.credited_points }}</dd>
                      </div>
                      <div>
                        <dt>支付流水号</dt>
                        <dd>{{ payment.payment_no }}</dd>
                      </div>
                      <div>
                        <dt>渠道交易号</dt>
                        <dd>{{ payment.third_party_trade_no || "—" }}</dd>
                      </div>
                      <div>
                        <dt>创建时间</dt>
                        <dd>{{ payment.created_at }}</dd>
                      </div>
                      <div>
                        <dt>支付时间</dt>
                        <dd>{{ payment.paid_at || "—" }}</dd>
                      </div>
                      <div>
                        <dt>最近结算确认</dt>
                        <dd>{{ payment.notified_at || "—" }}</dd>
                      </div>
                      <div>
                        <dt>最近核实</dt>
                        <dd>
                          {{
                            payment.last_checked_at
                              ? new Date(
                                  payment.last_checked_at,
                                ).toLocaleString("zh-CN")
                              : "—"
                          }}
                        </dd>
                      </div>
                      <div>
                        <dt>确认来源</dt>
                        <dd>
                          {{
                            [
                              "alipay.trade.query",
                              "wechat_pay.transaction.query",
                            ].includes(payment.settlement_source)
                              ? `${channelLabel(payment.channel)}主动查单`
                              : payment.settlement_source
                                ? "支付回调"
                                : "—"
                          }}
                        </dd>
                      </div>
                    </dl>
                    <p
                      v-if="payment.failure_message || payment.sync_error"
                      class="payment-warning"
                    >
                      {{ payment.failure_message || payment.sync_error }}
                    </p>
                  </article>
                  <h3>关联积分流水</h3>
                  <table v-if="order.transactions.length" class="admin-table">
                    <thead>
                      <tr>
                        <th>流水号</th>
                        <th>类型</th>
                        <th>变动积分</th>
                        <th>变动后余额</th>
                        <th>时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="txn in order.transactions"
                        :key="txn.transaction_no"
                      >
                        <td>{{ txn.transaction_no }}<small v-if="txn.payment_no" class="payment-subline">支付：{{ txn.payment_no }}</small></td>
                        <td>
                          {{
                            txn.type === "order_grant" ? "充值入账" : txn.type
                          }}
                        </td>
                        <td>{{ txn.change > 0 ? "+" : "" }}{{ txn.change }}</td>
                        <td>{{ txn.balance_after }}</td>
                        <td>{{ txn.created_at }}</td>
                      </tr>
                    </tbody>
                  </table>
                  <p v-else class="payment-subline">
                    尚无积分入账流水。若用户已付款，请核实对应支付。
                  </p>
                </div>
              </td>
            </tr></template
          >
        </tbody>
      </table>
      <AdminState
        v-else
        :loading="loading"
        :not-found="notFound"
        :error="error"
      />
    </div>
    <div v-if="!error" class="pagination-bar">
      <button :disabled="page <= 1 || loading" @click="changePage(page - 1)">
        上一页</button
      ><span>第 {{ page }} / {{ totalPages }} 页 · 共 {{ total }} 条订单</span
      ><button
        :disabled="page >= totalPages || loading"
        @click="changePage(page + 1)"
      >
        下一页
      </button>
    </div>
    <p class="payment-subline">
      页面可见时每 30 秒更新。同步异常时请稍后刷新核对。
    </p>
    <Transition name="toast"
      ><div
        v-if="toast"
        class="admin-toast"
        :class="toast.kind === 'warn' ? 'is-warn' : 'is-info'"
      >
        {{ toast.text }}
      </div></Transition
    >
  </section>
</template>
<script setup lang="ts">
import { computed, ref } from "vue";
import { Refresh, Search } from "@element-plus/icons-vue";
import AdminState from "../components/AdminState.vue";
import AdminMetricStrip from "../components/AdminMetricStrip.vue";
import { useAdminList, useAdminToast } from "../composables/useAdminList";
import { usePageRefresh } from "../composables/usePageRefresh";
import { fetchAdminOrders, reconcileAdminPayment } from "../api/admin";
const status = ref(""),
  channel = ref(""),
  settlementFilter = ref(""),
  expanded = ref(""),
  syncing = ref("");
const {
  rows,
  summary,
  total,
  totalPages,
  page,
  keyword,
  loading,
  notFound,
  error,
  search,
  changePage,
  refresh,
} = useAdminList((params) =>
  fetchAdminOrders(params, {
    status: status.value,
    channel: channel.value,
    settlement: settlementFilter.value,
  }),
);
const { toast, show } = useAdminToast();
const metricValue = (value: string | number) => loading.value ? '加载中…'
  : error.value || notFound.value || !summary.value ? '—' : value;
const metrics = computed(() => [
  {
    label: "订单总数",
    value: metricValue((summary.value?.orders || 0).toLocaleString()),
    hint: "当前筛选结果",
    tone: "blue" as const,
  },
  {
    label: "支付流水",
    value: metricValue((summary.value?.payments || 0).toLocaleString()),
    hint: "包含失败与重试记录",
    tone: "blue" as const,
  },
  {
    label: "已支付金额",
    value: metricValue(`¥${Number(summary.value?.paid_amount || 0).toFixed(2)}`),
    hint: "当前筛选 · 人民币",
    tone: "green" as const,
  },
  {
    label: "已支付待入账",
    value: metricValue(summary.value?.pending_credit || 0),
    hint: "需要核实并同步积分",
    tone: "amber" as const,
  },
]);
const statusLabel = (value: string) =>
  ({
    pending: "待支付",
    processing: "处理中",
    success: "支付成功",
    paid: "已支付",
    failed: "支付失败",
    closed: "已关闭",
    expired: "已过期",
    refunded: "已退款",
    cancelled: "已取消",
  })[value] || value;
const settlementLabel = (value: string) =>
  ({
    credited: "积分已到账",
    scheduled: "分期发放中",
    pending_credit: "待入账",
    awaiting_payment: "等待支付",
    refunded: "已退款",
  })[value] || value;
const channelLabel = (value: string) =>
  ({ alipay: "支付宝", wechat_pay: "微信支付", sandbox: "测试支付" })[value] ||
  value;
async function sync(paymentNo: string) {
  if (syncing.value) return;
  syncing.value = paymentNo;
  try {
    const { settlement_status, credited_points } = await reconcileAdminPayment(paymentNo);
    const messages: Record<string, string> = {
      credited: `已核实，${credited_points} 积分已到账`,
      scheduled: `已核实，积分分期发放中，已到账 ${credited_points} 积分`,
      pending_credit: "已确认支付，积分待入账",
      refunded: "已核实，订单已退款",
    };
    show("info", messages[settlement_status] || "已核实，暂未确认支付完成");
    await refresh();
  } catch (e) {
    show("warn", e instanceof Error ? e.message : "核实失败");
    await refresh();
  } finally {
    syncing.value = "";
  }
}
usePageRefresh(30_000, loading, () => {
  if (!syncing.value) void refresh();
});
</script>
<style scoped>
.payment-toolbar {
  flex-wrap: wrap;
  gap: 12px;
}
.payment-toolbar .search-box {
  min-width: 320px;
  flex: 1;
}
.payment-toolbar select {
  padding: 11px 12px;
  border: 1px solid var(--admin-line);
  border-radius: 8px;
  color: var(--admin-muted);
  background: var(--admin-surface);
  font-size: 13px;
}
.payment-subline {
  display: block;
  color: #919bab;
  font-size: 11px;
  margin-top: 6px;
  line-height: 1.7;
}
.payment-panel {
  overflow-x: auto;
}
.payment-money {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.payment-detail-row > td {
  padding: 0 !important;
}
.payment-detail {
  background: var(--admin-surface-soft);
  padding: 24px;
}
.payment-detail h3 {
  font-size: 14px;
  margin: 0 0 16px;
}
.payment-detail h3:not(:first-child) {
  margin-top: 24px;
}
.payment-attempt {
  background: var(--admin-surface);
  border: 1px solid var(--admin-line);
  border-radius: 10px;
  padding: 18px;
  margin: 12px 0;
}
.payment-attempt header {
  display: flex;
  align-items: center;
  gap: 20px;
  font-size: 13px;
}
.payment-attempt header button {
  margin-left: auto;
}
.payment-attempt dl {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin: 18px 0 0;
}
.payment-attempt dt {
  font-size: 11px;
  color: var(--admin-subtle);
  margin-bottom: 6px;
}
.payment-attempt dd {
  margin: 0;
  font-size: 12px;
  color: var(--admin-muted);
  overflow-wrap: anywhere;
}
.payment-warning {
  padding: 12px 16px;
  background: #352617;
  color: #aa622a;
  border-radius: 8px;
  font-size: 12px;
}
.payment-detail .admin-table {
  background: var(--admin-surface);
}
</style>
