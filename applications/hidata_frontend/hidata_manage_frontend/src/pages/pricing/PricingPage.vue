<template>
  <section>
    <header class="page-header"><div><p class="eyebrow">财务中心</p><h1>模型定价</h1><p class="page-description">查看视频终端价格或调整其他模型的售价。已提交任务保留原报价。</p></div><button class="ghost-btn" :disabled="loading" @click="load">刷新</button></header>
    <div class="pricing-note">视频终端价只读。按秒或按百万 Token 计费，输入视频加价按输入总秒数计算。每笔任务先合计费用，再按 1 元 = 100 积分换算，向上取整。</div>
    <div class="admin-toolbar"><select v-model="module" aria-label="选择定价模块" @change="load"><option v-for="(label, key) in modules" :key="key" :value="key">{{ label }}</option></select><input v-model="keyword" placeholder="搜索模型名称或编码" aria-label="搜索模型" /><button class="ghost-btn" @click="load">查询</button></div>
    <p v-if="error" class="admin-form-error" role="alert">{{ crbDisplayText(error) }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <div class="admin-panel pricing-table">
      <p v-if="loading">正在读取最新价格…</p>
      <table v-else class="admin-table"><thead><tr><th>模型</th><th>价格来源</th><th>计价规则</th><th>操作</th></tr></thead><tbody>
        <template v-for="row in rows" :key="row.model_code">
          <tr>
            <td><strong>{{ crbDisplayText(row.name) }}</strong><small>{{ crbDisplayText(row.model_code) }} · {{ row.media_type }}</small></td>
            <template v-if="Array.isArray(row.video_prices)">
              <td><span class="badge badge--neutral">视频终端价表</span></td>
              <td>
                <template v-if="row.video_prices.length">
                  {{ row.video_prices[0].unit === 'second' ? '元 / 秒' : '元 / 百万 Token' }}
                  <small>{{ row.video_prices.length }} 档分辨率{{ hasSurcharge(row) ? ' · 输入视频另计' : '' }}</small>
                </template>
                <template v-else>暂未定价</template>
              </td>
              <td>
                <button v-if="row.video_prices.length" class="ghost-btn" :aria-expanded="expanded.has(row.model_code)" @click="toggle(row.model_code)">
                  {{ expanded.has(row.model_code) ? '收起明细' : '查看单价' }}
                </button>
                <span v-else>只读</span>
              </td>
            </template>
            <template v-else>
              <td><span class="badge badge--neutral">{{ row.cost_basis }}</span><small>{{ row.cost_source }}</small></td>
              <td>成本 × {{ row.sale?.multiplier ?? 1 }}<small v-if="row.error">{{ crbDisplayText(row.error) }}</small></td>
              <td><button class="ghost-btn" @click="edit(row)">修改定价</button></td>
            </template>
          </tr>
          <tr v-if="row.video_prices?.length && expanded.has(row.model_code)">
            <td colspan="4" class="details">
              <table class="tiers" :aria-label="row.name + '终端单价'">
                <thead><tr>
                  <th>分辨率</th><th>单位</th><th>文生视频</th><th>图生视频</th><th>视频生视频</th>
                  <th v-if="hasSurcharge(row)">输入视频加价（元 / 秒）</th>
                </tr></thead>
                <tbody>
                  <tr v-for="price in row.video_prices" :key="price.resolution">
                    <th scope="row">{{ price.resolution }}</th>
                    <td>{{ price.unit === 'second' ? '元 / 秒' : '元 / 百万 Token' }}</td>
                    <td>{{ price.text ?? '—' }}</td><td>{{ price.image ?? '—' }}</td><td>{{ price.video ?? '—' }}</td>
                    <td v-if="hasSurcharge(row)" class="surcharge">{{ price.input_video ?? '—' }}</td>
                  </tr>
                </tbody>
              </table>
              <small>“—” 表示当前场景未单列价格。</small>
            </td>
          </tr>
        </template>
        <tr v-if="!rows.length"><td colspan="4">没有匹配的模型</td></tr>
      </tbody></table>
    </div>
    <div v-if="selected" class="admin-modal-mask" @click.self="close"><form class="admin-modal admin-modal--wide" role="dialog" aria-modal="true" aria-label="修改模型定价" @submit.prevent="save">
      <div class="admin-modal-head"><div><p class="eyebrow">{{ modules[module] }}</p><h3>{{ crbDisplayText(selected.name) }}</h3><p>售价可独立于供应商成本调整，历史任务费用保持不变。</p></div><button type="button" class="modal-close" :disabled="saving" @click="close">×</button></div>
      <div class="admin-form-grid">
        <label class="admin-field">成本倍数
          <input v-model="multiplier" required type="number" min="0.0001" max="1000" step="any" />
        </label>
      </div>
      <p v-if="saveError" class="admin-form-error" role="alert">{{ crbDisplayText(saveError) }}</p><div class="admin-modal-actions"><button type="button" class="ghost-btn" :disabled="saving" @click="close">取消</button><button class="primary-btn" :disabled="saving">{{ saving ? '保存中…' : '保存并立即生效' }}</button></div>
    </form></div>
  </section>
</template>
<script setup lang="ts">
import { crbDisplayText, crbSearchTerm } from '@hidata/frontend-sdk/model-display'
import { onActivated, onMounted, ref } from 'vue'
import { fetchModulePricing, saveModulePricing, type ModulePricingRow } from '../../api/admin'
const modules = ref<Record<string, string>>({ canvas: '画布' })
const module = ref('canvas'), keyword = ref(''), rows = ref<ModulePricingRow[]>([]), loading = ref(false), error = ref(''), notice = ref('')
const selected = ref<ModulePricingRow | null>(null), saving = ref(false), saveError = ref('')
const multiplier = ref('1')
const expanded = ref(new Set<string>())
const hasSurcharge = (row: ModulePricingRow) => row.video_prices?.some(price => price.input_video != null)
function toggle(code: string) {
  if (expanded.value.has(code)) expanded.value.delete(code)
  else expanded.value.add(code)
}
let sequence = 0
async function load() { const version = ++sequence; loading.value = true; error.value = ''; try { const data = await fetchModulePricing(module.value, crbSearchTerm(keyword.value)); if (version !== sequence) return; modules.value = data.modules; rows.value = data.items } catch (e) { if (version === sequence) { rows.value = []; error.value = e instanceof Error ? e.message : '价格读取失败' } } finally { if (version === sequence) loading.value = false } }
function edit(row: ModulePricingRow) {
  if (Array.isArray(row.video_prices)) return
  selected.value = row
  multiplier.value = String(row.sale?.multiplier ?? 1)
  saveError.value = ''
}
function close() { if (!saving.value) selected.value = null }
async function save() {
  if (!selected.value || saving.value || Array.isArray(selected.value.video_prices)) return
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
.pricing-table .details { background: rgba(20, 100, 180, .07); }
.tiers { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
.pricing-table .tiers :is(th, td) { min-width: auto; padding: 9px 12px; font-size: 12px; text-align: right; white-space: nowrap; }
.pricing-table .tiers th:first-child { text-align: left; }
.pricing-table .tiers th { color: inherit; background: transparent; }
.pricing-table .tiers .surcharge { color: #91bcdf; font-weight: 600; }
.admin-modal{max-height:88vh;overflow:auto}.pricing-note{background:rgba(20,100,180,.12);color:#91bcdf;border:1px solid rgba(40,135,210,.22);padding:16px 20px;border-radius:12px;line-height:1.7;margin-bottom:20px}.admin-toolbar{display:flex;gap:12px;margin:18px 0}.admin-toolbar input,.admin-toolbar select{padding:9px;border:1px solid #dce2eb;border-radius:8px}.pricing-table{overflow:auto}.pricing-table td{min-width:130px;max-width:340px}.pricing-table small{display:block;color:#78879b;line-height:1.6;margin-top:6px;overflow-wrap:anywhere}
</style>
