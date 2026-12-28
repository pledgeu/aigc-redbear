<template>
  <section>
    <header class="page-header"><div><p class="eyebrow">用户管理</p><h1>内部员工</h1><p class="page-description">名单内账号无需会员即可使用无限制云存储。移出后恢复原有会员存储额度，已有文件保留。</p></div></header>
    <form class="admin-toolbar" @submit.prevent="add">
      <label class="search-box"><input v-model.trim="account" aria-label="添加员工账号" placeholder="输入已有账号" required maxlength="128" /></label>
      <button class="primary-btn" :disabled="busy || !account">加入内部员工</button>
    </form>
    <form class="admin-toolbar" @submit.prevent="search"><label class="search-box"><input v-model.trim="keyword" aria-label="搜索内部员工" placeholder="搜索账号或昵称" /></label><button class="ghost-btn" :disabled="busy">搜索 / 刷新</button></form>
    <p v-if="message" role="status">{{ message }}</p><p v-if="error" role="alert" class="admin-form-error">{{ error }}</p>
    <div class="admin-panel"><table class="admin-table" :aria-busy="busy"><thead><tr><th>ID</th><th>账号</th><th>昵称</th><th>存储权益</th><th>账号状态</th><th>操作</th></tr></thead><tbody><tr v-for="user in rows" :key="user.id"><td>{{ user.id }}</td><td>{{ user.account }}</td><td>{{ user.username || '—' }}</td><td>无限制存储</td><td>{{ user.status === 1 ? '正常' : '已停用' }}</td><td><button class="ghost-btn danger" :disabled="busy" @click="remove(user.account)">移出名单</button></td></tr></tbody></table><p v-if="!busy && !rows.length">暂无内部员工</p></div>
    <div class="pagination-bar"><button :disabled="busy || page <= 1" @click="page--; load()">上一页</button><span>第 {{ page }} 页 · 共 {{ total }} 人</span><button :disabled="busy || page * 20 >= total" @click="page++; load()">下一页</button></div>
  </section>
</template>
<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { adminFetch } from '../services/adminAuth'
import { unwrap } from '../api/admin'
type Staff = { id: number; account: string; username: string; status: number }
const rows = ref<Staff[]>([]), total = ref(0), page = ref(1), keyword = ref(''), account = ref(''), busy = ref(false), error = ref(''), message = ref('')
async function fetchRows() {
  const query = new URLSearchParams({ keyword: keyword.value, offset: String((page.value-1)*20), limit: '20' })
  const data = await unwrap<{items: Staff[]; total: number}>(await adminFetch('/api/admin/users/internal-staff?'+query), '读取内部员工失败')
  rows.value = data.items; total.value = data.total
}
async function load() { busy.value = true; error.value = ''; try { await fetchRows() } catch(e) { error.value = e instanceof Error ? e.message : '读取失败' } finally { busy.value = false } }
function search() { page.value = 1; void load() }
async function change(name: string, enabled: boolean) {
  busy.value = true; error.value = ''; message.value = ''
  try {
    await unwrap(await adminFetch('/api/admin/users/internal-staff', { method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({account:name, enabled}) }), '更新员工名单失败')
    message.value = enabled ? `${name} 已加入内部员工，无限制存储已生效` : `${name} 已移出名单，恢复原有存储额度`
    account.value = ''; page.value = 1; await fetchRows()
  } catch(e) { error.value = e instanceof Error ? e.message : '操作失败' } finally { busy.value = false }
}
function add() { void change(account.value, true) }
function remove(name: string) { if (window.confirm(`将 ${name} 移出内部员工名单？已有文件保留，后续写入受原有存储额度限制。`)) void change(name, false) }
onMounted(load)
</script>
