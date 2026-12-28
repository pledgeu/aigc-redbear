<template>
  <section class="module-metrics" aria-label="页面关键指标">
    <article v-for="item in items" :key="item.label" :class="item.tone ? `is-${item.tone}` : ''">
      <span>{{ item.label }}</span>
      <strong>{{ item.value }}</strong>
      <small>{{ item.hint }}</small>
    </article>
  </section>
</template>

<script setup lang="ts">
export interface AdminMetricItem {
  label: string
  value: string | number
  hint: string
  tone?: 'blue' | 'green' | 'amber' | 'red'
}

defineProps<{
  items: AdminMetricItem[]
}>()
</script>
