<template>
  <section>
    <header class="page-header"><div><p class="eyebrow">财务中心</p><h1>模型定价</h1><p class="page-description">按模块和模型配置售价。保存后新任务立即生效，已提交任务保留原报价。</p></div><button class="ghost-btn" :disabled="loading" @click="load">刷新</button></header>
    <div class="pricing-note">AI工坊视频统一按已选渠道最高成本 × 1.6。其他画布视频默认：Seedance 保持原价，其余按成本 × 1.5。每张图片独立计费，无首 5 张优惠、无免费重抽。成本为当前模型配置值，来源标记为“effective”的可能包含旧计费折算，请核对供应商成本。</div>
    <div class="admin-toolbar"><select v-model="module" aria-label="选择定价模块" @change="load"><option v-for="(label, key) in modules" :key="key" :value="key">{{ label }}</option></select><input v-model="keyword" placeholder="搜索模型名称或编码" aria-label="搜索模型" /><button class="ghost-btn" @click="load">查询</button></div>
    <p v-if="error" class="admin-form-error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <div class="admin-panel pricing-table">
      <p v-if="loading">正在读取最新价格…</p>
      <table v-else class="admin-table"><thead><tr><th>模型</th><th>成本来源</th><th>计价规则</th><th>示例成本 / 售价</th><th>积分</th><th>操作</th></tr></thead><tbody>
        <tr v-for="row in rows" :key="row.model_code"><td><strong>{{ row.name }}</strong><small>{{ row.model_code }} · {{ row.media_type }}</small></td><td><span class="badge badge--neutral">{{ row.cost_basis }}</span><small>{{ row.cost_source }}</small></td><td>{{ saleLabel(row) }}<small>{{ row.source === 'canvas-default' ? '画布默认价' : row.source === 'prd' ? 'PRD 默认价' : row.source === 'global' ? '平台通用价' : row.source === module ? '本模块独立定价' : '平台默认价' }}</small></td><td v-if="row.sample">¥{{ money(row.sample.cost_cny) }} / ¥{{ money(row.sample.sale_cny) }}<small>{{ sampleLabel(row) }}</small></td><td v-else>{{ row.error || '暂无示例报价' }}</td><td>{{ row.sample?.points ?? '—' }}</td><td><button class="ghost-btn" @click="edit(row)">修改定价</button></td></tr>
        <tr v-if="!rows.length"><td colspan="6">没有匹配的模型</td></tr>
      </tbody></table>
    </div>
    <div v-if="selected" class="admin-modal-mask" @click.self="close"><form class="admin-modal admin-modal--wide" role="dialog" aria-modal="true" aria-label="修改模型定价" @submit.prevent="save">
      <div class="admin-modal-head"><div><p class="eyebrow">{{ modules[module] }}</p><h3>{{ selected.name }}</h3><p>{{ selected.model_code.startsWith('token6688-') ? '此系列统一按已选渠道最高成本 × 1.6，成本随供应商报价更新。' : '售价可独立于供应商成本调整，历史任务费用保持不变。' }}</p></div><button type="button" class="modal-close" :disabled="saving" @click="close">×</button></div>
      <div class="admin-form-grid"><div class="admin-field"><label>定价方式</label><select v-model="form.mode" :disabled="selected.model_code.startsWith('token6688-')"><option value="multiplier">成本倍数</option><option v-if="['image', 'video'].includes(selected.media_type)" value="fixed">固定单价（人民币）</option></select></div>
        <div v-if="form.mode === 'multiplier'" class="admin-field"><label>成本倍数</label><input v-model="form.multiplier" :disabled="selected.model_code.startsWith('token6688-')" required type="number" min="0.0001" max="1000" step="any" /></div>
        <div v-else class="admin-field"><label>{{ selected.media_type === 'image' ? '每张图片售价（元）' : form.billing_unit === 'second' ? '每秒视频售价（元）' : '每条视频售价（元）' }}</label><input v-model="form.unit_price_cny" required type="number" min="0.0001" max="1000000" step="any" /></div>
        <div v-if="form.mode === 'fixed' && selected.media_type === 'video'" class="admin-field"><label>计费单位</label><select v-model="form.billing_unit"><option value="output">每条视频</option><option value="second">每秒提交时长</option></select></div>
      </div>
      <label v-if="!selected.model_code.startsWith('token6688-')" class="cost-toggle"><input v-model="editCost" type="checkbox" /> 本模块使用独立成本配置</label><VideoCostEditor v-if="selected.media_type === 'video' && parsedCost" :config="parsedCost" :disabled="!editCost" :multiplier="String(form.multiplier)" :fixed="form.mode === 'fixed'" @update="costJson = JSON.stringify($event, null, 2)" /><details class="cost-details"><summary>供应商成本明细及修改</summary><p>填写完整成本规则，币种支持 CNY / USD。请记录真实成本来源；不修改时保留当前成本。清除覆盖后将恢复模型原始成本。</p><textarea v-model="costJson" :disabled="!editCost" rows="12" aria-label="模型成本规则 JSON"></textarea></details>
      <p v-if="saveError" class="admin-form-error" role="alert">{{ saveError }}</p><div class="admin-modal-actions"><button type="button" class="ghost-btn" :disabled="saving" @click="close">取消</button><button v-if="!selected.model_code.startsWith('token6688-')" class="primary-btn" :disabled="saving">{{ saving ? '保存中…' : '保存并立即生效' }}</button></div>
    </form></div>
  </section>
</template>
<script setup lang="ts">
import { onMounted, ref, reactive, computed } from 'vue'
import VideoCostEditor from '../../components/VideoCostEditor.vue'
import { fetchModulePricing, saveModulePricing, type ModulePricingRow } from '../../api/admin'
const modules = ref<Record<string, string>>({ canvas: '画布' })
const module = ref('canvas'), keyword = ref(''), rows = ref<ModulePricingRow[]>([]), loading = ref(false), error = ref(''), notice = ref('')
const selected = ref<ModulePricingRow | null>(null), saving = ref(false), saveError = ref(''), editCost = ref(false), costJson = ref('')
const form = reactive({ mode: 'multiplier' as 'multiplier' | 'fixed', multiplier: '2.5', unit_price_cny: '', billing_unit: 'output' as 'output' | 'second' })
const parsedCost = computed(() => { try { return JSON.parse(costJson.value) as Record<string, unknown> } catch { return null } })
let sequence = 0
async function load() { const version = ++sequence; loading.value = true; error.value = ''; try { const data = await fetchModulePricing(module.value, keyword.value); if (version !== sequence) return; modules.value = data.modules; rows.value = data.items } catch (e) { if (version === sequence) { rows.value = []; error.value = e instanceof Error ? e.message : '价格读取失败' } } finally { if (version === sequence) loading.value = false } }
function money(value: string) { return Number(value).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 6 }) }
function saleLabel(row: ModulePricingRow) { return row.sale ? row.sale.mode === 'fixed' ? `¥${row.sale.unit_price_cny} / ${row.sale.billing_unit === 'second' ? '秒' : row.media_type === 'image' ? '张' : '条'}` : `成本 × ${row.sale.multiplier}` : '平台毛利定价' }
function sampleLabel(row: ModulePricingRow) { if (row.sample && "source" in row.sample && row.sample.source === "verified_receipt") return `${row.sample.params.duration} 秒 · ${row.sample.params.resolution} · 已核实账单样本（非固定单价）`; return row.media_type === 'image' ? '单张，无参考图，默认规格' : row.media_type === 'video' ? `${row.sample?.params.duration ?? 5} 秒视频，${row.model_code.startsWith('token6688-') ? '采集价格样例' : '默认规格'}` : '默认参数示例' }
function edit(row: ModulePricingRow) { selected.value = row; Object.assign(form, { billing_unit: 'output' }, row.sale || { mode: 'multiplier', multiplier: '2', unit_price_cny: '' }); costJson.value = JSON.stringify(row.cost_config, null, 2); editCost.value = row.has_cost_override && !row.model_code.startsWith('token6688-'); saveError.value = '' }
function close() { if (!saving.value) selected.value = null }
async function save() { if (!selected.value || saving.value) return; saving.value = true; saveError.value = ''; try { const cost = editCost.value ? JSON.parse(costJson.value) : null; await saveModulePricing(module.value, selected.value.model_code, { revision: selected.value.revision, sale: { ...form, multiplier: String(form.multiplier), unit_price_cny: form.mode === 'fixed' ? String(form.unit_price_cny) : null }, cost_config: cost }); selected.value = null; notice.value = '价格已保存，新提交任务立即使用新价格。'; await load() } catch (e) { saveError.value = e instanceof Error ? e.message : '保存失败' } finally { saving.value = false } }
onMounted(load)
</script>
<style scoped>
.cost-toggle input[type=checkbox]{width:16px;height:16px;min-height:16px;padding:0;margin-right:8px}.cost-toggle{display:block;margin-top:18px}.admin-modal{max-height:88vh;overflow:auto}.pricing-note{background:rgba(20,100,180,.12);color:#91bcdf;border:1px solid rgba(40,135,210,.22);padding:16px 20px;border-radius:12px;line-height:1.7;margin-bottom:20px}.admin-toolbar{display:flex;gap:12px;margin:18px 0}.admin-toolbar input,.admin-toolbar select{padding:9px;border:1px solid #dce2eb;border-radius:8px}.pricing-table{overflow:auto}.pricing-table td{min-width:130px;max-width:340px}.pricing-table small{display:block;color:#78879b;line-height:1.6;margin-top:6px;overflow-wrap:anywhere}.cost-details{margin:20px 0;line-height:1.6}.cost-details textarea{width:100%;font-family:monospace;margin-top:12px;padding:12px;box-sizing:border-box}
</style>
