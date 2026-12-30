import { isHubSeedance25 } from '../../../shared/lib/hub-model.ts'
import { crbDisplayText } from '@hidata/frontend-sdk/model-display'
import { computed, ref, watch } from 'vue'
import type { VNode } from 'vue'
import { isSeedance25OmniModel } from './generation-catalog.ts'

const pageSize = 20
export function modelSearchKey(value: string) {
  return value.normalize('NFKC').toLowerCase().replace(/[\s_·-]+/gu, '')
}

// Temporary Canvas picker policy. Keep saved nodes and the shared catalog intact.
const hiddenVideoCodes = new Set([
  'dreamkey-seedance-2-5',
  'jinchuan-seedance-2-5',
  'xiaojuzi-seedance-2-5-480p-a1',
  'xiaojuzi-seedance-2-5-stable'
])

// Apply last so audio, family and other ordering rules cannot displace RedBear Hub.
// Only promote an option already present in the caller's eligible choices.
export function canvasVideoChoices<T>(choices: readonly T[], codeFor: (choice: T) => string): T[] {
  const visible: T[] = []
  for (const choice of choices) {
    const code = codeFor(choice)
    if (hiddenVideoCodes.has(code)) continue
    if (isHubSeedance25(code)) visible.unshift(choice)
    else visible.push(choice)
  }
  return visible
}

// Keep the current route and Seedance 2.5 omni models on the first page for audio
// references. Never insert a route that failed catalog or media checks.
export function orderAudioReferenceChoices(choices: string[], selected?: string) {
  const rank = (value: string) => value === selected ? 0 : isSeedance25OmniModel(value) ? 1 : 2
  return [...choices].sort((a, b) => rank(a) - rank(b))
}

// Only index entries already authorized by the live, media-aware picker.
export function createCanvasModelMenu(options: {
  choices: () => string[]
  display: (model: string) => string
  badges: (model: string) => string[]
  disabledReason: (model: string) => string
  close: () => void
}) {
  const modelSearchQuery = ref('')
  const modelListLimit = ref(pageSize)
  watch(modelSearchQuery, () => { modelListLimit.value = pageSize })
  const catalog = computed(() => options.choices().map(value => {
    const label = options.display(value)
    const badges = options.badges(value)
    return { value, label, badges, key: [label, value, crbDisplayText(value), ...badges].map(modelSearchKey) }
  }))
  const promptModelOptions = computed(() => {
    const query = modelSearchKey(modelSearchQuery.value)
    return query ? catalog.value.filter(item => item.key.some(key => key.includes(query))) : catalog.value
  })
  const visiblePromptModelOptions = computed(() => promptModelOptions.value
    .slice(0, modelListLimit.value)
    .map(item => ({ ...item, reason: options.disabledReason(item.value) })))

  function resetModelMenu() {
    modelSearchQuery.value = ''
    modelListLimit.value = pageSize
  }
  function focusModelSearch(vnode: VNode) {
    // Avoid popping up a mobile keyboard as soon as the picker opens.
    if (window.matchMedia('(pointer: fine)').matches) vnode.el?.focus({ preventScroll: true })
  }
  function onModelMenuKeydown(event: KeyboardEvent) {
    if (event.isComposing) return
    const menu = event.currentTarget as HTMLElement
    const input = menu.querySelector('input')
    // Search lives inside the generation form. Enter here must never submit it.
    if (event.key === 'Enter' && event.target === input) {
      event.preventDefault()
      if (promptModelOptions.value.length === 1 && modelSearchQuery.value.trim()) {
        menu.querySelector<HTMLButtonElement>('button[data-model-option]:not(:disabled)')?.click()
      }
      return
    }
    if (event.altKey || event.ctrlKey || event.metaKey) return
    if (event.key === 'Escape') {
      event.preventDefault()
      const trigger = menu.previousElementSibling as HTMLButtonElement
      options.close()
      trigger.focus({ preventScroll: true })
      return
    }
    const buttons = Array.from(menu.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'))
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
    event.preventDefault()
    const controls = [input, ...buttons]
    const index = controls.indexOf(event.target as HTMLButtonElement)
    const next = controls[(index + (event.key === 'ArrowDown' ? 1 : -1) + controls.length) % controls.length]
    next?.focus({ preventScroll: true })
    if (next === input) menu.scrollTop = 0
    else next?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
  return {
    modelSearchQuery, modelListLimit, promptModelOptions, visiblePromptModelOptions,
    focusModelSearch, onModelMenuKeydown, resetModelMenu,
  }
}
