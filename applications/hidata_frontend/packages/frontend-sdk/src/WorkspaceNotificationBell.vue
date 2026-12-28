<template>
  <div ref="root" class="workspace-notifications" :data-theme="theme" @click.stop @keydown.esc.stop.prevent="close(true)">
    <button ref="bell" type="button" class="workspace-notifications__bell"
      :aria-label="unreadCount ? `通知，${unreadCount} 条未读` : '通知'" :aria-expanded="opened"
      :aria-controls="panelId" @click="toggle">
      <Bell aria-hidden="true" />
      <span v-if="unreadCount" class="workspace-notifications__badge" aria-hidden="true">{{ unreadCount > 99 ? '99+' : unreadCount }}</span>
    </button>
    <section v-if="opened" :id="panelId" ref="panel" class="workspace-notifications__panel"
      role="region" aria-label="通知中心" tabindex="-1">
      <header><strong>通知中心</strong><button type="button" aria-label="关闭通知" @click="close(true)"><Close /></button></header>
      <ul v-if="notices.length">
        <li v-for="notice in notices" :key="notice.id">
          <strong>{{ notice.title }}</strong>
          <p>{{ notice.description }}</p>
          <button v-if="notice.actionLabel" type="button" class="workspace-notifications__action" @click="activate(notice)">{{ notice.actionLabel }} <span aria-hidden="true">→</span></button>
        </li>
      </ul>
      <p v-else class="workspace-notifications__empty">暂无通知</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { Bell, Close } from '@element-plus/icons-vue'
import { markNoticesRead, noticeStorageKey, readNoticeIds, type WorkspaceNotice } from './workspace-notifications'

const props = withDefaults(defineProps<{ userId: number; notices: WorkspaceNotice[]; theme?: string }>(), { theme: 'dark' })
const emit = defineEmits<{ action: [notice: WorkspaceNotice] }>()
const root = ref<HTMLElement | null>(null)
const bell = ref<HTMLButtonElement | null>(null)
const panel = ref<HTMLElement | null>(null)
const panelId = `workspace-notifications-${useId()}`
const opened = ref(false)
const readIds = ref<string[]>([])
const unreadCount = computed(() => props.notices.filter(notice => !readIds.value.includes(notice.id)).length)
// Access may throw when browser storage is disabled.
const storage = {
  getItem: (key: string) => window.localStorage.getItem(key),
  setItem: (key: string, value: string) => window.localStorage.setItem(key, value),
}
function markVisibleRead() {
  readIds.value = markNoticesRead(storage, props.userId, props.notices.map(notice => notice.id), readIds.value)
}
watch(() => props.userId, () => {
  opened.value = false
  readIds.value = readNoticeIds(storage, props.userId)
}, { immediate: true })
watch(() => props.notices, () => { if (opened.value) markVisibleRead() })
async function toggle() {
  opened.value = !opened.value
  if (opened.value) {
    markVisibleRead()
    await nextTick()
    panel.value?.focus()
  }
}
function close(restoreFocus = false) {
  opened.value = false
  if (restoreFocus) bell.value?.focus()
}
function activate(notice: WorkspaceNotice) {
  close(true)
  emit('action', notice)
}
function outside(event: PointerEvent) {
  if (!root.value?.contains(event.target as Node)) close()
}
function focusOutside(event: FocusEvent) {
  if (!root.value?.contains(event.target as Node)) close()
}
function syncRead(event: StorageEvent) {
  if (event.key === noticeStorageKey(props.userId) || event.key === null) readIds.value = readNoticeIds(storage, props.userId)
}
onMounted(() => {
  document.addEventListener('pointerdown', outside)
  document.addEventListener('focusin', focusOutside)
  window.addEventListener('storage', syncRead)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', outside)
  document.removeEventListener('focusin', focusOutside)
  window.removeEventListener('storage', syncRead)
})
</script>

<style scoped>
.workspace-notifications { position: relative; flex: 0 0 auto; color: inherit; --notice-surface: #222126; --notice-line: #ffffff22; --notice-muted: #c4c4c8; }
.workspace-notifications[data-theme="light"] { --notice-surface: #fff; --notice-line: #0000001a; --notice-muted: #66666d; color: #24242a; }
.workspace-notifications .workspace-notifications__bell { position: relative; display: grid; place-items: center; width: 32px; height: 34px; padding: 4px; background: transparent; border: 0; color: inherit; cursor: pointer; }
.workspace-notifications__bell svg { width: 23px; height: 23px; }
.workspace-notifications .workspace-notifications__badge { position: absolute; top: -3px; right: -6px; min-width: 15px; height: 15px; padding: 0 3px; box-sizing: border-box; display: grid; place-items: center; border-radius: 10px; background: #e45353; color: #fff; font: 10px/1 system-ui, sans-serif; }
.workspace-notifications__panel { position: absolute; top: calc(100% + 14px); right: 0; width: min(360px, calc(100vw - 24px)); box-sizing: border-box; padding: 18px; border: 1px solid var(--notice-line); border-radius: 16px; background: var(--notice-surface); color: inherit; box-shadow: 0 16px 60px #0005; z-index: 30; text-align: left; font: 14px/1.6 system-ui, "PingFang SC", sans-serif; }
.workspace-notifications__panel header { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.workspace-notifications__panel header > strong { font-size: 16px; }
.workspace-notifications__panel header button { display: grid; place-items: center; width: 28px; height: 28px; padding: 4px; border: 0; background: transparent; color: inherit; cursor: pointer; }
.workspace-notifications__panel header svg { width: 18px; height: 18px; }
.workspace-notifications__panel ul { list-style: none; padding: 0; margin: 16px 0 0; max-height: min(420px, 60dvh); overflow-y: auto; }
.workspace-notifications__panel li { padding: 16px 0; border-top: 1px solid var(--notice-line); }
.workspace-notifications__panel li:last-child { padding-bottom: 0; }
.workspace-notifications__panel p { margin: 8px 0 12px; color: var(--notice-muted); line-height: 1.8; white-space: normal; }
.workspace-notifications .workspace-notifications__action { padding: 6px 0; border: 0; background: transparent; color: inherit; font: inherit; cursor: pointer; text-decoration: underline; text-underline-offset: 4px; }
.workspace-notifications .workspace-notifications__empty { text-align: center; padding: 24px 0; margin-bottom: 0; }
.workspace-notifications button:focus-visible, .workspace-notifications__panel:focus-visible { outline: 2px solid #b5a0df; outline-offset: 3px; }
@media (max-width: 600px) { .workspace-notifications__panel { position: fixed; top: 72px; right: 12px; } }
</style>
