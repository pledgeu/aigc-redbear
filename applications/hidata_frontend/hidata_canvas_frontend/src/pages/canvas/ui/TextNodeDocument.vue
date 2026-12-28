<script setup lang="ts">
import { modelDisplayText } from '@hidata/frontend-sdk/model-display'
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { EditPen, Download, CopyDocument } from '@element-plus/icons-vue'
import { ElIcon, ElMessage } from 'element-plus'
import { renderTextDocument } from '../../../features/canvas/lib/text-document'
import { textDocumentFilename } from '../../../features/canvas/lib/text-document-session'

const TextDocumentEditor = defineAsyncComponent(() => import('./TextDocumentEditor.vue'))

const props = defineProps<{ text: string; title: string; selected: boolean; readonly: boolean; busy: boolean; error?: string; fontSize: number; uiScale: number; toolbarStyle: Record<string, string> }>()
const emit = defineEmits<{ save: [text: string]; font: [size: number] }>()
const opened = ref(false)
const startEditing = ref(false)
const copied = ref(false)
watch(() => props.text, () => { copied.value = false })
const html = computed(() => renderTextDocument(props.text))
const open = (edit = false) => {
  startEditing.value = edit && !props.readonly && !props.busy
  opened.value = true
}
const save = (text: string) => { if (!props.readonly && !props.busy) emit('save', text) }
const copy = async () => {
  try { await navigator.clipboard.writeText(props.text); copied.value = true }
  catch { ElMessage.error('复制失败，请展开正文后手动复制') }
}
const download = () => {
  const url = URL.createObjectURL(new Blob([props.text], { type: 'text/markdown;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url; link.download = textDocumentFilename(props.title, 'md'); link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>

<template>
  <div v-if="selected" class="tap-node-image-tools tap-text-tools" :style="{ ...toolbarStyle, '--image-feature-ui-scale': String(uiScale) }" @pointerdown.stop @mousedown.stop @click.stop>
    <button type="button" aria-label="缩小文本字号" :disabled="fontSize <= 14 || readonly" @click="emit('font', Math.max(14, fontSize - 2))">A−</button>
    <button type="button" aria-label="放大文本字号" :disabled="fontSize >= 32 || readonly" @click="emit('font', Math.min(32, fontSize + 2))">A+</button>
    <button class="tap-image-tool-labeled" type="button" :disabled="!text" @click="copy" aria-label="复制正文"><el-icon><CopyDocument /></el-icon>{{ copied ? '已复制' : '复制' }}</button>
    <button class="tap-image-tool-labeled" type="button" :disabled="readonly || busy" @click="open(true)" aria-label="编辑正文"><el-icon><EditPen /></el-icon>编辑</button>
    <button class="tap-image-tool-labeled" type="button" :disabled="!text" @click="download" aria-label="下载文本"><el-icon><Download /></el-icon>下载</button>
  </div>
  <div class="tap-empty-shell tap-text-empty tap-document-shell" :class="{ 'has-text-content': !!text }" :style="{ '--document-font-size': fontSize + 'px' }" @dblclick.stop="open(true)">
    <div v-if="text" class="canvas-markdown tap-document-preview" tabindex="0" aria-label="文本正文预览" @wheel.stop v-html="html"></div>
    <div v-else class="tap-document-empty"><strong>从一个想法开始</strong><p>双击撰写正文，或在下方描述你想生成的内容</p></div>
    <footer><span>{{ text.length.toLocaleString() }} 字</span><button type="button" @pointerdown.stop @click.stop="open(!text)">{{ text ? '展开全文 ↗' : '撰写文本 ↗' }}</button></footer>
    <p v-if="error && !busy" class="tap-text-error" role="alert">{{ modelDisplayText(error) }}，可在下方重试。</p>
    <div v-if="busy" :class="text ? 'tap-text-generation-status' : 'tap-generation-overlay'" role="status"><div v-if="!text" class="tap-generation-orbit"></div><strong>正在生成文本</strong><span>{{ text ? '原正文仍可阅读、复制和下载' : '生成完成后可编辑和复制' }}</span></div>
  </div>
  <TextDocumentEditor v-if="opened" :text="text" :title="title" :readonly="readonly" :busy="busy" :start-editing="startEditing" @save="save" @close="opened = false" />
</template>
