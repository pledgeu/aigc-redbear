<template>
  <section>
    <header class="page-header">
      <div><p class="eyebrow">AI 服务</p><h1>模型管理</h1><p class="page-description">维护显示名称、前端可见性、调用状态与计价参数</p></div>
      <button class="primary-btn" type="button" @click="onCreate"><CirclePlus /><span>新增模型</span></button>
    </header>
    <AdminMetricStrip :items="pageMetrics" />
    <div class="model-view-tabs" role="group" aria-label="模型管理视图"><button type="button" :class="{ active: view === 'routes' }" :aria-pressed="view === 'routes'" @click="view = 'routes'">供应商路由</button><button type="button" :class="{ active: view === 'catalog' }" :aria-pressed="view === 'catalog'" @click="view = 'catalog'">模型目录</button></div>
    <ModelProviderRoutes v-show="view === 'routes'" />
    <div v-show="view === 'catalog'">
    <div class="admin-toolbar"><label class="search-box"><Search /><input v-model.trim="keyword" type="search" placeholder="搜索模型名称、编码或供应商" @keyup.enter="search" /></label></div>
    <div class="admin-panel model-catalog-panel">
      <table v-if="rows.length && !notFound" class="admin-table" :aria-busy="loading">
        <thead><tr><th>模型编码</th><th>名称</th><th>服务商</th><th>类型 / 输出</th><th>调用状态</th><th>前端显示</th><th>可用范围</th><th>操作</th></tr></thead>
        <tbody><tr v-for="model in rows" :key="model.code">
          <td class="cell">{{ model.code }}</td><td class="cell">{{ hiModelName(model.name) }}</td><td class="cell">{{ model.provider_code }}</td><td class="cell">{{ model.typeLabel }}</td>
          <td><span class="badge" :class="model.enabled ? 'badge--enabled' : 'badge--neutral'">{{ model.enabled ? '启用' : '禁用' }}</span></td>
          <td><span class="badge" :class="model.is_hidden ? 'badge--neutral' : 'badge--enabled'">{{ model.is_hidden ? '已隐藏' : '显示' }}</span></td>
          <td class="cell model-access-summary">{{ accessSummary(model) }}</td>
          <td class="admin-row-actions"><button class="ghost-btn" type="button" @click="onEdit(model)">编辑</button><button class="ghost-btn" type="button" @click="onAccess(model)">用户可见性</button><button class="ghost-btn" type="button" :disabled="busyModels.has(model.code)" @click="onVisibility(model)">{{ model.is_hidden ? '显示' : '隐藏' }}</button><button class="ghost-btn" type="button" :disabled="busyModels.has(model.code)" @click="onToggle(model)">{{ model.enabled ? '禁用' : '启用' }}</button><button class="ghost-btn danger" type="button" @click="onDelete(model)">删除</button></td>
        </tr></tbody>
      </table>
      <AdminState v-else :loading="loading" :not-found="notFound" :error="error" />
    </div>
    <div v-if="rows.length && !notFound && totalPages > 1" class="pagination-bar">
      <button :disabled="page <= 1 || loading" @click="changePage(page - 1)">上一页</button>
      <span>第 {{ page }} / {{ totalPages }} 页 · 共 {{ total }} 个模型</span>
      <button :disabled="page >= totalPages || loading" @click="changePage(page + 1)">下一页</button>
    </div>
    </div>
    <Transition name="toast"><div v-if="toast" class="admin-toast" :class="toast.kind === 'warn' ? 'is-warn' : 'is-info'"><span>{{ toast.text }}</span></div></Transition>

    <div v-if="formOpen" class="admin-modal-mask" @click.self="closeForm">
      <form class="admin-modal admin-modal--wide" @submit.prevent="submit">
        <div class="admin-modal-head">
          <div><p class="eyebrow">模型配置</p><h3>{{ editingCode ? '编辑模型' : '新增模型' }}</h3><p>显示名称会同步至 Canvas；模型编码保持不变，不影响已保存任务。</p></div>
          <button class="modal-close" type="button" aria-label="关闭" @click="closeForm">×</button>
        </div>
        <div class="admin-form-grid">
          <div class="admin-field"><label>模型编码 *</label><input v-model.trim="form.code" required :disabled="!!editingCode" placeholder="如 gpt-image-v1" /><small>仅建议使用字母、数字、横线、下划线和点。</small></div>
          <div class="admin-field"><label>显示名称 *</label><input v-model.trim="form.name" maxlength="100" required placeholder="如 Image2" /><small>预览：{{ hiModelName(form.name) || '…' }}</small></div>
          <div class="admin-field"><label>模型类型 *</label><select v-model="form.model_type" required><option disabled value="">请选择模型类型</option><option v-for="type in modelTypes" :key="type.value" :value="type.value">{{ type.label }}</option></select></div>
          <div class="admin-field"><label>服务商</label><select v-model="form.provider_code" :disabled="providersLoading"><option value="">不绑定服务商</option><option v-for="provider in providers" :key="provider.code" :value="provider.code">{{ provider.name }} · {{ provider.code }}{{ provider.enabled ? '' : '（已停用）' }}</option></select><small v-if="providersLoading">正在读取服务商…</small><small v-else-if="providerError" class="is-error">{{ providerError }}</small></div>
          <div class="admin-field admin-field--full"><label>输入类型</label><div class="choice-chips"><label v-for="type in capabilityTypes" :key="`in-${type.value}`" :class="{ active: form.input_types.includes(type.value) }"><input v-model="form.input_types" type="checkbox" :value="type.value" />{{ type.label }}</label></div></div>
          <div class="admin-field admin-field--full"><label>输出类型 *</label><div class="choice-chips"><label v-for="type in capabilityTypes" :key="`out-${type.value}`" :class="{ active: form.output_types.includes(type.value) }"><input v-model="form.output_types" type="checkbox" :value="type.value" />{{ type.label }}</label></div></div>
          <div class="admin-field admin-field--full"><label>默认参数（JSON 对象）</label><textarea v-model="form.default_params" rows="4" spellcheck="false" placeholder='{ "size": "1024x1024" }'></textarea></div>
          <div class="admin-field admin-field--full"><label>计价配置（JSON 对象）</label><textarea v-model="form.pricing_config" rows="4" spellcheck="false" placeholder='{ "price_per_unit": 0.01 }'></textarea></div>
        </div>
        <p v-if="formError" class="admin-form-error">{{ formError }}</p>
        <div class="admin-modal-actions"><button class="ghost-btn" type="button" :disabled="submitting" @click="closeForm">取消</button><button class="primary-btn" type="submit" :disabled="!canSubmit || submitting">{{ submitting ? '保存中…' : editingCode ? '保存修改' : '创建模型' }}</button></div>
      </form>
    </div>

    <div v-if="accessOpen" class="admin-modal-mask" @click.self="closeAccess">
      <form class="admin-modal admin-modal--wide" @submit.prevent="submitAccess">
        <div class="admin-modal-head">
          <div><p class="eyebrow">模型权限</p><h3>用户可见性</h3><p>{{ accessTarget?.name }} · {{ accessTarget?.code }}</p></div>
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
        <p v-if="accessError" class="admin-form-error">{{ accessError }}</p>
        <div class="admin-modal-actions"><button class="ghost-btn" type="button" :disabled="accessSaving" @click="closeAccess">取消</button><button class="primary-btn" type="submit" :disabled="accessSaving">{{ accessSaving ? '保存中…' : '保存权限' }}</button></div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { hiModelName } from '@hidata/frontend-sdk/model-display'
const view = ref<'routes' | 'catalog'>('routes')
import { CirclePlus, Search } from '@element-plus/icons-vue'
import AdminState from '../../components/AdminState.vue'
import AdminMetricStrip from '../../components/AdminMetricStrip.vue'
import ModelProviderRoutes from '../../components/ModelProviderRoutes.vue'
import { useAdminList, useAdminToast } from '../../composables/useAdminList'
import { createModel, deleteModel, fetchAdminModels, fetchAdminProviders, fetchAdminUsers, toggleModel, updateModel, setModelAccess, setModelVisibility, type AdminAiModel, type AdminAiProvider, type AdminUser } from '../../api/admin'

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
} = useAdminList((params) => fetchAdminModels(params), 50)
const { toast, show } = useAdminToast()
const busyModels = reactive(new Set<string>())
const pageMetrics = computed(() => [
  { label: '模型总数', value: total.value.toLocaleString(), hint: '已接入模型配置', tone: 'blue' as const },
  { label: '本页启用', value: rows.value.filter((model) => model.enabled).length, hint: '可被业务调用', tone: 'green' as const },
  { label: '本页停用', value: rows.value.filter((model) => !model.enabled).length, hint: '不会进入模型选择', tone: 'red' as const },
  { label: '服务商覆盖', value: new Set(rows.value.map((model) => model.provider_code).filter((code) => code && code !== '—')).size, hint: '本页关联服务商', tone: 'amber' as const },
])
const modelTypes = [{ value: 'image', label: '图像模型' }, { value: 'video', label: '视频模型' }, { value: 'audio', label: '音频模型' }, { value: 'text', label: '文本模型' }, { value: 'multimodal', label: '多模态模型' }]
const capabilityTypes = [{ value: 'text', label: '文本' }, { value: 'image', label: '图片' }, { value: 'video', label: '视频' }, { value: 'audio', label: '音频' }]
const providers = ref<AdminAiProvider[]>([])
const providersLoading = ref(false)
const providerError = ref('')
async function loadProviders() {
  if (providers.value.length || providersLoading.value) return
  providersLoading.value = true; providerError.value = ''
  try { providers.value = (await fetchAdminProviders({ page: 1, pageSize: 200, keyword: '' })).items }
  catch (err) { providerError.value = err instanceof Error ? err.message : '服务商列表加载失败' }
  finally { providersLoading.value = false }
}

const formOpen = ref(false)
const editingCode = ref('')
const submitting = ref(false)
const formError = ref('')
const form = reactive({ code: '', name: '', model_type: '', provider_code: '', input_types: [] as string[], output_types: [] as string[], default_params: '', pricing_config: '' })
const codePattern = /^[A-Za-z0-9][A-Za-z0-9._:/-]*$/
const canSubmit = computed(() => !!form.code && codePattern.test(form.code) && !!form.name && !!form.model_type && form.output_types.length > 0)
function resetForm() { Object.assign(form, { code: '', name: '', model_type: '', provider_code: '', input_types: [], output_types: [], default_params: '', pricing_config: '' }); formError.value = '' }
function onCreate() { editingCode.value = ''; resetForm(); formOpen.value = true; void loadProviders() }
function onEdit(model: AdminAiModel) { editingCode.value = model.code; Object.assign(form, { code: model.code, name: model.name, model_type: model.model_type, provider_code: model.provider_code === '—' ? '' : model.provider_code, input_types: [...model.input_types], output_types: [...model.output_types], default_params: model.default_params ? JSON.stringify(model.default_params, null, 2) : '', pricing_config: model.pricing_config ? JSON.stringify(model.pricing_config, null, 2) : '' }); formError.value = ''; formOpen.value = true; void loadProviders() }
function closeForm() { if (!submitting.value) formOpen.value = false }
function parseJsonObject(value: string, label: string): Record<string, unknown> | undefined {
  const text = value.trim(); if (!text) return undefined
  let parsed: unknown
  try { parsed = JSON.parse(text) } catch { throw new Error(`${label}不是合法的 JSON`) }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error(`${label}必须是 JSON 对象`)
  return parsed as Record<string, unknown>
}
async function submit() {
  formError.value = ''
  if (!canSubmit.value) { formError.value = !codePattern.test(form.code) ? '模型编码格式不正确。' : '请填写必填项，并至少选择一种输出类型。'; return }
  submitting.value = true
  try {
    const input = { code: form.code, name: hiModelName(form.name), model_type: form.model_type, provider_code: form.provider_code || undefined, input_types: [...form.input_types], output_types: [...form.output_types], default_params: parseJsonObject(form.default_params, '默认参数'), pricing_config: parseJsonObject(form.pricing_config, '计价配置') }
    if (editingCode.value) await updateModel(editingCode.value, input); else await createModel(input)
    formOpen.value = false; show('info', editingCode.value ? '模型修改已保存' : '模型创建成功'); void search()
  } catch (err) { formError.value = err instanceof Error ? err.message : '保存失败' } finally { submitting.value = false }
}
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
async function onDelete(model: AdminAiModel) { if (!window.confirm(`确定删除模型「${model.code}」吗？`)) return; try { await deleteModel(model.code); rows.value = rows.value.filter((item) => item.code !== model.code); total.value = Math.max(0, total.value - 1); show('info', '删除成功') } catch (err) { show('warn', err instanceof Error ? err.message : '删除失败') } }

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
