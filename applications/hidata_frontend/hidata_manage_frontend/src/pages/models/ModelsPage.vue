<template>
  <section>
    <header class="page-header">
      <div><p class="eyebrow">AI 服务</p><h1>模型管理</h1><p class="page-description">管理从 www.aicrb.com 同步的模型，设置调用状态和用户可见性。</p></div>
      <div class="model-actions">
        <router-link class="ghost-btn" to="/biz/pricing">模型定价</router-link>
        <button type="button" class="primary-btn" :disabled="syncing || loading" @click="syncCatalog">
          {{ syncing ? '正在同步…' : '同步 www.aicrb.com 模型' }}
        </button>
      </div>
    </header>
    <AdminMetricStrip :items="pageMetrics" />
    <div class="admin-toolbar"><label class="search-box"><Search /><input v-model.trim="keyword" type="search" placeholder="搜索模型名称、编码或供应商" @keyup.enter="search" /></label></div>
    <div class="admin-panel model-catalog-panel">
      <table v-if="rows.length && !notFound" class="admin-table" :aria-busy="loading">
        <thead><tr><th>模型编码</th><th>名称</th><th>服务商</th><th>类型 / 输出</th><th>调用状态</th><th>前端显示</th><th>可用范围</th><th>操作</th></tr></thead>
        <tbody><tr v-for="model in rows" :key="model.code">
          <td class="cell">{{ crbDisplayText(model.code) }}</td><td class="cell">{{ crbDisplayText(model.name) }}</td><td class="cell">{{ crbDisplayText(model.provider_code) }}</td><td class="cell">{{ model.typeLabel }}</td>
          <td><span class="badge" :class="model.enabled ? 'badge--enabled' : 'badge--neutral'">{{ model.enabled ? '启用' : '禁用' }}</span></td>
          <td><span class="badge" :class="model.is_hidden ? 'badge--neutral' : 'badge--enabled'">{{ model.is_hidden ? '已隐藏' : '显示' }}</span></td>
          <td class="cell model-access-summary">{{ accessSummary(model) }}</td>
          <td class="admin-row-actions"><button class="ghost-btn" type="button" @click="onAccess(model)">用户可见性</button><button class="ghost-btn" type="button" :disabled="busyModels.has(model.code)" @click="onVisibility(model)">{{ model.is_hidden ? '显示' : '隐藏' }}</button><button class="ghost-btn" type="button" :disabled="busyModels.has(model.code)" @click="onToggle(model)">{{ model.enabled ? '禁用' : '启用' }}</button></td>
        </tr></tbody>
      </table>
      <AdminState v-else :loading="loading" :not-found="notFound" :error="crbDisplayText(error)" />
    </div>
    <div v-if="rows.length && !notFound && totalPages > 1" class="pagination-bar">
      <button :disabled="page <= 1 || loading" @click="changePage(page - 1)">上一页</button>
      <span>第 {{ page }} / {{ totalPages }} 页 · 共 {{ total }} 个模型</span>
      <button :disabled="page >= totalPages || loading" @click="changePage(page + 1)">下一页</button>
    </div>
    <Transition name="toast"><div v-if="toast" class="admin-toast" :class="toast.kind === 'warn' ? 'is-warn' : 'is-info'"><span>{{ crbDisplayText(toast.text) }}</span></div></Transition>

    <div v-if="accessOpen" class="admin-modal-mask" @click.self="closeAccess">
      <form class="admin-modal admin-modal--wide" @submit.prevent="submitAccess">
        <div class="admin-modal-head">
          <div><p class="eyebrow">模型权限</p><h3>用户可见性</h3><p>{{ crbDisplayText(accessTarget?.name) }} · {{ crbDisplayText(accessTarget?.code) }}</p></div>
          <button class="modal-close" type="button" aria-label="关闭" @click="closeAccess">×</button>
        </div>
        <div class="choice-chips model-access-mode">
          <label :class="{ active: accessMode === 'all' }"><input v-model="accessMode" type="radio" value="all" />全部用户可用</label>
          <label :class="{ active: accessMode === 'selected' }"><input v-model="accessMode" type="radio" value="selected" />仅指定用户可用</label>
          <label :class="{ active: accessMode === 'hidden' }"><input v-model="accessMode" type="radio" value="hidden" />对指定用户隐藏</label>
        </div>
        <template v-if="accessMode !== 'all'">
          <div class="admin-input-action model-user-search">
            <input v-model.trim="accessKeyword" type="search" placeholder="搜索登录账号或昵称" @keyup.enter.prevent="loadAccessUsers" />
            <button class="ghost-btn" type="button" :disabled="accessLoading" @click="loadAccessUsers">{{ accessLoading ? '搜索中…' : '搜索' }}</button>
          </div>
          <div class="model-user-list" :aria-busy="accessLoading">
            <label v-for="user in accessUsers" :key="user.id" :class="{ selected: selectedUserIds.includes(user.id) }">
              <input v-model="selectedUserIds" type="checkbox" :value="user.id" />
              <span><strong>{{ user.account }}</strong><small>{{ user.username || '未设置昵称' }} · #{{ user.id }}{{ user.disabled ? ' · 已禁用' : '' }}</small></span>
            </label>
            <p v-if="!accessUsers.length && !accessLoading">没有匹配的用户</p>
          </div>
          <small class="model-access-count">已选择 {{ selectedUserIds.length }} 位用户；{{ accessMode === 'hidden' ? '所选用户不会看到也无法调用该模型，其他用户可用。' : '未被选择的用户不会看到也无法调用该模型。' }}</small>
        </template>
        <p v-if="accessError" class="admin-form-error">{{ crbDisplayText(accessError) }}</p>
        <div class="admin-modal-actions"><button class="ghost-btn" type="button" :disabled="accessSaving" @click="closeAccess">取消</button><button class="primary-btn" type="submit" :disabled="accessSaving">{{ accessSaving ? '保存中…' : '保存权限' }}</button></div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { crbDisplayText, crbSearchTerm } from '@hidata/frontend-sdk/model-display'
import { computed, reactive, ref } from 'vue'
import { Search } from '@element-plus/icons-vue'
import AdminState from '../../components/AdminState.vue'
import AdminMetricStrip from '../../components/AdminMetricStrip.vue'
import { useAdminList, useAdminToast } from '../../composables/useAdminList'
import { syncRedBearHubModels, fetchAdminModels, fetchAdminUsers, toggleModel, setModelAccess, setModelVisibility, type AdminAiModel, type AdminUser } from '../../api/admin'

const {
  rows,
  total,
  totalPages,
  page,
  keyword,
  loading,
  notFound,
  error,
  search,
  changePage,
} = useAdminList((params) => fetchAdminModels({ ...params, keyword: crbSearchTerm(params.keyword) }), 50)
const { toast, show } = useAdminToast()
const syncing = ref(false)
async function syncCatalog() {
  if (syncing.value) return
  syncing.value = true
  try {
    const { count } = await syncRedBearHubModels()
    show('info', `同步完成，当前已启用 ${count} 个 www.aicrb.com 模型`)
    keyword.value = ''
    search()
  } catch (err) {
    show('warn', err instanceof Error ? err.message : 'www.aicrb.com 模型同步失败')
  } finally {
    syncing.value = false
  }
}

const busyModels = reactive(new Set<string>())
const pageMetrics = computed(() => [
  { label: '模型总数', value: total.value.toLocaleString(), hint: '已接入模型配置', tone: 'blue' as const },
  { label: '本页启用', value: rows.value.filter((model) => model.enabled).length, hint: '可被业务调用', tone: 'green' as const },
  { label: '本页停用', value: rows.value.filter((model) => !model.enabled).length, hint: '不会进入模型选择', tone: 'red' as const },
  { label: '服务商覆盖', value: new Set(rows.value.map((model) => model.provider_code).filter((code) => code && code !== '—')).size, hint: '本页关联服务商', tone: 'amber' as const },
])
async function onVisibility(model: AdminAiModel) {
  if (busyModels.has(model.code)) return
  busyModels.add(model.code)
  try {
    Object.assign(model, await setModelVisibility(model.code, !model.is_hidden))
    show('info', model.is_hidden ? '已从前端模型选择中隐藏' : '已恢复前端显示')
  } catch (err) { show('warn', err instanceof Error ? err.message : '操作失败') }
  finally { busyModels.delete(model.code) }
}
async function onToggle(model: AdminAiModel) {
  if (busyModels.has(model.code)) return
  busyModels.add(model.code)
  try {
    Object.assign(model, await toggleModel(model.code))
    show('info', model.enabled ? '已启用' : '已禁用')
  } catch (err) { show('warn', err instanceof Error ? err.message : '操作失败') }
  finally { busyModels.delete(model.code) }
}

const accessOpen = ref(false)
const accessTarget = ref<AdminAiModel | null>(null)
const accessMode = ref<'all' | 'selected' | 'hidden'>('all')
const accessKeyword = ref('')
const accessUsers = ref<AdminUser[]>([])
const selectedUserIds = ref<number[]>([])
const accessLoading = ref(false)
const accessSaving = ref(false)
const accessError = ref('')
function accessSummary(model: AdminAiModel) {
  const allowed = model.access_restricted ? `仅限：${model.allowed_users.map((user) => user.account).join('、') || '未匹配到可用用户'}` : '全部用户'
  return model.hidden_user_ids.length ? `${allowed}；隐藏：${model.hidden_users.map((user) => user.account).join('、') || model.hidden_user_ids.join('、')}` : allowed
}
function mergeAccessUsers(users: AdminUser[]) {
  const selected = [...(accessTarget.value?.allowed_users || []), ...(accessTarget.value?.hidden_users || [])].map((user) => ({ ...user, role: 'user', points_balance: 0, disabled: false }))
  return [...selected, ...users].filter((user, index, items) => items.findIndex((item) => item.id === user.id) === index)
}
async function loadAccessUsers() {
  accessLoading.value = true; accessError.value = ''
  try {
    const result = await fetchAdminUsers({ page: 1, pageSize: 100, keyword: accessKeyword.value })
    accessUsers.value = mergeAccessUsers(result.items)
  } catch (err) { accessError.value = err instanceof Error ? err.message : '用户列表加载失败' }
  finally { accessLoading.value = false }
}
function onAccess(model: AdminAiModel) {
  accessTarget.value = model
  accessMode.value = model.hidden_user_ids.length ? 'hidden' : model.access_restricted ? 'selected' : 'all'
  selectedUserIds.value = [...(accessMode.value === 'hidden' ? model.hidden_user_ids : model.allowed_user_ids)]
  accessKeyword.value = ''
  accessUsers.value = []
  accessError.value = ''
  accessOpen.value = true
  void loadAccessUsers()
}
function closeAccess() { if (!accessSaving.value) accessOpen.value = false }
async function submitAccess() {
  if (!accessTarget.value) return
  if (accessMode.value !== 'all' && !selectedUserIds.value.length) { accessError.value = '请至少选择一位用户。'; return }
  accessSaving.value = true; accessError.value = ''
  try {
    const updated = await setModelAccess(accessTarget.value.code, accessMode.value === 'selected' ? selectedUserIds.value : [], accessMode.value === 'hidden' ? selectedUserIds.value : [])
    Object.assign(accessTarget.value, updated)
    accessOpen.value = false
    show('info', updated.hidden_user_ids.length ? '已对指定用户隐藏模型' : updated.access_restricted ? '已限制为指定用户可用' : '已开放给全部用户')
  } catch (err) { accessError.value = err instanceof Error ? err.message : '权限保存失败' }
  finally { accessSaving.value = false }
}
</script>

<style scoped src="./models-page.css"></style>
