<template>
  <section class="admin-panel routing-panel" aria-label="模型供应商路由">
    <header class="routing-header">
      <div><p class="eyebrow">模型路由</p><h2>首选优先，失败自动切备用</h2><p>为每个模型选择首选供应商，按顺序配置备用渠道；新任务优先使用首选。</p></div>
      <span class="badge badge--enabled">{{ families.filter(f => f.policy?.configured).length }} / {{ families.length }} 已配置</span>
    </header>
    <div class="routing-filters">
      <input v-model.trim="keyword" type="search" aria-label="搜索模型或供应商" placeholder="搜索模型、供应商或编码" />
      <select v-model="filter" aria-label="筛选路由状态"><option value="all">全部模型</option><option value="pending">尚未配置</option><option value="attention">需要关注</option><option value="round_robin">轮询路由</option></select>
    </div>
    <p v-if="loading" role="status">正在读取路由配置…</p>
    <div v-else-if="error" class="admin-form-error" role="alert">{{ error }} <button class="ghost-btn" type="button" @click="loadAll">重试</button></div>
    <div v-else class="routing-workspace">
      <nav class="routing-list" aria-label="模型家族">
        <button v-for="family in visibleFamilies" :key="family.code" type="button" :class="{ active: selected?.code === family.code }" :aria-pressed="selected?.code === family.code" @click="selectedCode = family.code">
          <strong>{{ family.name }}</strong><span>{{ family.policy?.routes.filter(r => r.available && family.enabled.includes(r.provider_code)).length || 0 }} 条配置可用渠道 · {{ family.strategy === 'round_robin' ? '轮询' : '首选 + 备用' }}</span>
          <small v-if="family.dirty">有未保存修改</small><small v-else-if="family.error">加载失败</small><small v-else-if="!family.policy?.configured">尚未配置</small>
        </button>
        <p v-if="!visibleFamilies.length" class="routing-empty">没有匹配的模型</p>
      </nav>
      <div v-if="selected" class="routing-detail">
        <header class="routing-detail-head"><div><h3>{{ selected.name }}</h3><p>{{ selected.code }}</p></div><div class="routing-refresh"><button v-if="selected.dirty" class="ghost-btn" type="button" :disabled="selected.saving || selected.loading" @click="resetDraft(selected)">撤销修改</button><button class="ghost-btn" type="button" :disabled="selected.saving || selected.loading" @click="reload(selected)">{{ selected.loading ? '读取中…' : '刷新状态' }}</button></div></header>
        <p v-if="selected.error" class="admin-form-error" role="alert">{{ selected.error }}</p>
        <template v-if="selected.policy">
          <p v-if="!supportsRoundRobin(selected)" class="routing-notice">当前后端仅支持优先级路由；升级后可启用智能轮询。</p>
          <fieldset :disabled="selected.saving || selected.loading">
            <legend class="sr-only">路由设置</legend>
            <div class="routing-strategies">
              <label :class="{ active: selected.strategy === 'priority' }"><input v-model="selected.strategy" type="radio" value="priority" @change="changed(selected)" /><span><strong>首选失败切备用</strong><small>优先首选供应商；确认可安全重试后，依次尝试备用 1、备用 2</small></span></label>
              <label :class="{ active: selected.strategy === 'round_robin' }"><input v-model="selected.strategy" type="radio" value="round_robin" :disabled="!supportsRoundRobin(selected)" @change="changed(selected)" /><span><strong>智能轮询</strong><small>在兼容渠道间轮流分配新任务，适合分摊流量</small></span></label>
            </div>
            <label v-if="supportsCooldown(selected)" class="routing-cooldown">故障冷却 <input v-model.number="selected.cooldown" type="number" min="0" max="3600" step="1" @input="changed(selected)" /> 秒 <small>暂时跳过异常渠道；0 表示关闭。</small></label>
            <p v-else-if="selected.strategy === 'priority'" class="routing-help">当前后端未声明首选渠道冷却能力，仍按已保存顺序执行失败回退。</p>
            <section class="routing-order-panel" aria-label="渠道调用顺序">
              <div class="routing-order-head"><strong>{{ selected.strategy === 'priority' ? '调用顺序' : '轮询及降级顺序' }}</strong><span>{{ selected.enabled.length }} 条已启用渠道</span></div>
              <ol class="routing-order"><li v-for="(route, index) in enabledRoutes(selected)" :key="route.provider_code"><span class="order-index">{{ index === 0 ? (selected.strategy === 'priority' ? '首选' : '起点') : `备用 ${index}` }}</span><strong>{{ route.provider_name }}</strong><small v-if="!route.available">当前不可用</small></li></ol>
              <p v-if="selected.enabled.length < 2" class="routing-notice">{{ selected.enabled.length ? '仅启用一个供应商，失败后没有备用渠道。请在下方启用至少一个备用供应商。' : '请先启用首选供应商，再添加备用渠道。' }}</p>
            </section>
            <div class="routing-channels">
              <article v-for="route in orderedRoutes(selected)" :key="route.provider_code" :class="{ 'channel-disabled': !selected.enabled.includes(route.provider_code) }">
                <div class="channel-heading"><label><input type="checkbox" :aria-label="`启用 ${route.provider_name}`" :checked="selected.enabled.includes(route.provider_code)" @change="toggle(selected, route.provider_code, $event)" /><strong>{{ route.provider_name }}</strong></label><span class="badge" :class="route.available ? 'badge--enabled' : 'badge--neutral'">{{ route.available ? '配置可用' : route.provider_available ? '模型未就绪' : '供应商未启用' }}</span></div>
                <div class="channel-role"><span :class="{ 'is-primary': selected.primary === route.provider_code }">{{ routeRole(selected, route.provider_code) }}</span><code>{{ route.provider_code }}</code></div>
                <p class="channel-model-label">{{ selected.name }} · 实际调用模型</p>
                <ul class="channel-models"><li v-for="(code, index) in route.model_codes || [route.model_code]" :key="code"><span>{{ code }}</span><small v-if="route.cooldown_seconds_by_mode?.[index] === null">健康状态暂不可读</small><small v-else-if="(route.cooldown_seconds_by_mode?.[index] || 0) > 0">冷却约 {{ route.cooldown_seconds_by_mode?.[index] }} 秒（刷新可更新）</small></li></ul>
                <label class="channel-primary"><input type="radio" :aria-label="`首选 ${route.provider_name}`" :name="`${selected.code}-primary`" :value="route.provider_code" :checked="selected.primary === route.provider_code" :disabled="!selected.enabled.includes(route.provider_code)" @change="setPrimary(selected, route.provider_code)" />{{ selected.strategy === 'round_robin' ? '设为轮询起点 / 降级首选' : '设为首选供应商' }}</label>
                <div v-if="selected.enabled.includes(route.provider_code) && selected.primary !== route.provider_code" class="channel-order-actions"><button class="ghost-btn" type="button" :aria-label="`将 ${route.provider_name} 提前`" :disabled="selected.enabled.indexOf(route.provider_code) <= 1" @click="moveBackup(selected, route.provider_code, -1)">↑ 提前</button><button class="ghost-btn" type="button" :aria-label="`将 ${route.provider_name} 后移`" :disabled="selected.enabled.indexOf(route.provider_code) === selected.enabled.length - 1" @click="moveBackup(selected, route.provider_code, 1)">↓ 后移</button></div>
              </article>
            </div>
          </fieldset>
          <p v-if="!selected.policy.configured" class="routing-notice">尚未保存策略，当前保持原模型渠道。选择渠道并保存后生效。</p>
          <p class="routing-help">备用只在同一模型家族内切换，跳过未启用、权限不符或不能保持当前生成规格的渠道。可将备用提前或后移调整顺序；切换供应商保留用户任务和原报价。</p>
          <p class="routing-help">已受理任务继续查询原供应商；无法确认是否受理的超时请求不会重复提交。配置可用代表已启用，并非真实调用已成功。</p>
          <footer class="routing-actions"><span role="status">{{ selected.saved ? '策略已保存，新任务生效' : selected.notice || (selected.dirty ? '有未保存的修改' : '当前配置已载入') }}</span><button class="primary-btn" type="button" :disabled="!canSave(selected)" @click="save(selected)">{{ selected.saving ? '保存中…' : '保存路由策略' }}</button></footer>
        </template>
      </div>
      <p v-else class="routing-empty">选择模型查看供应商策略</p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { hiModelName } from '@hidata/frontend-sdk/model-display'
import { fetchModelProviderRoute, fetchModelProviderRoutes, saveModelProviderRoute, type SeedanceProviderRoute, type RoutingStrategy, type ModelProviderRouteItem } from '../api/admin'
import { isNotFound } from '../composables/useAdminList'

type Family = { code: string; name: string; policy: SeedanceProviderRoute | null; enabled: string[]; primary: string; strategy: RoutingStrategy; cooldown: number; loading: boolean; saving: boolean; error: string; saved: boolean; dirty: boolean; notice: string }
// Compatibility discovery for backends released before the family-list endpoint.
const legacyFamilies = ['seedance2.5', 'seedance2.0', 'seedance2.0-fast', 'seedance2.0-mini', 'happywan', 'happywan-prime', 'wan3.0', 'kling4', 'image2', 'image2.5', 'nano-banana-2', 'nano-banana-pro', 'nano-banana-2-1', 'grok-image', 'grok-image-quality', 'grok-image-2-0', 'grok-video', 'grok-video-1-5', 'grok-video-1-5-lite', 'minimax-h3']
const families = ref<Family[]>([])
const selectedCode = ref('')
const keyword = ref('')
const filter = ref('all')
const loading = ref(true)
const error = ref('')
const visibleFamilies = computed(() => families.value.filter(f => {
  const text = [f.name, f.code, ...orderedRoutes(f).flatMap(r => [r.provider_code, r.provider_name, ...(r.model_codes || [r.model_code])])].join(' ').toLowerCase()
  return text.includes(keyword.value.toLowerCase()) && (filter.value === 'all' || (filter.value === 'pending' && !f.policy?.configured) || (filter.value === 'round_robin' && f.strategy === 'round_robin') || (filter.value === 'attention' && (!!f.error || !f.policy?.routes.some(r => r.available && f.enabled.includes(r.provider_code)) || f.policy.routes.some(r => f.enabled.includes(r.provider_code) && r.cooldown_seconds_by_mode?.some(seconds => seconds === null || seconds > 0)))))
}))
const selected = computed(() => visibleFamilies.value.find(f => f.code === selectedCode.value) || visibleFamilies.value[0])
function supportsRoundRobin(f: Family) { return !!f.policy?.supported_strategies?.includes('round_robin') }
function supportsCooldown(f: Family) { return f.strategy === 'round_robin' || !!f.policy?.supported_features?.includes('priority_cooldown') }
function supportsPolicyOptions(f: Family) { return !!f.policy?.strategy || !!f.policy?.supported_strategies?.length || !!f.policy?.supported_features?.includes('priority_cooldown') }
function changed(f: Family) { f.dirty = true; f.saved = false; f.notice = '' }
function providerOrder(f: Family) { return [...new Set([f.primary, ...f.enabled].filter(code => code && f.enabled.includes(code)))] }
function enabledRoutes(f: Family): ModelProviderRouteItem[] {
  const routes = new Map((f.policy?.routes || []).map(route => [route.provider_code, route]))
  return providerOrder(f).map(code => routes.get(code)).filter((route): route is ModelProviderRouteItem => !!route)
}
function orderedRoutes(f: Family) {
  // Keep enabled drafts and saved routes visible even during a status refresh.
  const inactive = (f.policy?.routes || []).filter(route => {
    if (f.enabled.includes(route.provider_code)) return false
    return route.provider_code !== 'xiaojuzi' || route.enabled !== false || route.available !== false
      || f.policy?.enabled_provider_codes.includes(route.provider_code) || f.policy?.primary_provider_code === route.provider_code
  })
  return [...enabledRoutes(f), ...inactive]
}
function routeRole(f: Family, code: string) {
  const index = providerOrder(f).indexOf(code)
  return index < 0 ? '未启用' : index === 0 ? (f.strategy === 'priority' ? '首选供应商' : '轮询起点') : `备用 ${index}`
}
function setPrimary(f: Family, code: string) {
  if (!f.enabled.includes(code)) return
  f.primary = code; f.enabled = providerOrder(f); changed(f)
}
function moveBackup(f: Family, code: string, direction: -1 | 1) {
  const order = providerOrder(f), index = order.indexOf(code), target = index + direction
  if (index <= 0 || target <= 0 || target >= order.length) return
  ;[order[index], order[target]] = [order[target]!, order[index]!]
  f.enabled = order; changed(f)
}
function resetDraft(f: Family) { if (f.policy) apply(f, f.policy); f.error = ''; f.saved = false; f.notice = '' }
function apply(f: Family, policy: SeedanceProviderRoute) {
  f.policy = policy; f.name = hiModelName(policy.display_name); f.enabled = [...policy.enabled_provider_codes]; f.primary = policy.primary_provider_code
  if (!f.enabled.includes(f.primary)) f.primary = f.enabled[0] || ''
  f.enabled = providerOrder(f)
  f.strategy = policy.strategy || 'priority'; f.cooldown = policy.cooldown_seconds ?? 60; f.dirty = false; f.notice = ''
}
function newFamily(code: string): Family { return { code, name: hiModelName(code), policy: null, enabled: [], primary: '', strategy: 'priority', cooldown: 60, loading: false, saving: false, error: '', saved: false, dirty: false, notice: '' } }
function toggle(f: Family, code: string, event: Event) {
  f.enabled = (event.target as HTMLInputElement).checked ? [...new Set([...f.enabled, code])] : f.enabled.filter(value => value !== code)
  if (!f.enabled.includes(f.primary)) f.primary = f.enabled[0] || ''
  f.enabled = providerOrder(f)
  changed(f)
}
function canSave(f: Family) { return !f.loading && !f.saving && !!f.primary && f.enabled.includes(f.primary) && Number.isInteger(f.cooldown) && f.cooldown >= 0 && f.cooldown <= 3600 && !!f.policy?.routes.some(r => r.available && f.enabled.includes(r.provider_code)) }
async function save(f: Family) {
  if (!canSave(f)) return
  f.saving = true; f.error = ''; f.saved = false
  const input = { enabled_provider_codes: providerOrder(f), primary_provider_code: f.primary, ...(supportsPolicyOptions(f) ? { strategy: f.strategy, cooldown_seconds: f.cooldown } : {}) }
  try { apply(f, await saveModelProviderRoute(f.code, input)); f.saved = true }
  catch (err) { f.error = err instanceof Error ? err.message : '策略保存失败' }
  finally { f.saving = false }
}
async function reload(f: Family) {
  f.loading = true; f.error = ''; f.saved = false
  try {
    const policy = await fetchModelProviderRoute(f.code)
    if (f.dirty) { f.policy = policy; f.notice = '状态已刷新，未保存修改已保留' }
    else { apply(f, policy); f.notice = '渠道状态已刷新' }
  }
  catch (err) { f.error = err instanceof Error ? err.message : '策略加载失败' }
  finally { f.loading = false }
}
async function loadAll() {
  loading.value = true; error.value = ''
  try {
    try { families.value = (await fetchModelProviderRoutes()).map(policy => { const f = newFamily(policy.family_code); apply(f, policy); return f }) }
    catch (err) {
      if (!isNotFound(err)) throw err
      families.value = legacyFamilies.map(newFamily)
      await Promise.all(families.value.map(reload))
    }
    selectedCode.value = families.value[0]?.code || ''
  } catch (err) { error.value = err instanceof Error ? err.message : '路由加载失败' }
  finally { loading.value = false }
}
onMounted(loadAll)
</script>

<style scoped>
.routing-panel{padding:24px;margin-bottom:20px}.routing-header,.routing-detail-head,.routing-actions,.channel-heading{display:flex;align-items:center;justify-content:space-between;gap:16px}.routing-header h2{margin:4px 0;font-size:22px}.routing-header p,.routing-detail-head p,.routing-help{color:var(--text-muted, #999);font-size:13px;line-height:1.65}.routing-filters{display:flex;gap:12px;margin:22px 0}.routing-filters input{flex:1;min-width:0}.routing-filters input,.routing-filters select,.routing-cooldown input{padding:10px 12px;border:1px solid var(--border-color, rgba(255,255,255,.12));border-radius:8px;color:inherit;background:transparent;font:inherit}.routing-workspace{display:grid;grid-template-columns:250px minmax(0,1fr);gap:24px}.routing-list{max-height:760px;overflow:auto;padding-right:12px;border-right:1px solid var(--border-color, rgba(255,255,255,.12))}.routing-list button{display:block;width:100%;padding:13px;text-align:left;border:1px solid transparent;border-radius:10px;background:transparent;color:inherit;cursor:pointer;margin-bottom:6px}.routing-list button.active,.routing-strategies label.active{background:color-mix(in srgb,#547bf3 9%,transparent);border-color:#547bf3}.routing-list strong,.routing-list span,.routing-list small{display:block}.routing-list span{font-size:12px;color:var(--text-muted, #999);margin-top:6px}.routing-list small{margin-top:5px;color:#b7832c}.routing-detail{min-width:0}.routing-detail h3{margin:0;font-size:20px}.routing-detail-head{margin-bottom:18px}.routing-detail-head p{margin:5px 0 0}.routing-detail fieldset{border:0;margin:0;padding:0;min-width:0}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}.routing-strategies{display:grid;grid-template-columns:1fr 1fr;gap:12px}.routing-strategies label{display:flex;gap:8px;align-items:flex-start;padding:14px;border:1px solid var(--border-color, rgba(255,255,255,.12));border-radius:10px}.routing-strategies small{display:block;color:var(--text-muted, #999);line-height:1.6;margin-top:5px}.routing-cooldown{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin-top:16px;font-size:13px}.routing-cooldown input{width:82px}.routing-cooldown small{color:var(--text-muted, #999)}.routing-channels{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-top:18px}.routing-channels article{border:1px solid var(--border-color, rgba(255,255,255,.12));border-radius:10px;padding:16px}.channel-heading label{display:flex;align-items:center;gap:8px}.channel-heading .badge{white-space:nowrap}.routing-channels code{display:block;color:var(--text-muted, #999);font-size:12px;margin:10px 0}.channel-models{list-style:none;padding:0;margin:8px 0 14px;font-size:12px;overflow-wrap:anywhere}.channel-models li+li{margin-top:6px}.channel-models small{display:block;color:#b7832c;margin-top:4px}.channel-primary{font-size:12px;display:flex;gap:7px;align-items:center}.channel-disabled{opacity:.58}.routing-notice{background:color-mix(in srgb,#d99b32 9%,transparent);border:1px solid color-mix(in srgb,#d99b32 35%,transparent);border-radius:8px;padding:12px;font-size:13px;line-height:1.6}.routing-actions{padding-top:18px;margin-top:18px;border-top:1px solid var(--border-color, rgba(255,255,255,.12));font-size:13px}.routing-actions span{color:var(--text-muted, #999)}.routing-empty{padding:24px;color:var(--text-muted, #999)}@media(max-width:1100px){.routing-workspace{grid-template-columns:210px minmax(0,1fr)}.routing-channels,.routing-strategies{grid-template-columns:1fr}}@media(max-width:760px){.routing-panel{padding:16px}.routing-workspace{grid-template-columns:1fr}.routing-list{display:flex;gap:8px;max-height:180px;border-right:0;border-bottom:1px solid var(--border-color, rgba(255,255,255,.12));padding:0 0 12px}.routing-list button{min-width:190px}.routing-header{align-items:flex-start}.routing-filters{flex-wrap:wrap}.routing-filters input{flex-basis:100%}.routing-actions{flex-wrap:wrap}}

.routing-refresh{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:8px}.routing-order-panel{margin-top:20px;padding:15px;border:1px solid var(--border-color,rgba(255,255,255,.12));border-radius:10px}.routing-order-head{display:flex;justify-content:space-between;gap:12px;font-size:13px}.routing-order-head>span{color:var(--text-muted,#999)}.routing-order{list-style:none;padding:0;margin:12px 0 0;display:flex;flex-wrap:wrap;gap:8px}.routing-order li{display:flex;gap:7px;align-items:center;flex-wrap:wrap;padding:8px 10px;background:color-mix(in srgb,#547bf3 8%,transparent);border-radius:7px;font-size:12px}.routing-order li+li:before{content:'→';color:var(--text-muted,#999)}.routing-order small{color:#c99a49}.order-index{color:#86a4ff}.channel-role{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:12px 0;color:var(--text-muted,#999);font-size:12px}.channel-role .is-primary{color:#86a4ff}.channel-role code{margin:0}.channel-model-label{font-size:12px;color:var(--text-muted,#999);margin:12px 0 7px}.channel-order-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}.channel-order-actions .ghost-btn{font-size:12px;padding:6px 10px}.channel-heading{align-items:flex-start;flex-wrap:wrap}.routing-detail-head>div:first-child{min-width:0}.routing-detail-head h3{overflow-wrap:anywhere}@media(max-width:760px){.routing-detail-head{align-items:flex-start;flex-wrap:wrap}.routing-order{display:grid;grid-template-columns:1fr}.routing-order li+li:before{content:'↓'}.channel-order-actions .ghost-btn{min-height:36px}.routing-refresh{justify-content:flex-start}}
</style>
