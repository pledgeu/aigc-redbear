<template>
  <div v-if="loading" class="admin-loading">
    <strong>正在加载…</strong>
    <small>若接口尚未实现，会在下方提示</small>
  </div>
  <div v-else-if="notFound" class="admin-empty">
    <component :is="icon" />
    <div>
      <strong>接口待后端实现</strong>
      <small>功能已完成后端接口后将自动展示数据。当前仅提供交互界面。</small>
    </div>
  </div>
  <div v-else-if="error" class="state-message failed">{{ error }}</div>
  <div v-else class="admin-empty">
    <component :is="icon" />
    <div>
      <strong>暂无数据</strong>
      <small>当前筛选条件下没有可展示的内容。</small>
    </div>
  </div>
</template>

<script setup lang="ts">
import { type Component } from 'vue'
import { DataAnalysis } from '@element-plus/icons-vue'

withDefaults(
  defineProps<{
    loading: boolean
    notFound: boolean
    error: string
    icon?: Component
  }>(),
  { icon: DataAnalysis }
)
</script>
