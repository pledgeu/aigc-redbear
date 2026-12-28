<template>
  <div ref="editor" class="replacement-editor" role="textbox" aria-label="元素替换描述" aria-multiline="true"
    :contenteditable="disabled ? 'false' : 'plaintext-only'" :aria-readonly="disabled" :data-placeholder="placeholder"
    @input="onInput" @click="refreshMenu" @keyup="onKeyup" @keydown="onKeydown"
    @compositionstart="composing = true" @compositionend="onCompositionEnd" @blur="onBlur" />
  <div v-if="trigger && !disabled" class="replacement-mentions" aria-label="引用替换图片">
    <button v-for="(item, i) in candidates" :key="item.image.url" type="button" :class="{ active: i === active }"
      @mousedown.prevent @click="insertMention(item.index)">
      <img :src="thumbnail(item.image.url)" alt=""><span>图片 {{ item.index + 1 }}</span>
    </button>
    <span v-if="!candidates.length">暂无匹配的替换图片</span>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { placePromptCaret, readPromptSelectionOffset } from '../../../features/canvas/lib/prompt-editor-dom'
import { createPromptDocumentRenderer, readPromptFromEditorNode } from '../../../features/canvas/model/prompt-document'
import { replacementMentionPattern, type ReplacementMedia } from '../../../features/canvas/model/element-replacement'
import { canvasMediaThumbnailUrl as thumbnail } from '../../../features/canvas/model/media-presentation'

const props = defineProps<{ prompt: string; images: ReplacementMedia[]; disabled: boolean; placeholder: string }>()
const emit = defineEmits<{ change: [prompt: string] }>()
const editor = ref<HTMLElement | null>(null)
const trigger = ref<{ start: number; query: string } | null>(null)
const active = ref(0)
const composing = ref(false)
let lastRange: [number, number] | undefined

const { mentionsToEditorHtml } = createPromptDocumentRenderer({
  resolveMentionItem(token) {
    const number = Number(token.slice(2))
    const image = props.images[number - 1]
    return image ? {
      id: image.url, nodeId: image.nodeId || '', kind: 'image', label: `图片 ${number}`,
      url: image.url, previewUrl: thumbnail(image.url), token
    } : null
  },
  resolveSkill: () => undefined,
  selectedSkillToken: () => ''
})

function render(prompt: string) {
  if (!editor.value) return
  const html = mentionsToEditorHtml(prompt, replacementMentionPattern)
  if (editor.value.innerHTML !== html) editor.value.innerHTML = html
}

onMounted(() => render(props.prompt))
watch(() => [props.prompt, props.images], () => {
  // Leave the browser in charge of typing and IME composition until a mention is committed.
  if (!composing.value && (document.activeElement !== editor.value || readPromptFromEditorNode(editor.value) !== props.prompt)) render(props.prompt)
}, { flush: 'post' })

function rememberSelection() {
  const selection = window.getSelection()
  if (editor.value && selection?.rangeCount && editor.value.contains(selection.getRangeAt(0).commonAncestorContainer)) {
    lastRange = [readPromptSelectionOffset(editor.value, props.prompt.length), readPromptSelectionOffset(editor.value, props.prompt.length, 'end')]
  }
}

function refreshMenu() {
  if (composing.value) return
  rememberSelection()
  const text = readPromptFromEditorNode(editor.value)
  const end = lastRange?.[0] ?? text.length
  const match = text.slice(0, end).match(/@([\p{L}\p{N}._-]*)$/u)
  trigger.value = match && lastRange?.[1] === end ? { start: end - match[0].length, query: match[1] || '' } : null
  active.value = 0
}

const candidates = computed(() => props.images.map((image, index) => ({ image, index })).filter(({ image, index }) =>
  (`图片${index + 1} ${image.name}`).toLowerCase().includes((trigger.value?.query || '').toLowerCase())
))

function onInput() {
  if (composing.value || props.disabled) return
  emit('change', readPromptFromEditorNode(editor.value))
  refreshMenu()
}

function onCompositionEnd() {
  composing.value = false
  onInput()
}

function onBlur() {
  rememberSelection()
  trigger.value = null
  if (!composing.value) render(props.prompt)
}

async function insertMention(index: number) {
  if (props.disabled || !props.images[index]) return
  rememberSelection()
  const text = props.prompt
  const [start, end] = lastRange || [text.length, text.length]
  const from = Math.min(trigger.value?.start ?? start, text.length)
  const token = `图片${index + 1}`
  const prompt = text.slice(0, from) + token + text.slice(end)
  trigger.value = null
  emit('change', prompt)
  await nextTick()
  render(props.prompt)
  editor.value?.focus()
  placePromptCaret(editor.value, from + token.length)
  rememberSelection()
}

function onKeydown(event: KeyboardEvent) {
  if (event.isComposing || composing.value || !trigger.value) return
  if (event.key === 'Escape') {
    trigger.value = null
  } else if (candidates.value.length && ['ArrowDown', 'ArrowUp', 'Enter'].includes(event.key)) {
    event.preventDefault()
    if (event.key === 'Enter') void insertMention(candidates.value[active.value]!.index)
    else active.value = (active.value + (event.key === 'ArrowDown' ? 1 : -1) + candidates.value.length) % candidates.value.length
  }
}
function onKeyup(event: KeyboardEvent) {
  if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) refreshMenu()
}
defineExpose({ insertMention })
</script>

<style scoped>
.replacement-editor { box-sizing:border-box; min-height:105px; max-height:210px; overflow:auto; white-space:pre-wrap; overflow-wrap:anywhere; background:#151517; border:1px solid #45454b; border-radius:10px; padding:12px; font-size:13px; line-height:1.85; outline:none }
.replacement-editor:focus { border-color:#a8a8b8 }
.replacement-editor:empty::before { content:attr(data-placeholder); color:#888891; pointer-events:none }
.replacement-editor :deep(.canvas-prompt-mention) { display:inline-flex; align-items:center; gap:4px; min-height:0; padding:1px 5px 1px 2px; margin:0 2px; border-radius:5px; line-height:20px; vertical-align:middle }
.replacement-editor :deep(.canvas-prompt-mention img), .replacement-mentions img { width:20px; height:20px; object-fit:cover; border-radius:3px }
.replacement-editor :deep(.canvas-prompt-mention b) { font:inherit }
.replacement-editor :deep(.canvas-prompt-mention em) { display:none }
.replacement-mentions { display:flex; flex-wrap:wrap; gap:4px; padding:6px; max-height:120px; overflow:auto; background:#151517; border:1px solid #45454b; border-radius:8px; font-size:12px }
.replacement-mentions button { display:flex; align-items:center; gap:4px; background:#252529; border:1px solid transparent; border-radius:4px; color:inherit; cursor:pointer }
.replacement-mentions button:hover, .replacement-mentions button.active { border-color:#a8a8b8 }
</style>
