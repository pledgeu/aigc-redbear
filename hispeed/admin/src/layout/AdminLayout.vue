<template>
  <div class="admin-shell">
    <aside class="admin-sidebar">
      <router-link class="brand" to="/dashboard" aria-label="管理后台首页">
        <strong>模型管理</strong>
      </router-link>

      <nav class="side-nav" aria-label="管理后台导航">
        <a class="nav-item" :href="mainAppOrigin">返回 HiSpeed 控制台 ↗</a>
        <p class="nav-section-label">工作台</p>
        <router-link
          class="nav-item nav-item--primary"
          :class="{ active: isActive('/dashboard') }"
          to="/dashboard"
        >
          <DataAnalysis />
          <span>运营总览</span>
        </router-link>

        <nav-group
          v-for="group in groups"
          :key="group.key"
          :title="group.title"
          :icon="group.icon"
          :items="group.items"
        />
      </nav>

      <div class="sidebar-profile">
        <span class="sidebar-profile__avatar">{{ adminInitial }}</span>
        <span>
          <strong>{{ adminName }}</strong>
          <small>{{ adminRoleLabel }}</small>
        </span>
        <ArrowDown />
      </div>
    </aside>

    <div class="admin-workspace">
      <header class="admin-topbar">
        <div class="admin-breadcrumb">
          <span>管理控制台</span>
          <i>/</i>
          <strong>{{ pageTitle }}</strong>
        </div>
        <div class="admin-topbar__actions">
          <form class="global-search" @submit.prevent="submitGlobalSearch">
            <Search />
            <input v-model.trim="globalKeyword" type="search" placeholder="搜索用户、任务、模型或订单" />
            <kbd>⌘ K</kbd>
          </form>
          <span class="date-chip">近 7 天</span>
          <button class="topbar-icon-btn" type="button" aria-label="查看任务告警" @click="openAlerts">
            <Bell />
            <i />
          </button>
          <span class="topbar-avatar">{{ adminInitial }}</span>
        </div>
      </header>
      <main class="admin-main">
        <router-view v-slot="{ Component }">
          <KeepAlive :max="12">
            <component :is="Component" />
          </KeepAlive>
        </router-view>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowDown,
  Bell,
  Box,
  Coin,
  Collection,
  DataAnalysis,
  Search,
  Setting,
} from '@element-plus/icons-vue'
import { mainAppOrigin } from '../services/adminAuth'
import NavGroup from './NavGroup.vue'

const route = useRoute()
const router = useRouter()
const globalKeyword = ref('')

function storedAdmin(): { username?: string; account?: string; role?: string } {
  try {
    return JSON.parse(localStorage.getItem('user') || '{}')
  } catch {
    return {}
  }
}

const adminName = computed(() => storedAdmin().username || storedAdmin().account || 'admin')
const adminRoleLabel = computed(() => storedAdmin().role === 'super_admin' ? '超级管理员' : '管理员')
const adminInitial = computed(() => adminName.value.slice(0, 1).toUpperCase())
const pageTitle = computed(() => String(route.meta.title || '运营总览'))

function isActive(path: string): boolean {
  return path === '/users' ? route.path === path : route.path.startsWith(path)
}

function submitGlobalSearch() {
  if (!globalKeyword.value) return
  void router.push({ path: '/ai/calls', query: { keyword: globalKeyword.value } })
}

function openAlerts() {
  void router.push({ path: '/ai/calls', query: { status: 'failed' } })
}

interface MenuItem {
  label: string
  path: string
}

interface MenuGroup {
  key: string
  title: string
  icon: Component
  items: MenuItem[]
}

const groups: MenuGroup[] = [
  {
    key: 'operations',
    title: '运营管理',
    icon: Collection,
    items: [
      { label: '用户管理', path: '/users' },
      { label: '内部员工', path: '/users/internal-staff' },
      { label: '内容管理', path: '/content/image' },
      { label: '订单管理', path: '/biz/orders' },
    ],
  },
  {
    key: 'ai',
    title: 'AI 中心',
    icon: Box,
    items: [
      { label: '模型管理', path: '/ai/models' },
      { label: 'HiSpeed 模型接入', path: '/ai/open-platform' },
      { label: '服务商', path: '/ai/providers' },
      { label: '调用记录', path: '/ai/calls' },
    ],
  },
  {
    key: 'finance',
    title: '财务中心',
    icon: Coin,
    items: [
      { label: '套餐与计费', path: '/biz/plans' },
      { label: '模型定价', path: '/biz/pricing' },
      { label: '会员与渠道', path: '/biz/membership' },
      { label: '积分流水', path: '/biz/points' },
      { label: '供应商余额看板', path: '/biz/provider-balances' },
      { label: '服务商消耗与成本', path: '/biz/provider-usage' },
      { label: '运营中心', path: '/biz/operations-center' },
      { label: '短信发送与套餐', path: '/biz/sms-usage' },
    ],
  },
  {
    key: 'system',
    title: '系统',
    icon: Setting,
    items: [
      { label: '系统配置', path: '/system/config' },
      { label: '生成日志', path: '/system/logs' },
      { label: '审计日志', path: '/system/operations' },
    ],
  },
]
</script>

<style scoped>
.brand .hispeed-wordmark {
  font: 760 26px/1.2 system-ui, sans-serif;
  letter-spacing: -1px;
}
</style>
