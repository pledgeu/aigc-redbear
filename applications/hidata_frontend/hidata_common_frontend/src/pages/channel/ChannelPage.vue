<template>
  <main class="channel-page">
    <header>
      <a href="/home">← 返回创作首页</a>
      <h1>渠道推广记录</h1>
      <p>仅显示当前账号所属渠道。新充值每笔按实付金额的 5% 记录，人民币或积分结算待确认，不自动发放。</p>
    </header>
    <p v-if="mockEnabled">本地演示数据，不连接真实数据库。</p>
    <p v-if="error" role="alert">
      {{ error }} <button @click="load">重试</button>
    </p>
    <p v-if="!loading && !companies.length">
      当前账号没有关联渠道，请联系管理员配置收款归属。
    </p>
    <form v-if="companies.length" @submit.prevent="search">
      <label
        >公司
        <select v-model="company">
          <option v-for="item in companies" :key="item.code" :value="item.code">
            {{ item.company_name }}{{ item.enabled ? "" : "（已停用）" }}
          </option>
        </select></label
      ><label>月份 <input v-model="month" type="month" /></label
      ><button :disabled="loading">查询</button>
    </form>
    <section v-if="selected">
      <h2>{{ selected.company_name }}</h2>
      <div v-if="overview" class="group-overview"><div><span>成员数</span><strong>{{ overview.member_count }}</strong></div><div><span>班组积分池</span><strong>{{ overview.points_pool }}</strong></div><div><span>近7日分配</span><strong>{{ overview.allocated_last_7_days }}</strong></div><div><span>近30日消费</span><strong>{{ overview.consumed_last_30_days }}</strong></div></div>
      <a :href="selected.promotion_url" target="_blank" rel="noopener"
        >推广注册链接</a
      >
      <nav>
        <button
          @click="
            tab = 'members';
            search();
          "
        >
          注册成员</button
        ><button
          @click="
            tab = 'payments';
            search();
          "
        >
          付款与分成
        </button>
      </nav>
      <div class="channel-table">
        <table>
          <thead>
            <tr v-if="tab === 'members'">
                <th>姓名</th><th>手机号</th><th>账号</th>
              <th>注册时间</th>
              <th>会员</th>
              <th>可用积分</th><th>操作</th>
            </tr>
            <tr v-else>
              <th>账号 / 支付单</th>
              <th>实付</th>
              <th>已入账积分</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in rows" :key="item.payment_no || item.user_id">
              <template v-if="tab === 'members'"
                ><td>{{ item.username || item.account }}</td><td>{{ item.phone_masked || '—' }}</td><td>{{ item.account }}</td>
                <td>{{ item.registered_at }}</td>
                <td>{{ item.membership }}</td>
                <td>{{ item.balance }}</td><td><button v-if="tab === 'members'" @click="allocateUser = item.user_id">分配积分</button><button v-if="tab === 'members'" @click="showUsage(item.user_id)">使用流水</button></td></template
              ><template v-else
                ><td>{{ item.account }} / {{ item.payment_no }}</td>
                <td>{{ item.currency }} {{ item.amount }}</td>
                <td>{{ item.credited_points }}</td>
                <td>{{ item.status }}</td></template
              >
            </tr>
          </tbody>
        </table>
      </div>
      <form v-if="tab === 'members' && allocateUser" class="allocate-form" @submit.prevent="allocate">
        <strong>向用户 #{{ allocateUser }} 分配积分</strong><input v-model.number="allocation.amount" type="number" min="1" required placeholder="积分数量"><select v-model.number="allocation.validity_days"><option :value="30">30天有效</option><option :value="90">90天有效</option><option :value="365">1年有效</option></select><input v-model.trim="allocation.reason" maxlength="200" placeholder="分配原因（可选）"><button :disabled="loading">确认分配</button><button type="button" @click="allocateUser = 0">取消</button>
      </form>
      <p v-if="actionMessage" role="status">{{ actionMessage }}</p>
      <section v-if="usageUser" class="usage-panel"><h3>用户 #{{ usageUser }} 使用积分流水</h3><table><thead><tr><th>时间</th><th>任务</th><th>模型</th><th>消耗</th><th>状态</th></tr></thead><tbody><tr v-for="item in usageItems" :key="item.task_id"><td>{{ item.created_at }}</td><td>{{ crbDisplayText(item.title) }}</td><td>{{ crbDisplayText(item.model_name) }}</td><td>{{ item.cost_point }}</td><td>{{ item.status }}</td></tr></tbody></table></section>
      <p v-if="!rows.length && !loading">暂无符合条件的数据</p>
      <footer>
        <button :disabled="loading || offset === 0" @click="page(-30)">
          上一页</button
        ><span>共 {{ total }} 条</span
        ><button :disabled="loading || offset + 30 >= total" @click="page(30)">
          下一页
        </button>
      </footer>
      <template v-if="tab === 'payments'"
        ><p>
          待确认返佣计算值 ¥{{ report.pending_commission || "0.00" }} · 退款已取消 ¥{{
            report.cancelled_commission || "0.00"
          }}
        </p>
        <div class="channel-table">
          <table>
            <thead>
              <tr>
                <th>订单</th>
                <th>用户</th>
                <th>返佣计算值（元）</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in report.commission_items || []"
                :key="item.order_no"
              >
                <td>{{ item.order_no }}</td>
                <td>{{ item.account }}</td>
                <td>¥{{ item.amount }}</td>
                <td>{{ item.status }}</td>
              </tr>
            </tbody>
          </table>
        </div></template
      >
    </section>
  </main>
</template>
<script setup lang="ts">
import { crbDisplayText } from "@hidata/frontend-sdk/model-display";
import { computed, onMounted, ref } from "vue";
import {
  channelApi,
  type ChannelCompany,
  type ChannelReport,
} from "@/features/channel/api/channel-api";
import { mockEnabled } from "@/shared/config/runtime";
const companies = ref<ChannelCompany[]>([]),
  company = ref(""),
  month = ref(""),
  tab = ref("members"),
  offset = ref(0),
  loading = ref(false),
  error = ref("");
const report = ref<ChannelReport>({});
const overview = ref<any>();
const allocateUser = ref(0);
const allocation = ref({ amount: 100, validity_days: 30, reason: '' });
const actionMessage = ref('');
const usageUser = ref(0);
const usageItems = ref<any[]>([]);
const rows = computed(() => report.value.items || []),
  total = computed(() => report.value.total || 0),
  selected = computed(() =>
    companies.value.find((c) => c.code === company.value),
  );
let epoch = 0;
async function load() {
  const current = ++epoch;
  loading.value = true;
  error.value = "";
  report.value = {};
  try {
    const data = await channelApi<{ companies: ChannelCompany[] }>(
      "/api/channel/me",
    );
    if (current !== epoch) return;
    companies.value = data.companies;
    if (!companies.value.some((c) => c.code === company.value))
      company.value = companies.value[0]?.code || "";
    if (company.value) {
      overview.value = await channelApi<any>(`/api/channel/${encodeURIComponent(company.value)}/overview`);
      const value = await channelApi<ChannelReport>(
        `/api/channel/${encodeURIComponent(company.value)}/${tab.value}?${new URLSearchParams({ month: month.value, offset: String(offset.value), limit: "30" })}`,
      );
      if (current === epoch) report.value = value;
    }
  } catch (e) {
    if (current === epoch) {
      error.value = e instanceof Error ? e.message : "读取失败";
      report.value = {};
    }
  } finally {
    if (current === epoch) loading.value = false;
  }
}
async function allocate() {
  if (!company.value || !allocateUser.value) return;
  loading.value = true; actionMessage.value = '';
  try {
    await channelApi(`/api/channel/${encodeURIComponent(company.value)}/members/${allocateUser.value}/allocate`, { method: 'POST', body: JSON.stringify({ user_id: allocateUser.value, ...allocation.value }) } as any);
    actionMessage.value = '积分已分配'; allocateUser.value = 0; await load();
  } catch (e) { actionMessage.value = e instanceof Error ? e.message : '分配失败'; }
  finally { loading.value = false; }
}
async function showUsage(memberId: number) {
  if (!company.value) return;
  try { const result = await channelApi<{ items: any[] }>(`/api/channel/${encodeURIComponent(company.value)}/members/${memberId}/consumption`); usageUser.value = memberId; usageItems.value = result.items; } catch (e) { actionMessage.value = e instanceof Error ? e.message : '读取使用流水失败'; }
}
function search() {
  offset.value = 0;
  void load();
}
function page(delta: number) {
  offset.value = Math.max(0, offset.value + delta);
  void load();
}
onMounted(load);
</script>
<style scoped>
.channel-page {
  max-width: 1080px;
  margin: auto;
  padding: 32px 20px;
  line-height: 1.6;
}
.channel-page form,
.channel-page nav,
.channel-page footer {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin: 20px 0;
  align-items: center;
}
.channel-page button,
.channel-page select,
.channel-page input {
  padding: 8px 12px;
  border: 1px solid #7776;
  border-radius: 8px;
  background: transparent;
  color: inherit;
}
.channel-table {
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  min-width: 520px;
}
.usage-panel{margin-top:20px;padding:16px;border:1px solid #7775;border-radius:12px;overflow:auto}.usage-panel table{min-width:640px}
th,
td {
  padding: 12px;
  border-bottom: 1px solid #7775;
  text-align: left;
}
header a {
  color: inherit;
}
</style>
