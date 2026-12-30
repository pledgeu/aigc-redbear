<template>
  <section class="prices" aria-labelledby="prices-title">
    <div class="toolbar">
      <h2 id="prices-title">视频价格</h2>
      <div class="controls">
        <select v-model="unit" aria-label="按计费方式筛选价格">
          <option value="">全部计费方式</option>
          <option v-for="item in units" :key="item.key" :value="item.key">{{ item.name }}</option>
        </select>
        <select v-model="resolution" aria-label="按分辨率筛选价格">
          <option value="">全部分辨率</option>
          <option v-for="size in resolutions" :key="size" :value="size">{{ size }}</option>
        </select>
      </div>
    </div>
    <p class="description">
      视频单价以 www.aicrb.com 的人民币终端价为准。每个任务合计生成费和素材费，折算积分后向上取整{{ pointValue ? `（1 积分 = ${pointValue} 元）` : '' }}。
      有视频素材时请查看“视频生视频”一栏。“—” 表示该项未单列价格。
    </p>

    <div v-for="section in sections" :key="section.key" class="panel">
      <header>
        <h3>{{ section.name }} <span>{{ section.label }}</span></h3>
        <p>{{ section.description }}</p>
      </header>
      <table :aria-label="section.name + '，' + section.label">
        <thead>
          <tr>
            <th class="name" scope="col">模型</th>
            <th scope="col" class="resolution">分辨率</th>
            <th v-for="column in section.columns" :key="column.key" scope="col">{{ column.label }}</th>
          </tr>
        </thead>
        <tbody v-for="{ model, rates } in section.groups" :key="model.code">
          <tr v-for="(price, index) in rates" :key="price.resolution">
            <th v-if="index === 0" scope="rowgroup" class="name" :rowspan="rates.length" translate="no">
              {{ crbDisplayText(model.name) }}
              <code>{{ crbDisplayText(model.code) }}</code>
            </th>
            <th scope="row" class="resolution" translate="no">{{ price.resolution }}</th>
            <td v-for="column in section.columns" :key="column.key"
                :class="{ extra: column.key === 'input_video', blank: price[column.key] == null }">
              <span aria-hidden="true">{{ column.label }}</span>
              {{ price[column.key] ?? '—' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="!sections.length" class="empty" role="status">
      当前条件下暂无视频价格。<button type="button" @click="unit = ''; resolution = ''">清除价格筛选</button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { crbDisplayText } from '@hidata/frontend-sdk/model-display'
import { computed, ref } from 'vue'
import { resolutions, type VideoPriceGroup } from './video-prices'

const props = defineProps<{ groups: VideoPriceGroup[]; pointValue: string | null }>()
const unit = ref('')
const resolution = ref('')
const scenarios = [
  { key: 'text', label: '文生视频' },
  { key: 'image', label: '图生视频' },
  { key: 'video', label: '视频生视频' },
] as const
const units = [
  {
    key: 'second', name: '按秒计费', label: '元 / 秒',
    description: '生成费按生成时长计算。列有输入视频加价的模型，另按输入视频总秒数加收费用。',
    columns: [...scenarios, { key: 'input_video', label: '输入视频加价' }],
  },
  {
    key: 'million_tokens', name: '按 Token 计费', label: '元 / 百万 Token',
    description: '费用 = 对应场景单价 × 实际计费 Token 数 ÷ 1,000,000。提交时预估积分，结算不超过冻结积分。',
    columns: scenarios,
  },
] as const
const sections = computed(() => units
  .filter(item => !unit.value || item.key === unit.value)
  .map(item => ({
    ...item,
    groups: props.groups
      .filter(group => group.unit === item.key)
      .map(group => ({
        model: group.model,
        rates: group.rates.filter(row => !resolution.value || row.resolution === resolution.value),
      }))
      .filter(group => group.rates.length),
  }))
  .filter(item => item.groups.length))
</script>

<style scoped>
.prices { --accent: color-mix(in srgb, #9362f4 64%, var(--text)); margin: 30px 0 32px; }
.toolbar, .controls, header, h3 { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.toolbar { justify-content: space-between; }
.controls { gap: 8px; }
select {
  border-radius: 10px; border: 1px solid var(--line);
  background: var(--panel); color: var(--text); padding: 7px 10px; font: inherit; cursor: pointer;
}
option { color: var(--text); background: var(--page); }
select:focus-visible { outline: 2px solid var(--accent); }
h2, h3, p { margin: 0; }
h2 { font-size: 21px; }
h3 { font-size: 16px; }
h3 span { font-size: 14px; color: var(--accent); font-weight: 600; }
p, .empty { color: var(--muted); font-size: 13px; }
.description { margin: 8px 0 18px; }
.panel { border: 1px solid var(--line); border-radius: 16px; overflow: hidden; background: var(--panel); }
.panel + .panel { margin-top: 24px; }
header { gap: 5px 22px; padding: 16px 20px; background: color-mix(in srgb, var(--accent) 6%, transparent); }
table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; table-layout: fixed; }
thead { font-size: 13px; color: var(--muted); }
th, td { text-align: right; padding: 9px 20px; border-top: 1px solid var(--line); }
th { font-weight: 500; }
tbody tr + tr > * { border-top-color: color-mix(in srgb, var(--line) 50%, transparent); }
.name { width: 30%; text-align: left; overflow-wrap: anywhere; }
tbody .name { font-weight: 600; font-size: 15px; }
code { display: block; color: var(--muted); font-size: 12px; font-weight: 400; user-select: all; margin-top: 4px; }
.resolution { width: 12%; }
.extra { color: var(--accent); font-weight: 600; }
.blank { color: var(--muted); font-weight: 400; }
td span { display: none; }
.empty { padding: 42px 0; text-align: center; }
button { padding: 6px; color: var(--text); cursor: pointer; background: none; border: 0; text-decoration: underline; }
@media (max-width: 1000px) {
  th, td { padding: 9px 12px; }
  .name { width: 26%; }
}
@media (max-width: 820px) {
  .prices { margin-top: 22px; }
  select { font-size: 14px; }
  header { padding: 14px; }
  table, tbody { display: block; }
  thead { clip-path: inset(50%); height: 1px; width: 1px; position: absolute; overflow: hidden; }
  tr { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 12px; padding: 10px 14px; border-top: 1px solid var(--line); }
  tr:first-child { padding-top: 14px; }
  tr > * { border: none; padding: 3px 0; text-align: left; }
  .name, .resolution { grid-column: 1 / -1; width: auto; }
  .resolution { font-weight: 600; color: var(--accent); }
  .name { margin-bottom: 6px; }
  td span { display: block; font-size: 12px; color: var(--muted); font-weight: 400; }
  td.blank.extra { display: none; }
}
@media (min-width: 560px) and (max-width: 820px) {
  tr { grid-template-columns: repeat(4, minmax(0, 1fr)); }
}
</style>
