<template>
  <section>
    <header class="page-header"><div><p class="eyebrow">财务中心</p><h1>模型定价</h1><p class="page-description">按模块和模型配置售价。保存后新任务立即生效，已提交任务保留原报价。</p></div><button class="ghost-btn" :disabled="loading" @click="load">刷新</button></header>
    <div class="pricing-note">提交前向 RedBear Hub 实时询价，完成后按实际回执结算。售价按成本倍数计算。</div>
    <div class="admin-toolbar"><select v-model="module" aria-label="选择定价模块" @change="load"><option v-for="(label, key) in modules" :key="key" :value="key">{{ label }}</option></select><input v-model="keyword" placeholder="搜索模型名称或编码" aria-label="搜索模型" /><button class="ghost-btn" @click="load">查询</button></div>
    <p v-if="error" class="admin-form-error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <div class="admin-panel pricing-table">
      <p v-if="loading">正在读取最新价格…</p>
      <table v-else class="admin-table"><thead><tr><th>模型</th><th>成本来源</th><th>计价规则</th><th>操作</th></tr></thead><tbody>
        <tr v-for="row in rows" :key="row.model_code"><td><strong>{{ row.name }}</strong><small>{{ row.model_code }} · {{ row.media_type }}</small></td><td><span class="badge badge--neutral">{{ row.cost_basis }}</span><small>{{ row.cost_source }}</small></td><td>成本 × {{ row.sale?.multiplier ?? 1 }}<small>{{ row.error || '提交前实时询价' }}</small></td><td><button class="ghost-btn" @click="edit(row)">修改定价</button></td></tr>
        <tr v-if="!rows.length"><td colspan="4">没有匹配的模型</td></tr>
      </tbody></table>
    </div>
    <div v-if="selected" class="admin-modal-mask" @click.self="close"><form class="admin-modal admin-modal--wide" role="dialog" aria-modal="true" aria-label="修改模型定价" @submit.prevent="save">
      <div class="admin-modal-head"><div><p class="eyebrow">{{ modules[module] }}</p><h3>{{ selected.name }}</h3><p>售价可独立于供应商成本调整，历史任务费用保持不变。</p></div><button type="button" class="modal-close" :disabled="saving" @click="close">×</button></div>
      <div class="admin-form-grid">
        <label class="admin-field">成本倍数
          <input v-model="multiplier" required type="number" min="0.0001" max="1000" step="any" />
        </label>
      </div>
      <p v-if="saveError" class="admin-form-error" role="alert">{{ saveError }}</p><div class="admin-modal-actions"><button type="button" class="ghost-btn" :disabled="saving" @click="close">取消</button><button class="primary-btn" :disabled="saving">{{ saving ? '保存中…' : '保存并立即生效' }}</button></div>
    </form></div>
  </section>
</template>
<script setup lang="ts">
import { onActivated, onMounted, ref } from 'vue'
import { fetchModulePricing, saveModulePricing, type ModulePricingRow } from '../../api/admin'
const modules = ref<Record<string, string>>({ canvas: '画布' })
const module = ref('canvas'), keyword = ref(''), rows = ref<ModulePricingRow[]>([]), loading = ref(false), error = ref(''), notice = ref('')
const selected = ref<ModulePricingRow | null>(null), saving = ref(false), saveError = ref('')
const multiplier = ref('1')
let sequence = 0
async function load() { const version = ++sequence; loading.value = true; error.value = ''; try { const data = await fetchModulePricing(module.value, keyword.value); if (version !== sequence) return; modules.value = data.modules; rows.value = data.items } catch (e) { if (version === sequence) { rows.value = []; error.value = e instanceof Error ? e.message : '价格读取失败' } } finally { if (version === sequence) loading.value = false } }
function edit(row: ModulePricingRow) {
  selected.value = row
  multiplier.value = String(row.sale?.multiplier ?? 1)
  saveError.value = ''
}
function close() { if (!saving.value) selected.value = null }
async function save() {
  if (!selected.value || saving.value) return
  saving.value = true
  saveError.value = ''
  try {
    await saveModulePricing(module.value, selected.value.model_code, {
      revision: selected.value.revision,
      sale: { mode: 'multiplier', multiplier: String(multiplier.value), unit_price_cny: null },
      cost_config: null,
    })
    selected.value = null
    notice.value = '价格已保存，新提交任务立即使用新价格。'
    await load()
  } catch (e) {
    saveError.value = e instanceof Error ? e.message : '保存失败'
  } finally {
    saving.value = false
  }
}
onMounted(load)
onActivated(() => { if (!loading.value && !selected.value) void load() })
</script>
<style scoped>
.admin-modal{max-height:88vh;overflow:auto}.pricing-note{background:rgba(20,100,180,.12);color:#91bcdf;border:1px solid rgba(40,135,210,.22);padding:16px 20px;border-radius:12px;line-height:1.7;margin-bottom:20px}.admin-toolbar{display:flex;gap:12px;margin:18px 0}.admin-toolbar input,.admin-toolbar select{padding:9px;border:1px solid #dce2eb;border-radius:8px}.pricing-table{overflow:auto}.pricing-table td{min-width:130px;max-width:340px}.pricing-table small{display:block;color:#78879b;line-height:1.6;margin-top:6px;overflow-wrap:anywhere}
</style>
