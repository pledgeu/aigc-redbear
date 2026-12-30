<template>
  <div class="group-console">
    <aside class="group-sidebar">
      <a class="group-brand" href="/group"><span>学校 / 企业控制台</span></a>
      <p class="nav-caption">工作台</p>
      <button class="nav-item active" @click="search"><User /><span>用户管理</span></button>
      <button class="nav-item" :disabled="!selected" @click="copyInvitation"><Link /><span>复制推广链接</span></button>
      <a class="nav-item" href="/channel"><DataLine /><span>充值与推广记录</span></a>
      <div class="sidebar-profile"><span class="avatar">{{ (selected?.company_name || 'H').slice(0, 1) }}</span><div><strong>{{ selected?.company_name || '群组管理' }}</strong><small>专属管理账号</small></div></div>
    </aside>
    <div class="group-workspace">
      <header class="group-topbar"><span>管理控制台 <i>/</i> <strong>用户管理</strong></span><div class="topbar-actions"><LanguageSwitcher /><button class="ghost-btn" @click="logout">退出登录</button></div></header>
      <main class="group-main">
        <header class="page-header"><div><p class="eyebrow">用户管理</p><h1>用户管理</h1><p class="page-description">查看旗下用户、积分资产与使用情况</p></div><button class="refresh-btn" :disabled="loading" @click="load"><Refresh :class="{ spinning: loading }" />刷新</button></header>
        <div v-if="companies.length > 1" class="company-picker"><label>当前群组 <select v-model="company" :disabled="loading" @change="changeCompany"><option v-for="item in companies" :key="item.code" :value="item.code">{{ item.company_name }}</option></select></label></div>
        <section class="module-metrics" aria-label="页面关键指标"><article class="is-blue"><span>旗下用户</span><strong>{{ format(overview?.member_count) }}</strong><small>已入组用户</small></article><article class="is-green"><span>可分配积分</span><strong>{{ format(overview?.points_pool) }}</strong><small>学校 / 企业账户可用余额</small></article><article class="is-amber"><span>近 7 日分配</span><strong>{{ format(overview?.allocated_last_7_days) }}</strong><small>发放给旗下用户的积分</small></article><article><span>近 30 日消耗</span><strong>{{ format(overview?.consumed_last_30_days) }}</strong><small>旗下用户积分消耗</small></article></section>
        <form class="admin-toolbar" @submit.prevent="search"><label class="search-box"><Search /><input v-model.trim="keyword" type="search" aria-label="搜索账号或昵称" placeholder="搜索账号或昵称" /></label><select v-model="status" aria-label="账号状态" @change="search"><option value="all">全部状态</option><option value="active">正常</option><option value="disabled">已禁用</option></select><button class="ghost-btn" :disabled="loading">查询</button><button class="primary-btn" type="button" :disabled="!selected" @click="copyInvitation"><Link />邀请用户</button></form>
        <p v-if="notice" role="status" class="status-notice">{{ notice }}</p>
        <p v-if="error" role="alert" class="admin-form-error">{{ error }} <button class="ghost-btn" @click="load">重试</button></p>
        <div class="admin-panel user-table-panel" :aria-busy="loading">
          <table v-if="rows.length" class="admin-table"><thead><tr><th>ID</th><th>账号</th><th>昵称</th><th>手机号</th><th>积分余额</th><th>状态</th><th>注册时间</th><th>最后登录</th><th>操作</th></tr></thead><tbody><tr v-for="user in rows" :key="user.user_id"><td>#{{ user.user_id }}</td><td class="cell">{{ user.account }}</td><td class="cell">{{ user.username || '—' }}</td><td>{{ user.phone_masked || '—' }}</td><td class="points-value">{{ format(user.balance) }}</td><td><span class="badge" :class="user.account_status === 2 ? 'badge--disabled' : user.status === 'pending' ? 'badge--pending' : 'badge--enabled'">{{ stateLabel(user) }}</span></td><td class="date-cell">{{ date(user.registered_at) }}</td><td class="date-cell">{{ date(user.last_login_at) }}</td><td class="admin-row-actions"><button class="ghost-btn" @click="openDetail(user)">查看详情</button><button class="ghost-btn" :disabled="user.account_status === 2 || user.status === 'pending'" @click="openDetail(user, 'allocate')">分配积分</button><button class="ghost-btn" @click="openDetail(user, 'usage')">积分消耗</button></td></tr></tbody></table>
          <div v-else class="empty-state" role="status"><User /><strong>{{ loading ? '正在读取用户…' : companies.length ? '暂无符合条件的用户' : '当前账号没有可管理的群组' }}</strong><p>{{ companies.length ? '用户通过邀请码完成绑定后，会出现在这里。' : '请使用学校或企业专属账号登录。' }}</p></div>
        </div>
        <footer class="pagination-bar"><span>共 {{ total }} 条</span><div><label>每页 <select v-model.number="pageSize" aria-label="每页条数" @change="search"><option :value="20">20</option><option :value="30">30</option><option :value="50">50</option></select> 条</label><button :disabled="page <= 1 || loading" @click="changePage(-1)">上一页</button><span>第 {{ page }} / {{ Math.max(1, Math.ceil(total / pageSize)) }} 页</span><button :disabled="page * pageSize >= total || loading" @click="changePage(1)">下一页</button></div></footer>
      </main>
    </div>
    <dialog ref="detailDialog" class="admin-modal" aria-labelledby="group-detail-title" @close="closeDetail" @click="onBackdrop">
      <div class="admin-modal-head"><div><p class="eyebrow">用户档案</p><h2 id="group-detail-title">{{ detail?.username || '用户详情' }}</h2><p>{{ detail?.account || '正在读取用户资料' }}</p></div><button class="modal-close" aria-label="关闭用户详情" @click="detailDialog?.close()">×</button></div>
      <p v-if="detailLoading" role="status">正在同步资料与积分流水…</p><p v-if="detailError" class="admin-form-error" role="alert">{{ detailError }}</p>
      <template v-if="detail">
        <div class="user-detail-summary"><span class="avatar">{{ (detail.username || detail.account).slice(0, 1) }}</span><div class="user-detail-identity"><strong>{{ detail.username }}</strong><span>#{{ detail.user_id }} · {{ detail.role === 'admin' ? '管理员' : '普通用户' }}</span></div><div class="user-detail-balance"><small>可用积分</small><strong>{{ format(detail.balance) }}</strong><span>冻结 {{ format(detail.frozen_balance) }}</span></div></div>
        <div class="user-points-overview"><div><span>累计充值积分</span><strong>{{ format(detail.total_recharged_points) }}</strong></div><div><span>累计消耗积分</span><strong>{{ format(detail.total_consumed_points) }}</strong><small>{{ detail.consumed_task_count }} 个成功任务实际结算</small></div></div>
        <dl class="user-detail-grid"><div><dt>手机号</dt><dd>{{ detail.phone_masked || '—' }}</dd></div><div><dt>账号状态</dt><dd>{{ stateLabel(detail) }}</dd></div><div><dt>创建时间</dt><dd>{{ date(detail.registered_at) }}</dd></div><div><dt>入组时间</dt><dd>{{ date(detail.joined_at) }}</dd></div><div><dt>最后登录</dt><dd>{{ date(detail.last_login_at) }}</dd></div></dl>
        <nav class="detail-tabs" aria-label="用户详情内容"><button :class="{ active: detailTab === 'transactions' }" @click="detailTab = 'transactions'">积分流水</button><button :class="{ active: detailTab === 'allocate' }" @click="detailTab = 'allocate'">分配积分</button><button :class="{ active: detailTab === 'usage' }" @click="detailTab = 'usage'; loadUsage()">积分消耗</button></nav>
        <section v-if="detailTab === 'allocate'" class="points-adjust-card"><h3>分配用户积分</h3><p>从学校 / 企业账户的可用积分中分配，成功后双方记录流水。</p><div class="points-quick-actions"><button v-for="amount in [100, 500, 1000]" :key="amount" @click="allocation.amount = amount">+{{ amount }}</button></div><form class="points-adjust-form" @submit.prevent="allocate"><label>积分数量<input v-model.number="allocation.amount" type="number" min="1" :max="overview?.points_pool || 0" required :disabled="allocating" /></label><label>有效期<select v-model.number="allocation.validity_days" :disabled="allocating"><option :value="30">30 天</option><option :value="90">90 天</option><option :value="365">1 年</option></select></label><label class="full-field">分配原因<input v-model.trim="allocation.reason" maxlength="200" placeholder="填写分配原因（选填）" :disabled="allocating" /></label><p class="balance-preview">成员余额 {{ format(detail.balance) }} → {{ format((detail.balance || 0) + (allocation.amount || 0)) }} · 积分池剩余 {{ format((overview?.points_pool || 0) - (allocation.amount || 0)) }}</p><button class="primary-btn" :disabled="allocating || detail.account_status === 2 || detail.status === 'pending' || !allocation.amount || allocation.amount > (overview?.points_pool || 0)">{{ allocating ? '分配中…' : '确认分配' }}</button></form></section>
        <section v-else-if="detailTab === 'transactions'"><h3>最近积分流水</h3><div class="transaction-list"><div v-for="txn in detail.recent_transactions" :key="txn.id" class="transaction-row"><div><strong>{{ txn.description || '积分调整' }}</strong><small>{{ date(txn.created_at) }} · {{ txn.transaction_no }}</small></div><div :class="txn.change_amount >= 0 ? 'is-positive' : 'is-negative'"><strong>{{ txn.change_amount >= 0 ? '+' : '' }}{{ format(txn.change_amount) }}</strong><small>余额 {{ format(txn.balance_after) }}</small></div></div><p v-if="!detail.recent_transactions.length" class="empty-state">暂无积分流水</p></div></section>
        <section v-else><h3>模型调用与积分消耗</h3><p v-if="usageLoading" role="status">正在读取消耗记录…</p><div class="user-table-panel"><table class="admin-table"><thead><tr><th>时间</th><th>任务</th><th>模型</th><th>状态</th><th>消耗积分</th></tr></thead><tbody><tr v-for="item in usage" :key="item.task_id"><td>{{ date(item.created_at) }}</td><td>{{ crbDisplayText(item.title) }}</td><td>{{ crbDisplayText(item.model_name) }}</td><td>{{ taskStatus(item.status) }}</td><td>{{ format(item.cost_point) }}</td></tr><tr v-if="!usage.length && !usageLoading"><td colspan="5">暂无消耗记录</td></tr></tbody></table></div><div class="pagination-bar"><button :disabled="usageOffset === 0 || usageLoading" @click="usageOffset -= 20; loadUsage()">上一页</button><span>共 {{ usageTotal }} 条</span><button :disabled="usageOffset + 20 >= usageTotal || usageLoading" @click="usageOffset += 20; loadUsage()">下一页</button></div></section>
        <p v-if="actionMessage" role="status" class="status-notice">{{ actionMessage }}</p>
      </template>
    </dialog>
  </div>
</template>
<script setup lang="ts">
import { crbDisplayText } from "@hidata/frontend-sdk/model-display";
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import { User, Link, DataLine, Refresh, Search } from '@element-plus/icons-vue';
import LanguageSwitcher from '@hidata/frontend-sdk/language-switcher';
import { channelApi, type ChannelCompany, type ChannelRow } from '@/features/channel/api/channel-api';
import { logoutAuthSession } from '@/shared/api/auth';
type Overview = { member_count: number; points_pool: number; allocated_last_7_days: number; consumed_last_30_days: number };
type Transaction = { id: number; transaction_no: string; change_amount: number; balance_after: number; description: string; created_at: string };
type Detail = ChannelRow & { total_recharged_points: number; total_consumed_points: number; consumed_task_count: number; recent_transactions: Transaction[] };
type Usage = { task_id: string; title: string; model_name: string; status: string; cost_point: number; created_at: string };
const router = useRouter(), companies = ref<ChannelCompany[]>([]), company = ref(''), rows = ref<ChannelRow[]>([]), overview = ref<Overview>(), total = ref(0), keyword = ref(''), status = ref('all'), page = ref(1), pageSize = ref(20), loading = ref(false), error = ref(''), notice = ref('');
const selected = computed(() => companies.value.find(c => c.code === company.value));
const detailDialog = ref<HTMLDialogElement>(), detail = ref<Detail>(), detailLoading = ref(false), detailError = ref(''), detailTab = ref<'transactions'|'allocate'|'usage'>('transactions'), allocating = ref(false), actionMessage = ref(''), allocation = ref({ amount: 100, validity_days: 30, reason: '' });
const usage = ref<Usage[]>([]), usageOffset = ref(0), usageTotal = ref(0), usageLoading = ref(false);
let epoch = 0, detailEpoch = 0, usageEpoch = 0, disposed = false;
const format = (value?: number) => Number(value || 0).toLocaleString('zh-CN');
const date = (value?: string) => value ? new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) : '—';
const stateLabel = (user: ChannelRow) => user.account_status === 2 ? '已禁用' : user.status === 'pending' ? '待审核' : '正常';
const taskStatus = (value: string) => ({ success: '成功', failed: '失败', pending: '等待中', processing: '处理中', cancelled: '已取消' }[value] || value);
const base = () => `/api/channel/${encodeURIComponent(company.value)}`;
async function load() {
  const current = ++epoch; loading.value = true; error.value = '';
  try {
    const data = await channelApi<{ companies: ChannelCompany[] }>('/api/channel/me');
    if (current !== epoch || disposed) return;
    companies.value = data.companies;
    if (!companies.value.some(c => c.code === company.value)) company.value = companies.value[0]?.code || '';
    if (!company.value) { rows.value = []; total.value = 0; overview.value = undefined; return; }
    const params = new URLSearchParams({ keyword: keyword.value, status: status.value, offset: String((page.value - 1) * pageSize.value), limit: String(pageSize.value) });
    const [summary, result] = await Promise.all([channelApi<Overview>(`${base()}/overview`), channelApi<{ items: ChannelRow[]; total: number }>(`${base()}/members?${params}`)]);
    if (current !== epoch || disposed) return;
    overview.value = summary; rows.value = result.items; total.value = result.total;
  } catch (cause) { if (current === epoch && !disposed) { error.value = cause instanceof Error ? cause.message : '用户读取失败'; rows.value = []; total.value = 0; } }
  finally { if (current === epoch && !disposed) loading.value = false; }
}
function search() { page.value = 1; void load(); }
function changePage(delta: number) { page.value += delta; void load(); }
function changeCompany() { detailDialog.value?.close(); overview.value = undefined; rows.value = []; notice.value = ''; search(); }
function closeDetail() { detailEpoch++; usageEpoch++; detail.value = undefined; detailError.value = ''; actionMessage.value = ''; }
function onBackdrop(event: MouseEvent) { if (event.target === detailDialog.value && !allocating.value) { const box = detailDialog.value.getBoundingClientRect(); if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) detailDialog.value.close(); } }
async function readDetail(userId: number) { return channelApi<Detail>(`${base()}/members/${userId}`); }
async function openDetail(user: ChannelRow, tab: typeof detailTab.value = 'transactions') {
  const current = ++detailEpoch; usageEpoch++; detail.value = undefined; detailTab.value = tab; detailError.value = ''; actionMessage.value = ''; detailLoading.value = true; usage.value = []; usageOffset.value = 0; allocation.value = { amount: 100, validity_days: 30, reason: '' };
  await nextTick(); if (!detailDialog.value?.open) detailDialog.value?.showModal();
  try { const data = await readDetail(user.user_id); if (current !== detailEpoch || disposed) return; detail.value = data; if (tab === 'usage') void loadUsage(); }
  catch (cause) { if (current === detailEpoch && !disposed) detailError.value = cause instanceof Error ? cause.message : '详情读取失败'; }
  finally { if (current === detailEpoch && !disposed) detailLoading.value = false; }
}
async function allocate() {
  if (!detail.value || allocating.value) return;
  const userId = detail.value.user_id, code = company.value, current = detailEpoch; allocating.value = true; actionMessage.value = '';
  try {
    const result = await channelApi<{ balance: number }>(`${base()}/members/${userId}/allocate`, { method: 'POST', body: JSON.stringify({ user_id: userId, ...allocation.value }) });
    if (disposed || company.value !== code) return;
    notice.value = '积分分配成功。';
    if (current === detailEpoch && detail.value) { detail.value.balance = result.balance; actionMessage.value = '积分分配成功，余额与流水已更新。'; }
    await load();
    if (current === detailEpoch && !disposed) { const data = await readDetail(userId); if (current === detailEpoch && !disposed) detail.value = data; }
  } catch (cause) { if (current === detailEpoch && !disposed) actionMessage.value = cause instanceof Error ? cause.message : '积分分配失败'; }
  finally { allocating.value = false; }
}
async function loadUsage() {
  if (!detail.value) return; const current = ++usageEpoch; usageLoading.value = true; usage.value = [];
  try { const result = await channelApi<{ items: Usage[]; total: number }>(`${base()}/members/${detail.value.user_id}/consumption?offset=${usageOffset.value}&limit=20`); if (current === usageEpoch && !disposed) { usage.value = result.items; usageTotal.value = result.total; } }
  catch (cause) { if (current === usageEpoch && !disposed) detailError.value = cause instanceof Error ? cause.message : '消耗读取失败'; }
  finally { if (current === usageEpoch && !disposed) usageLoading.value = false; }
}
async function copyInvitation() { if (!selected.value) return; try { await navigator.clipboard.writeText(selected.value.promotion_url); notice.value = '推广链接已复制。'; } catch { notice.value = `推广链接：${selected.value.promotion_url}`; } }
async function logout() { try { await logoutAuthSession(); } finally { await router.replace('/login'); } }
onMounted(() => { document.title = '用户管理 · 学校控制台'; void load(); }); onBeforeUnmount(() => { disposed = true; epoch++; detailEpoch++; usageEpoch++; });
</script>
<style scoped src="./group-console.css"></style>
