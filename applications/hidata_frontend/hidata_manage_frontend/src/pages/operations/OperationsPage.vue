<template>
  <main class="ops-page"><header><h1>运营中心</h1><p>渠道、优惠券、群组、问题单和服务商余额统一查看。</p></header><nav><button v-for="tab in tabs" :key="tab.key" :class="{active: active===tab.key}" @click="active=tab.key">{{ tab.label }}</button></nav>
  <p v-if="error" class="error">{{ error }} <button @click="load">重试</button></p>
  <section v-if="active==='groups'" class="panel"><h2>群组管理</h2><table><thead><tr><th>群组</th><th>成员</th><th>积分池</th><th>近7日分配</th><th>近30日消费</th></tr></thead><tbody><tr v-for="item in groups" :key="item.code"><td>{{ item.name }}<small>{{ item.code }}</small></td><td>{{ item.member_count }}</td><td>{{ item.points_pool }}</td><td>{{ item.allocated_last_7_days }}</td><td>{{ item.consumed_last_30_days }}</td></tr></tbody></table></section>
  <section v-else-if="active==='tickets'" class="panel"><h2>问题单</h2><table><thead><tr><th>用户</th><th>标题</th><th>优先级</th><th>状态</th><th>操作</th></tr></thead><tbody><tr v-for="item in tickets" :key="item.id"><td>{{ item.account }}</td><td>{{ item.subject }}<small>{{ item.description }}</small></td><td>{{ item.priority }}</td><td><select v-model="item.status"><option value="open">待处理</option><option value="processing">处理中</option><option value="resolved">已解决</option><option value="closed">已关闭</option></select></td><td><button @click="updateTicket(item)">保存</button></td></tr></tbody></table></section>
  <ProviderBalancesPage v-else-if="active==='balances'" />
  <section v-else class="panel"><h2>优惠券核销</h2><table><thead><tr><th>用户</th><th>优惠</th><th>门槛</th><th>有效期</th><th>订单</th></tr></thead><tbody><tr v-for="item in coupons" :key="item.id"><td>{{ item.account }}</td><td>¥{{ item.discount }}</td><td>¥{{ item.minimum }}</td><td>{{ new Date(item.expires_at).toLocaleDateString('zh-CN') }}</td><td>{{ item.order_no || '未使用' }}</td></tr></tbody></table></section>
  </main>
</template>
<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import ProviderBalancesPage from '../provider-balances/ProviderBalancesPage.vue'
import { adminFetch } from '../../services/adminAuth'
import { unwrap } from '../../api/admin'
const tabs = [{key:'coupons',label:'优惠券'}, {key:'groups',label:'群组'}, {key:'tickets',label:'问题单'}, {key:'balances',label:'供应商余额'}] as const
const active = ref<typeof tabs[number]['key']>('coupons'), error = ref(''), groups = ref<any[]>([]), tickets = ref<any[]>([]), coupons = ref<any[]>([])
async function get<T>(url: string) { return unwrap<T>(await adminFetch(url), '运营数据读取失败') }
async function load() { error.value=''; try { if(active.value==='groups') groups.value=(await get<{items:any[]}>('/api/admin/groups')).items; else if(active.value==='tickets') tickets.value=(await get<{items:any[]}>('/api/admin/support/tickets')).items; else if(active.value==='balances') return; else coupons.value=(await get<{items:any[]}>('/api/admin/coupons?limit=100')).items } catch(e){error.value=e instanceof Error?e.message:'加载失败'} }
async function updateTicket(item:any){ await adminFetch(`/api/admin/support/tickets/${item.id}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({status:item.status,reply:item.reply||''})}); await load() }

watch(active,load); onMounted(load)
</script>
<style scoped>.ops-page{padding:28px;max-width:1200px;margin:auto}.ops-page nav{display:flex;gap:8px;margin:20px 0}.ops-page nav button,.ops-page table button,.ops-page select{padding:8px 12px;border:1px solid #7775;border-radius:8px;background:transparent;color:inherit}.ops-page nav button.active{background:#bda77d;color:#171717}.panel{padding:20px;border:1px solid #7775;border-radius:14px;overflow:auto}.panel table{width:100%;border-collapse:collapse}.panel th,.panel td{padding:12px;border-bottom:1px solid #7773;text-align:left;white-space:nowrap}.panel small,.panel span{display:block;color:#999;white-space:normal}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-bottom:20px}.cards article{padding:18px;border:1px solid #7775;border-radius:12px}.cards article.warning{border-color:#e35d6a;background:#e35d6a12}.cards strong{display:block;font-size:28px;margin:8px 0}.error{color:#e35d6a}</style>
