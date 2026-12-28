<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { EditorContent, useEditor } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import { Markdown } from '@tiptap/markdown'
import { TableKit } from '@tiptap/extension-table'
import { TaskList, TaskItem } from '@tiptap/extension-list'
import Placeholder from '@tiptap/extension-placeholder'
import { renderTextDocument } from '../../../features/canvas/lib/text-document'
import { canSaveTextDraft, reconcileTextDraft, textDocumentFilename } from '../../../features/canvas/lib/text-document-session'
import '../styles/text-document-editor.css'

const props = defineProps<{ text: string; title: string; readonly: boolean; busy: boolean; startEditing: boolean }>()
const emit = defineEmits<{ save: [text: string]; close: [] }>()
const dialog = ref<HTMLDialogElement>()
const sourceInput = ref<HTMLTextAreaElement>()
const bodyContent = ref<HTMLDivElement>()
const outlineOpen = ref(false)
const mode = ref<'edit' | 'read' | 'source'>(props.startEditing && !props.readonly && !props.busy ? 'edit' : 'read')
const base = ref(props.text)
const draft = ref(props.text)
const zoom = ref(100)
const fullscreen = ref(false)
const closeRequested = ref(false)
const copyState = ref('')
const dirty = computed(() => draft.value !== base.value)
const conflict = computed(() => props.text !== base.value)
const editable = computed(() => !props.readonly && !props.busy)
const canSave = computed(() => canSaveTextDraft(base.value, props.text, props.readonly, props.busy))
const preview = computed(() => renderTextDocument(draft.value))
let baselineMarkdown = ''
const outline = computed(() => [...new DOMParser().parseFromString(preview.value, 'text/html').querySelectorAll('h1,h2,h3,h4,h5,h6')].map(heading => ({ text: heading.textContent || '无标题', level: Number(heading.tagName.slice(1)) })))
const editor = useEditor({
  extensions: [
    StarterKit.configure({ link: { openOnClick: false }, underline: false, trailingNode: false }),
    TableKit.configure({ table: { resizable: false } }),
    TaskList, TaskItem.configure({ nested: true }),
    Placeholder.configure({ placeholder: '开始撰写正文，或粘贴已有内容。输入 #、- 可快捷排版…' }),
    Markdown.configure({ markedOptions: { gfm: true, breaks: true } })
  ],
  content: props.text,
  contentType: 'markdown',
  editable: editable.value,
  editorProps: { attributes: { role: 'textbox', 'aria-label': '文本正文', 'aria-multiline': 'true', spellcheck: 'false' } },
  onCreate: ({ editor }) => { baselineMarkdown = editor.getMarkdown() },
  onUpdate: ({ editor }) => {
    const markdown = editor.getMarkdown()
    draft.value = markdown === baselineMarkdown ? base.value : markdown
    copyState.value = ''
  }
})
watch(editable, value => editor.value?.setEditable(value, false))
watch(draft, () => { copyState.value = '' })
watch(() => props.text, incoming => {
  const next = reconcileTextDraft(base.value, draft.value, incoming)
  const baselineChanged = base.value !== next.base
  base.value = next.base
  if (draft.value !== next.draft || baselineChanged) {
    draft.value = next.draft
    editor.value?.commands.setContent(next.draft, { contentType: 'markdown', emitUpdate: false })
    baselineMarkdown = editor.value?.getMarkdown() || ''
  }
})
async function setMode(next: typeof mode.value) {
  if (mode.value === 'source') editor.value?.commands.setContent(draft.value, { contentType: 'markdown', emitUpdate: false })
  mode.value = next
  await nextTick()
  if (next === 'edit' && editable.value) editor.value?.commands.focus()
  if (next === 'source') sourceInput.value?.focus()
}
function useLatest() {
  base.value = props.text
  draft.value = props.text
  closeRequested.value = false
  editor.value?.commands.setContent(props.text, { contentType: 'markdown', emitUpdate: false })
  baselineMarkdown = editor.value?.getMarkdown() || ''
}
function jumpToHeading(index: number) {
  if (mode.value === 'edit' && editor.value) {
    let current = 0
    let position: number | undefined
    editor.value.state.doc.descendants((node, pos) => {
      if (node.type.name === 'heading' && current++ === index) position = pos + 1
    })
    if (position !== undefined) editor.value.chain().setTextSelection(position).focus().scrollIntoView().run()
  } else bodyContent.value?.querySelectorAll('.text-document-reading :is(h1,h2,h3,h4,h5,h6)')[index]?.scrollIntoView({ block: 'start' })
}
function requestClose() { if (dirty.value) closeRequested.value = true; else emit('close') }
function save() {
  if (!canSave.value) return
  if (dirty.value) emit('save', draft.value)
  emit('close')
}
async function copy() {
  try { await navigator.clipboard.writeText(draft.value); copyState.value = '已复制' }
  catch { copyState.value = '复制失败，请切换源码后手动复制' }
}
function download(extension: 'md' | 'txt') {
  const url = URL.createObjectURL(new Blob([draft.value], { type: `${extension === 'md' ? 'text/markdown' : 'text/plain'};charset=utf-8` }))
  const link = document.createElement('a')
  link.href = url; link.download = textDocumentFilename(props.title, extension); link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
function onKey(event: KeyboardEvent) {
  // The canvas has its own undo/delete/save shortcuts; this dialog owns input.
  event.stopPropagation()
  if (!event.isComposing && (event.metaKey || event.ctrlKey) && (event.key === 'Enter' || event.key.toLowerCase() === 's')) {
    event.preventDefault(); save()
  }
}
const formats = computed(() => [
  { label: 'H1', name: '一级标题', active: editor.value?.isActive('heading', { level: 1 }), run: () => editor.value?.chain().focus().toggleHeading({ level: 1 }).run() },
  { label: 'H2', name: '二级标题', active: editor.value?.isActive('heading', { level: 2 }), run: () => editor.value?.chain().focus().toggleHeading({ level: 2 }).run() },
  { label: 'H3', name: '三级标题', active: editor.value?.isActive('heading', { level: 3 }), run: () => editor.value?.chain().focus().toggleHeading({ level: 3 }).run() },
  { label: 'B', name: '粗体', active: editor.value?.isActive('bold'), run: () => editor.value?.chain().focus().toggleBold().run() },
  { label: 'I', name: '斜体', active: editor.value?.isActive('italic'), run: () => editor.value?.chain().focus().toggleItalic().run() },
  { label: 'S', name: '删除线', active: editor.value?.isActive('strike'), run: () => editor.value?.chain().focus().toggleStrike().run() },
  { label: '‹›', name: '行内代码', active: editor.value?.isActive('code'), run: () => editor.value?.chain().focus().toggleCode().run() },
  { label: '•', name: '无序列表', active: editor.value?.isActive('bulletList'), run: () => editor.value?.chain().focus().toggleBulletList().run() },
  { label: '1.', name: '有序列表', active: editor.value?.isActive('orderedList'), run: () => editor.value?.chain().focus().toggleOrderedList().run() },
  { label: '☑', name: '任务列表', active: editor.value?.isActive('taskList'), run: () => editor.value?.chain().focus().toggleTaskList().run() },
  { label: '❞', name: '引用', active: editor.value?.isActive('blockquote'), run: () => editor.value?.chain().focus().toggleBlockquote().run() },
  { label: '</>', name: '代码块', active: editor.value?.isActive('codeBlock'), run: () => editor.value?.chain().focus().toggleCodeBlock().run() },
  { label: '—', name: '分割线', run: () => editor.value?.chain().focus().setHorizontalRule().run() },
  { label: '表格', name: '插入表格', run: () => editor.value?.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run() },
  { label: 'Tx', name: '清除格式', run: () => editor.value?.chain().focus().unsetAllMarks().clearNodes().run() }
])
onMounted(async () => {
  dialog.value?.showModal()
  await nextTick()
  if (mode.value === 'edit') editor.value?.commands.focus('start')
})
onBeforeUnmount(() => { editor.value?.destroy(); dialog.value?.close() })
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="text-document-editor" :class="{ 'is-fullscreen': fullscreen }" :aria-label="`文本编辑器：${title}`" @cancel.prevent="requestClose" @keydown="onKey" @pointerdown.stop @mousedown.stop @click.stop @wheel.stop>
      <header class="text-document-header">
        <div><small>文本正文 <span v-if="dirty">· 未保存</span></small><h2>{{ title }}</h2></div>
        <nav aria-label="正文操作"><button type="button" :disabled="!draft" @click="copy">{{ copyState === '已复制' ? '已复制' : '复制' }}</button><button type="button" :disabled="!draft" @click="download('md')">下载 .md</button><button type="button" :disabled="!draft" @click="download('txt')">下载 .txt</button><button type="button" @click="fullscreen = !fullscreen">{{ fullscreen ? '退出全屏' : '全屏' }}</button><button type="button" aria-label="关闭文本编辑器" @click="requestClose">×</button></nav>
      </header>
      <div class="text-document-modes" role="group" aria-label="正文视图">
        <button v-if="outline.length && mode !== 'source'" type="button" :aria-expanded="outlineOpen" @click="outlineOpen = !outlineOpen">目录</button>
        <button type="button" :aria-pressed="mode === 'edit'" @click="setMode('edit')">排版编辑</button><button type="button" :aria-pressed="mode === 'read'" @click="setMode('read')">阅读</button><button type="button" :aria-pressed="mode === 'source'" @click="setMode('source')">Markdown 源码</button>
        <span>{{ readonly ? '只读正文' : busy ? '生成中，可阅读和导出原正文' : '正文独立保存，可继续连接到图片与视频节点' }}</span>
      </div>
      <div v-if="conflict" class="text-document-notice" role="alert">正文已在其他位置更新。你的草稿仍保留，可先复制或下载，再载入最新正文。<button type="button" @click="useLatest">载入最新正文</button></div>
      <div v-if="mode === 'edit'" class="text-document-formats" role="toolbar" aria-label="正文格式">
        <button v-for="item in formats" :key="item.name" type="button" :aria-label="item.name" :title="item.name" :aria-pressed="item.active" :disabled="!editable" @mousedown.prevent @click="item.run">{{ item.label }}</button>
        <i></i><button type="button" aria-label="撤销正文修改" :disabled="!editable || !editor?.can().undo()" @click="editor?.chain().focus().undo().run()">↶</button><button type="button" aria-label="重做正文修改" :disabled="!editable || !editor?.can().redo()" @click="editor?.chain().focus().redo().run()">↷</button>
        <template v-if="editor?.isActive('table')"><i></i><button :disabled="!editable" @click="editor?.chain().focus().addRowAfter().run()">加行</button><button :disabled="!editable" @click="editor?.chain().focus().addColumnAfter().run()">加列</button><button :disabled="!editable" @click="editor?.chain().focus().deleteTable().run()">删除表格</button></template>
      </div>
      <div class="text-document-workspace">
      <nav v-if="outlineOpen && mode !== 'source'" class="text-document-outline" aria-label="正文目录"><strong>目录</strong><button v-for="(heading, index) in outline" :key="index" type="button" :style="{ paddingLeft: `${12 + (heading.level - 1) * 10}px` }" @click="jumpToHeading(index)">{{ heading.text }}</button></nav>
      <div ref="bodyContent" class="text-document-body" :style="{ '--text-editor-size': `${17 * zoom / 100}px` }">
        <EditorContent v-show="mode === 'edit'" :editor="editor" class="canvas-markdown text-document-rich" />
        <article v-if="mode === 'read'" class="canvas-markdown text-document-reading" aria-label="正文预览" v-html="preview"></article>
        <textarea v-if="mode === 'source'" ref="sourceInput" v-model="draft" :readonly="!editable" class="text-document-source" aria-label="Markdown 正文源码" spellcheck="false"></textarea>
      </div>
      </div>
      <div v-if="closeRequested" class="text-document-notice" role="alert"><span>正文有未保存的修改。</span><button type="button" @click="closeRequested = false">继续编辑</button><button type="button" @click="emit('close')">放弃修改</button><button type="button" :disabled="!canSave" @click="save">保存并关闭</button></div>
      <footer class="text-document-footer"><div class="text-document-zoom" role="group" aria-label="正文阅读缩放"><button type="button" aria-label="缩小正文" :disabled="zoom <= 75" @click="zoom -= 25">−</button><button type="button" aria-label="重置正文缩放" @click="zoom = 100">{{ zoom }}%</button><button type="button" aria-label="放大正文" :disabled="zoom >= 200" @click="zoom += 25">＋</button></div><span role="status">{{ copyState || `${draft.length.toLocaleString()} 字${dirty ? ' · 未保存' : ''}` }}</span><div><button type="button" @click="requestClose">{{ dirty ? '取消' : '关闭' }}</button><button v-if="!readonly" type="button" class="is-primary" :disabled="!canSave || !dirty" title="⌘/Ctrl + Enter 保存正文" @click="save">保存正文</button></div></footer>
    </dialog>
  </Teleport>
</template>
