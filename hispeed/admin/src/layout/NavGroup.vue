<template>
  <div class="nav-group" :data-open="open ? 'true' : 'false'">
    <button class="nav-group__title" type="button" @click="open = !open">
      <component :is="icon" class="nav-group__icon" />
      <span>{{ title }}</span>
      <ArrowRight class="nav-group__chevron" />
    </button>

    <div v-if="open" class="nav-group__children">
      <router-link
        v-for="item in items"
        :key="item.path"
        class="nav-item nav-item--child"
        :class="{ active: isActive(item.path) }"
        :to="item.path"
      >
        <span class="nav-item__dot" />
        <span>{{ item.label }}</span>
      </router-link>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, type Component } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowRight } from '@element-plus/icons-vue'

const props = defineProps<{
  title: string
  icon: Component
  items: Array<{ label: string; path: string }>
}>()

const route = useRoute()
const open = ref(true)

function isActive(path: string): boolean {
  return route.path.startsWith(path)
}

// 当前路由命中本组任一子项时自动展开
watch(
  () => route.path,
  (path) => {
    const hit = props.items.some((item) => path.startsWith(item.path))
    if (hit) open.value = true
  },
  { immediate: true }
)
</script>
