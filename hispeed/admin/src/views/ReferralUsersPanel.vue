<template>
  <section class="referral-users">
    <div class="ref-user-actions">
      <h3>{{ company.company_name }} · 推广注册用户</h3>
      <button class="ghost-btn" :disabled="busy" @click="loadUsers(0)">刷新</button>
    </div>
    <p>共 {{ users.total }} 位归属用户。金额为累计已支付人民币订单，不含未付款、已关闭和已退款订单；积分充值与会员购买分别统计。</p>
    <p v-if="error" class="admin-form-error" role="alert">{{ error }}</p>
    <p v-if="busy" role="status">正在加载…</p>
    <div class="ref-user-table" :aria-busy="busy">
      <table class="admin-table">
        <thead><tr><th>用户 / 账号</th><th>注册时间</th><th>积分余额 / 冻结</th><th>累计积分充值</th><th>累计会员购买</th><th>已支付订单</th><th>最近付款</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="user in users.items" :key="user.id">
            <td>{{ user.username || user.account }}<br /><small>#{{ user.id }} · {{ user.account }}{{ user.status === 1 ? '' : '（已停用）' }}</small></td>
            <td>{{ formatTime(user.created_at) }}</td>
            <td>{{ user.points_balance.toLocaleString() }}<br /><small>冻结 {{ user.frozen_points.toLocaleString() }}</small></td>
            <td>¥{{ user.recharge_amount }}</td><td>¥{{ user.plan_amount }}</td>
            <td>{{ user.paid_order_count }}</td><td>{{ formatTime(user.last_paid_at) }}</td>
            <td><button class="ghost-btn" :disabled="busy" @click="loadOrders(user, 0)">充值明细</button></td>
          </tr>
          <tr v-if="!busy && !users.items.length"><td colspan="8">该公司暂无推广注册用户</td></tr>
        </tbody>
      </table>
    </div>
    <div class="ref-user-actions">
      <button class="ghost-btn" :disabled="busy || offset === 0" @click="loadUsers(offset - 30)">上一页</button>
      <span>第 {{ Math.floor(offset / 30) + 1 }} 页</span>
      <button class="ghost-btn" :disabled="busy || offset + 30 >= users.total" @click="loadUsers(offset + 30)">下一页</button>
    </div>
    <div v-if="selectedUser" class="ref-user-orders">
      <div class="ref-user-actions"><h3>{{ selectedUser.account }} · 充值与会员订单（{{ orders.total }} 笔）</h3><button class="ghost-btn" :disabled="busy" @click="selectedUser = undefined">收起</button></div>
      <div class="ref-user-table"><table class="admin-table">
        <thead><tr><th>订单号</th><th>类型</th><th>订单金额</th><th>状态</th><th>创建时间</th><th>支付时间</th></tr></thead>
        <tbody>
          <tr v-for="order in orders.items" :key="order.order_no"><td>{{ order.order_no }}</td><td>{{ order.order_type === 'point_recharge' ? '积分充值' : '会员购买' }}</td><td>{{ order.currency }} {{ order.amount }}</td><td>{{ statusLabels[order.status] || order.status }}</td><td>{{ formatTime(order.created_at) }}</td><td>{{ formatTime(order.paid_at) }}</td></tr>
          <tr v-if="!orders.items.length"><td colspan="6">该用户暂无充值或会员订单</td></tr>
        </tbody>
      </table></div>
      <div class="ref-user-actions">
        <button class="ghost-btn" :disabled="busy || orderOffset === 0" @click="loadOrders(selectedUser, orderOffset - 20)">上一页</button>
        <span>第 {{ Math.floor(orderOffset / 20) + 1 }} 页</span>
        <button class="ghost-btn" :disabled="busy || orderOffset + 20 >= orders.total" @click="loadOrders(selectedUser, orderOffset + 20)">下一页</button>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { fetchReferralUsers, fetchReferralUserOrders, type ReferralCompany, type ReferralUser, type ReferralUserOrder } from '../api/admin'

const props = defineProps<{ company: ReferralCompany }>()
const users = ref<{ items: ReferralUser[]; total: number }>({ items: [], total: 0 })
const orders = ref<{ items: ReferralUserOrder[]; total: number }>({ items: [], total: 0 })
const selectedUser = ref<ReferralUser>()
const offset = ref(0), orderOffset = ref(0), busy = ref(false), error = ref('')
const statusLabels: Record<string, string> = { pending: '待支付', paid: '已支付', refunded: '已退款', closed: '已关闭', cancelled: '已取消', expired: '已过期', failed: '支付失败' }
const formatTime = (value: string | null) => value ? new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }) : '—'

async function loadUsers(nextOffset: number) {
  if (busy.value) return
  busy.value = true; error.value = ''
  try {
    const page = await fetchReferralUsers(props.company.code, nextOffset)
    users.value = page; offset.value = nextOffset; selectedUser.value = undefined
  } catch (e) { error.value = e instanceof Error ? e.message : '推广用户读取失败' }
  finally { busy.value = false }
}
async function loadOrders(user: ReferralUser, nextOffset: number) {
  if (busy.value) return
  busy.value = true; error.value = ''
  try {
    const page = await fetchReferralUserOrders(props.company.code, user.id, nextOffset)
    orders.value = page; orderOffset.value = nextOffset; selectedUser.value = user
  } catch (e) { error.value = e instanceof Error ? e.message : '充值订单读取失败' }
  finally { busy.value = false }
}
onMounted(() => loadUsers(0))
</script>

<style scoped>
.referral-users{border-top:1px solid #34383e;margin-top:24px;padding-top:16px}.ref-user-actions{display:flex;flex-wrap:wrap;align-items:center;gap:12px;margin:14px 0}.ref-user-actions h3{margin:0;flex:1}.referral-users p,.referral-users small{color:#8b98aa;line-height:1.7}.ref-user-table{overflow:auto}.ref-user-table th,.ref-user-table td{white-space:nowrap}.ref-user-orders{border:1px solid #34383e;border-radius:12px;margin-top:18px;padding:16px}
</style>
