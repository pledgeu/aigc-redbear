<template>
  <section v-if="snapshot" class="provider-quote-costs">
    <p v-if="receiptBilling">Vidu 当前仅选 BB6：完成后按该渠道真实扣费 × 1.6 结算。提交时按供应商冻结上限预留积分，多余退回；预留额不记作实际成本。</p>
    <p v-else>定价成本取相同参数下已选渠道的最高报价，售价为定价成本的 1.6 倍。实际渠道支出单独入账，成功后的售价保持提交时报价。</p>
    <p>采集日期：{{ snapshot.captured_at }} · 密钥配置：{{ snapshot.key_name }}</p>
    <template v-if="receiptBilling">
      <p>已核对的真实账单样本（非固定单价；每笔任务按其回执入账）：</p>
      <table class="admin-table">
        <thead><tr><th>渠道 / 参数</th><th>上游预估 / 元</th><th>供应商冻结上限 / 元</th><th>实际成本 / 元</th><th>实扣 × 1.6 / 元</th><th>账单凭据</th></tr></thead>
        <tbody><tr v-for="row in snapshot.verified_receipts || []" :key="row.task_id">
          <td>{{ row.lane }} · {{ row.resolution }} · {{ row.duration }}秒 · {{ row.reference_images }}张图</td>
          <td>{{ format(row.estimated_cost_cny) }}</td><td>{{ format(row.reserved_cost_cny) }}</td>
          <td>{{ format(row.actual_cost_cny) }}</td><td>{{ format(Number(row.actual_cost_cny) * 1.6) }}</td>
          <td>{{ row.task_id }}<br>{{ row.settled_at }}</td>
        </tr></tbody>
      </table>
      <p>供应商预估样例如下，仅用于比较；最终成本以上方账单及各任务实扣回执为准。</p>
    </template>
    <table class="admin-table">
      <thead><tr><th>渠道</th><th>参数</th><th>渠道预估 / 元</th><th>最高预估 / 元</th><th>{{ receiptBilling ? '估算售价 / 元' : '统一售价 / 元' }}</th></tr></thead>
      <tbody><tr v-for="(row, index) in rows" :key="index">
        <td>{{ row.lane }}</td><td>{{ row.resolution }} · {{ row.duration }}秒 · {{ row.quality || row.mode }}</td>
        <td>{{ format(row.cost_cny) }}</td><td>{{ format(highest(row)) }}</td><td>{{ format(highest(row) * 1.6) }}</td>
      </tr></tbody>
    </table>
    <p>表内为采集时参数样例，素材和参数变化可能影响报价。实际下单按完整参数与素材实时重算，并保存渠道报价和回执；积分按平台最小单位向上取整。</p>
  </section>
  <p v-else>当前模型按服务商实时估价计费，具体成本和回执记录在生成账单中。</p>
</template>
<script setup lang="ts">
import { computed } from 'vue'
type Sample = { lane: string; resolution: string; duration: number; quality?: string; mode: string; cost_cny: string }
type Receipt = { lane: string; resolution: string; duration: number; reference_images: number; estimated_cost_cny: string; reserved_cost_cny: string; actual_cost_cny: string; task_id: string; settled_at: string }
type Snapshot = { captured_at?: string; key_name?: string; samples?: Sample[]; billing_basis?: string; verified_receipts?: Receipt[] }
const props = defineProps<{ config: Record<string, unknown> }>()
const snapshot = computed(() => props.config.provider_price_snapshot as Snapshot | undefined)
const receiptBilling = computed(() => snapshot.value?.billing_basis === 'single_selected_channel_actual_receipt')
const rows = computed(() => snapshot.value?.samples || [])
const signature = (row: Sample) => JSON.stringify([row.resolution, row.duration, row.quality, row.mode])
const highest = (row: Sample) => Math.max(...rows.value.filter(other => signature(other) === signature(row)).map(other => Number(other.cost_cny)))
const format = (value: unknown) => Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 8 })
</script>
<style scoped>
.provider-quote-costs{overflow:auto}p{font-size:13px;line-height:1.6}td,th{white-space:nowrap;padding:8px}
</style>
