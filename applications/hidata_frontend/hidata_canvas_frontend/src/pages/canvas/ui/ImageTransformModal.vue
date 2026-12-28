<template>
  <section ref="dialog" class="image-transform" role="dialog" aria-modal="true" aria-label="图片自由变换与背景填充" tabindex="-1" @keydown.stop="onKeydown" @wheel.stop @pointerdown.stop @click.stop>
    <header class="image-transform__header">
      <div class="image-transform__heading"><span class="image-transform__mark" aria-hidden="true">✦</span><strong>图像工作室</strong><small :title="title">{{ title || '图片' }}</small></div>
      <div class="image-transform__actions">
        <button type="button" class="image-transform__reset" :disabled="!ready || saving" title="重置编辑" @click="reset">重置</button>
        <button type="button" class="image-transform__close" aria-label="关闭自由变换" :disabled="saving" @click="emit('close')">×</button>
      </div>
    </header>
    <div class="image-transform__body">
      <div class="image-transform__workspace">
        <div class="image-transform__toolbar">
          <span>自由变换</span>
          <button type="button" :disabled="!ready || saving" title="缩放图片并居中留白" @click="fitImage(.8)">留白</button>
          <button type="button" :disabled="!ready || saving" title="图片适合画布" @click="fitImage(1)">适应</button>
          <button type="button" :disabled="!ready || saving" title="图片居中" @click="centerImage">居中</button>
        </div>
        <div ref="viewport" class="image-transform__viewport">
          <div v-if="ready" class="image-transform__artboard" :style="artboardStyle">
            <div class="image-transform__clip" :style="{ backgroundColor: background }">
              <img :src="previewUrl" alt="待变换图片" draggable="false" :style="layerStyle" @dragstart.prevent>
            </div>
            <div class="image-transform__selection" :style="layerStyle" @pointerdown="startDrag($event, 'move')">
              <button v-for="handle in handles" :key="handle" type="button" class="image-transform__handle" :class="`is-${handle}`" :aria-label="`拉伸图片 ${handle}`" @pointerdown.stop="startDrag($event, handle)"></button>
            </div>
          </div>
          <div v-if="ready" class="image-transform__dimensions" :class="{ 'is-dragging': dragging }" title="当前图片尺寸，随拉伸实时更新">{{ Math.round(layer.width) }} × {{ Math.round(layer.height) }} <small>px</small></div>
          <div v-if="!ready" class="image-transform__status" role="status">
            <template v-if="loadError || error"><strong>图片加载失败</strong><span>{{ loadError || error }}</span><button type="button" @click="emit('retry')">重新加载</button></template>
            <template v-else>正在载入原始图片…</template>
          </div>
        </div>
        <div class="image-transform__caption"><span>画布 {{ canvasWidth }} × {{ canvasHeight }} px</span><span title="预览比例，不影响导出尺寸">{{ Math.round(scale * 100) }}%</span><button type="button" title="拖动图片移动；拖动边角缩放；Shift 临时切换比例锁定" aria-label="操作提示：拖动图片移动，拖动边角缩放，Shift 临时切换比例锁定">?</button></div>
      </div>
      <aside class="image-transform__settings">
        <fieldset :disabled="!ready || saving">
          <h3>背景</h3>
          <div class="image-transform__swatches">
            <button v-for="color in colors" :key="color" type="button" :class="{ 'is-selected': background === color, 'is-transparent': color === 'transparent' }" :style="color === 'transparent' ? {} : { background: color }" :aria-label="color === 'transparent' ? '透明背景' : `背景 ${color}`" :aria-pressed="background === color" @click="setBackground(color)"></button>
          </div>
          <div class="image-transform__color">
            <input type="color" aria-label="自定义背景颜色" :value="background === 'transparent' ? '#ffffff' : background" @input="setBackground(($event.target as HTMLInputElement).value)">
            <input type="text" aria-label="背景十六进制色值" :value="background" maxlength="11" @change="changeColor" @keydown.enter="($event.target as HTMLInputElement).blur()">
          </div>
          <div class="image-transform__section">
            <h3>图片 <small>px</small></h3>
            <div class="image-transform__pair">
              <label>宽度<input type="number" min="1" :value="Math.round(layer.width)" @change="changeLayer('width', $event)"></label>
              <label>高度<input type="number" min="1" :value="Math.round(layer.height)" @change="changeLayer('height', $event)"></label>
            </div>
            <label class="image-transform__lock" title="关闭后可分别拉伸宽度与高度"><input v-model="locked" type="checkbox"> 锁定比例</label>
          </div>
          <div class="image-transform__section">
            <h3>指定尺寸 <small>px</small></h3>
            <div class="image-transform__pair" @keydown.enter.prevent="applyTargetSize">
              <label>宽度<input v-model="targetWidth" type="number" min="32" max="8192" step="1" aria-label="目标宽度" @input="sizeError = ''"></label>
              <label>高度<input v-model="targetHeight" type="number" min="32" max="8192" step="1" aria-label="目标高度" @input="sizeError = ''"></label>
            </div>
            <button type="button" class="image-transform__apply-size" title="将图片和画布同时调整为指定宽高，不受比例锁定限制" @click="applyTargetSize">应用到图片与画布</button>
            <p v-if="sizeError" class="image-transform__error" role="alert">{{ sizeError }}</p>
          </div>
          <details class="image-transform__section">
            <summary>仅调整画布 <span>px</span></summary>
            <div class="image-transform__pair">
              <label>宽度<input type="number" min="32" max="8192" :value="canvasWidth" @change="changeCanvas('width', $event)"></label>
              <label>高度<input type="number" min="32" max="8192" :value="canvasHeight" @change="changeCanvas('height', $event)"></label>
            </div>
          </details>
        </fieldset>
      </aside>
    </div>
    <footer class="image-transform__footer">
      <span role="status">{{ error && ready ? error : 'PNG · 保存为副本' }}</span>
      <button type="button" :disabled="saving" @click="emit('close')">取消</button>
      <button type="button" class="image-transform__save" :disabled="!ready || saving" @click="save">{{ saving ? '正在保存…' : '保存到画布' }}</button>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{ sourceBlob: Blob | null; title: string; loadError: string }>()
const emit = defineEmits<{ close: []; retry: []; save: [payload: { blob: Blob; width: number; height: number }] }>()
type Rect = { x: number; y: number; width: number; height: number }
type Handle = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w'
const handles: Handle[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']
const colors = ['transparent', '#ffffff', '#111111', '#f5f1e8', '#d8ebff', '#ffe3ea', '#e7f6e7']
const dialog = ref<HTMLElement>()
const viewport = ref<HTMLElement>()
const viewportSize = ref({ width: 640, height: 480 })
const previewUrl = ref('')
const ready = ref(false)
const saving = ref(false)
const error = ref('')
const locked = ref(true)
const background = ref('#ffffff')
const dragging = ref(false)
const targetWidth = ref<number | string>(1024)
const targetHeight = ref<number | string>(1024)
const sizeError = ref('')
const canvasWidth = ref(1024)
const canvasHeight = ref(1024)
const layer = ref<Rect>({ x: 0, y: 0, width: 1024, height: 1024 })
let bitmap: ImageBitmap | null = null
let observer: ResizeObserver | undefined
let loadSequence = 0
let disposed = false
let drag: { pointerId: number; target: HTMLElement; handle: Handle | 'move'; x: number; y: number; scale: number; origin: Rect } | null = null
// Leave room for transform handles while letting the artboard fill the editor.
const scale = computed(() => Math.max(.001, Math.min((viewportSize.value.width - 48) / canvasWidth.value, (viewportSize.value.height - 48) / canvasHeight.value, 1)))
const artboardStyle = computed(() => ({ width: `${canvasWidth.value * scale.value}px`, height: `${canvasHeight.value * scale.value}px` }))
const layerStyle = computed(() => ({ left: `${layer.value.x * scale.value}px`, top: `${layer.value.y * scale.value}px`, width: `${layer.value.width * scale.value}px`, height: `${layer.value.height * scale.value}px` }))

function centerImage() {
  layer.value = { ...layer.value, x: (canvasWidth.value - layer.value.width) / 2, y: (canvasHeight.value - layer.value.height) / 2 }
}
function fitImage(factor: number) {
  if (!bitmap) return
  const ratio = Math.min(canvasWidth.value / bitmap.width, canvasHeight.value / bitmap.height) * factor
  layer.value = { x: 0, y: 0, width: bitmap.width * ratio, height: bitmap.height * ratio }
  centerImage()
}
function reset() {
  if (!bitmap) return
  // Keep exports within a predictable browser memory budget.
  const factor = Math.min(1, 8192 / Math.max(bitmap.width, bitmap.height), Math.sqrt(32_000_000 / (bitmap.width * bitmap.height)))
  canvasWidth.value = Math.max(32, Math.floor(bitmap.width * factor))
  canvasHeight.value = Math.max(32, Math.floor(bitmap.height * factor))
  background.value = '#ffffff'
  targetWidth.value = canvasWidth.value
  targetHeight.value = canvasHeight.value
  sizeError.value = ''
  locked.value = true
  fitImage(1)
  error.value = ''
}
function setBackground(color: string) {
  background.value = color
}
function applyTargetSize() {
  if (!ready.value || saving.value) return
  const width = Number(targetWidth.value)
  const height = Number(targetHeight.value)
  if (![width, height].every(value => Number.isInteger(value) && value >= 32 && value <= 8192)) {
    sizeError.value = '请输入 32–8192 之间的整数像素'
    return
  }
  if (width * height > 32_000_000) {
    sizeError.value = '总像素不能超过 3200 万，请减小尺寸'
    return
  }
  endDrag()
  canvasWidth.value = width
  canvasHeight.value = height
  // Explicit width/height pairs set the new aspect ratio, independent of drag locking.
  layer.value = { x: 0, y: 0, width, height }
  targetWidth.value = width
  targetHeight.value = height
  sizeError.value = ''
  error.value = ''
}
function changeCanvas(axis: 'width' | 'height', event: Event) {
  const input = event.target as HTMLInputElement
  const value = Number(input.value)
  const current = axis === 'width' ? canvasWidth : canvasHeight
  const other = axis === 'width' ? canvasHeight : canvasWidth
  const before = current.value
  if (Number.isFinite(value) && value > 0) {
    current.value = Math.max(32, Math.min(8192, Math.floor(32_000_000 / other.value), Math.round(value)))
    layer.value = { ...layer.value, [axis === 'width' ? 'x' : 'y']: layer.value[axis === 'width' ? 'x' : 'y'] + (current.value - before) / 2 }
  }
  input.value = String(current.value)
}
function changeLayer(axis: 'width' | 'height', event: Event) {
  const input = event.target as HTMLInputElement
  const value = Number(input.value)
  if (Number.isFinite(value) && value > 0) {
    const factor = Math.min(32768 / layer.value.width, 32768 / layer.value.height, Math.max(1, value) / layer.value[axis])
    const width = axis === 'width' || locked.value ? layer.value.width * factor : layer.value.width
    const height = axis === 'height' || locked.value ? layer.value.height * factor : layer.value.height
    layer.value = { x: layer.value.x + (layer.value.width - width) / 2, y: layer.value.y + (layer.value.height - height) / 2, width, height }
  }
  input.value = String(Math.round(layer.value[axis]))
}
function changeColor(event: Event) {
  const input = event.target as HTMLInputElement
  const value = input.value.trim().toLowerCase()
  if (value === 'transparent' || /^#[\da-f]{6}$/.test(value)) setBackground(value)
  else if (/^#[\da-f]{3}$/.test(value)) setBackground('#' + [...value.slice(1)].map(char => char + char).join(''))
  input.value = background.value
}
function startDrag(event: PointerEvent, handle: Handle | 'move') {
  if (event.button !== 0 || saving.value) return
  event.preventDefault()
  endDrag()
  const target = event.currentTarget as HTMLElement
  target.setPointerCapture(event.pointerId)
  drag = { pointerId: event.pointerId, target, handle, x: event.clientX, y: event.clientY, scale: scale.value, origin: { ...layer.value } }
  dragging.value = true
  window.addEventListener('pointermove', moveDrag)
  window.addEventListener('pointerup', endDrag)
  window.addEventListener('pointercancel', cancelDrag)
  window.addEventListener('blur', cancelDrag)
}
function moveDrag(event: PointerEvent) {
  if (!drag || event.pointerId !== drag.pointerId) return
  const dx = (event.clientX - drag.x) / drag.scale
  const dy = (event.clientY - drag.y) / drag.scale
  const { origin: o, handle: h } = drag
  if (h === 'move') {
    layer.value = { ...o, x: Math.min(canvasWidth.value - 1, Math.max(1 - o.width, o.x + dx)), y: Math.min(canvasHeight.value - 1, Math.max(1 - o.height, o.y + dy)) }
    return
  }
  const horizontal = h.includes('e') || h.includes('w')
  const vertical = h.includes('n') || h.includes('s')
  const sx = h.includes('w') ? -1 : 1
  const sy = h.includes('n') ? -1 : 1
  let width = horizontal ? Math.max(1, Math.min(32768, o.width + sx * dx)) : o.width
  let height = vertical ? Math.max(1, Math.min(32768, o.height + sy * dy)) : o.height
  if (locked.value !== event.shiftKey) {
    const desired = horizontal && vertical ? 1 + (sx * dx * o.width + sy * dy * o.height) / (o.width ** 2 + o.height ** 2) : horizontal ? width / o.width : height / o.height
    const factor = Math.max(1 / Math.min(o.width, o.height), Math.min(32768 / Math.max(o.width, o.height), desired))
    width = o.width * factor
    height = o.height * factor
  }
  layer.value = { x: h.includes('w') ? o.x + o.width - width : horizontal ? o.x : o.x + (o.width - width) / 2, y: h.includes('n') ? o.y + o.height - height : vertical ? o.y : o.y + (o.height - height) / 2, width, height }
}
function endDrag() {
  if (drag?.target.hasPointerCapture(drag.pointerId)) drag.target.releasePointerCapture(drag.pointerId)
  drag = null
  dragging.value = false
  window.removeEventListener('pointermove', moveDrag)
  window.removeEventListener('pointerup', endDrag)
  window.removeEventListener('pointercancel', cancelDrag)
  window.removeEventListener('blur', cancelDrag)
}
function cancelDrag() {
  if (drag) layer.value = { ...drag.origin }
  endDrag()
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && !saving.value) { event.preventDefault(); if (drag) cancelDrag(); else emit('close') }
  if (event.key === 'Tab') {
    const focusable = Array.from(dialog.value?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), summary') || []).filter(el => !el.closest('fieldset:disabled') && el.getClientRects().length > 0)
    const first = focusable[0], last = focusable.at(-1)
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.value)) { event.preventDefault(); last?.focus() }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
  }
}
async function save() {
  if (!bitmap || !ready.value || saving.value) return
  endDrag()
  saving.value = true
  error.value = ''
  try {
    const output = document.createElement('canvas')
    output.width = canvasWidth.value
    output.height = canvasHeight.value
    const ctx = output.getContext('2d')
    if (!ctx) throw new Error('无法创建图片，请缩小画布后重试')
    if (background.value !== 'transparent') { ctx.fillStyle = background.value; ctx.fillRect(0, 0, output.width, output.height) }
    ctx.imageSmoothingEnabled = true
    ctx.imageSmoothingQuality = 'high'
    const { x, y, width, height } = layer.value
    ctx.drawImage(bitmap, x, y, width, height)
    const blob = await new Promise<Blob>((resolve, reject) => output.toBlob(value => value ? resolve(value) : reject(new Error('图片导出失败，请重试')), 'image/png'))
    if (!disposed) emit('save', { blob, width: output.width, height: output.height })
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '图片保存失败' }
  finally { saving.value = false }
}
watch(() => props.sourceBlob, async blob => {
  const sequence = ++loadSequence
  ready.value = false
  error.value = ''
  if (!blob) return
  try {
    const decoded = await createImageBitmap(blob)
    if (disposed || sequence !== loadSequence) { decoded.close(); return }
    bitmap?.close()
    bitmap = decoded
    if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
    previewUrl.value = URL.createObjectURL(blob)
    reset()
    ready.value = true
  } catch { if (!disposed && sequence === loadSequence) error.value = '无法解码这张图片，请重新加载' }
}, { immediate: true })
onMounted(async () => {
  await nextTick()
  dialog.value?.focus()
  observer = new ResizeObserver(entries => { const rect = entries[0]?.contentRect; if (rect) viewportSize.value = { width: rect.width, height: rect.height } })
  if (viewport.value) observer.observe(viewport.value)
})
onBeforeUnmount(() => { disposed = true; loadSequence++; endDrag(); observer?.disconnect(); bitmap?.close(); if (previewUrl.value) URL.revokeObjectURL(previewUrl.value) })
</script>

<style scoped>
.image-transform { position: absolute; inset: 0; margin: auto; box-sizing: border-box; width: min(1600px, calc(100vw - 32px)); height: calc(100dvh - 32px); display: flex; flex-direction: column; border: 1px solid #ffffff18; border-radius: 18px; background: #1b1d21; color: #e9ebef; box-shadow: 0 32px 120px #0009; overflow: hidden; outline: none; font: 13px/1.5 Inter, 'PingFang SC', sans-serif; }
.image-transform button, .image-transform input { font: inherit; box-sizing: border-box; }
.image-transform button { border: 1px solid #42454c; border-radius: 8px; background: #292c32; color: #e8eaf0; padding: 7px 12px; cursor: pointer; }
.image-transform button:hover { background: #363b43; }
.image-transform button { transition: background .15s, border-color .15s, box-shadow .15s; }
.image-transform button:disabled, .image-transform fieldset:disabled { opacity: .45; cursor: default; }
.image-transform button:focus-visible, .image-transform input:focus-visible { outline: 2px solid #78aaff; outline-offset: 2px; }
.image-transform__header { display: flex; flex: none; align-items: center; justify-content: space-between; gap: 20px; padding: 14px 22px; border-bottom: 1px solid #ffffff0d; }
.image-transform__header div { min-width: 0; }
.image-transform__heading, .image-transform__actions { display: flex; align-items: center; gap: 14px; }
.image-transform__heading strong { flex: none; font-size: 15px; font-weight: 600; letter-spacing: .04em; }
.image-transform__heading small { color: #7f8590; border-left: 1px solid #ffffff15; padding-left: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 36vw; }
.image-transform__mark { color: #acbfff; font-size: 23px; }
.image-transform .image-transform__close { font-size: 24px; line-height: 28px; border: 0; background: transparent; padding: 0 6px; color: #8e95a2; }
.image-transform .image-transform__reset { border: 0; background: transparent; color: #9ca4b2; font-size: 12px; }
.image-transform__body { display: grid; grid-template-columns: minmax(0, 1fr) 272px; flex: 1; min-height: 0; }
.image-transform__workspace { position: relative; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: radial-gradient(ellipse at center, #202329, #121418 80%); }
.image-transform__toolbar { display: flex; align-items: center; gap: 4px; padding: 12px 20px; flex-wrap: wrap; }
.image-transform__toolbar span { margin-right: auto; color: #828b99; font-size: 11px; letter-spacing: .06em; }
.image-transform__toolbar button { padding: 5px 13px; font-size: 12px; border: 1px solid #ffffff08; background: #ffffff05; color: #aeb6c4; }
.image-transform__viewport { position: relative; flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; overflow: hidden; touch-action: none; }
.image-transform__artboard { position: relative; flex: none; box-shadow: 0 5px 30px #0007; background: repeating-conic-gradient(#d4d4d4 0% 25%, #f3f3f3 0% 50%) 0 0 / 16px 16px; }
.image-transform__clip { position: absolute; inset: 0; overflow: hidden; }
.image-transform__clip img { position: absolute; max-width: none; max-height: none; user-select: none; pointer-events: none; object-fit: fill; }
.image-transform__selection { position: absolute; outline: 1px solid #528fff; cursor: move; touch-action: none; }
.image-transform .image-transform__handle { position: absolute; width: 10px; height: 10px; min-width: 0; padding: 0; border: 1px solid #367df0; border-radius: 1px; background: #fff; }
.image-transform__handle::after { content: ''; position: absolute; inset: -5px; }
.image-transform__handle.is-nw { left: -5px; top: -5px; cursor: nwse-resize; }
.image-transform__handle.is-n { left: calc(50% - 5px); top: -5px; cursor: ns-resize; }
.image-transform__handle.is-ne { right: -5px; top: -5px; cursor: nesw-resize; }
.image-transform__handle.is-e { right: -5px; top: calc(50% - 5px); cursor: ew-resize; }
.image-transform__handle.is-se { right: -5px; bottom: -5px; cursor: nwse-resize; }
.image-transform__handle.is-s { left: calc(50% - 5px); bottom: -5px; cursor: ns-resize; }
.image-transform__handle.is-sw { left: -5px; bottom: -5px; cursor: nesw-resize; }
.image-transform__handle.is-w { left: -5px; top: calc(50% - 5px); cursor: ew-resize; }
.image-transform__caption { display: flex; align-items: center; gap: 16px; padding: 10px 20px; font-size: 11px; color: #737d8e; font-variant-numeric: tabular-nums; }
.image-transform__caption span:first-child { margin-right: auto; }
.image-transform__caption button { width: 20px; height: 20px; padding: 0; border-radius: 50%; color: #8d97a7; background: transparent; font-size: 11px; }
.image-transform__settings { padding: 24px 20px; border-left: 1px solid #ffffff0d; overflow-y: auto; }
.image-transform fieldset { min-width: 0; margin: 0; padding: 0; border: 0; }
.image-transform h3 { margin: 0 0 18px; font-size: 12px; font-weight: 600; letter-spacing: .06em; }
.image-transform h3:first-child { margin-top: 0; }
.image-transform__pair { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.image-transform__pair label { display: grid; gap: 7px; color: #828b99; font-size: 11px; }
.image-transform input:not([type=checkbox]) { width: 100%; min-width: 0; border: 1px solid #ffffff0e; border-radius: 8px; background: #ffffff04; color: #d6dbe5; padding: 9px 10px; font-variant-numeric: tabular-nums; }
.image-transform__lock { display: flex; align-items: center; gap: 6px; margin-top: 14px; color: #8f99a9; font-size: 11px; }
.image-transform input[type=checkbox] { accent-color: #508bff; }
.image-transform__section { border-top: 1px solid #ffffff0d; margin-top: 24px; padding-top: 24px; }
.image-transform__section summary { cursor: pointer; font-size: 12px; color: #a6aebb; }
.image-transform__section summary span { float: right; color: #646e7c; font-size: 10px; }
.image-transform__section[open] summary { margin-bottom: 16px; }
.image-transform h3 small { float: right; font-size: 10px; font-weight: 400; color: #788497; }
.image-transform .image-transform__apply-size { width: 100%; margin-top: 12px; border-color: #9eb7ff30; background: #9eb7ff0c; color: #bbcafa; font-size: 12px; }
.image-transform .image-transform__apply-size:hover { background: #9eb7ff20; }
.image-transform__error { margin-top: 14px; color: #ffb3ad; font-size: 11px; overflow-wrap: anywhere; }
.image-transform__dimensions { position: absolute; bottom: 8px; left: 50%; transform: translateX(-50%); padding: 6px 12px; border: 1px solid #ffffff20; border-radius: 8px; background: #20242ef0; color: #d3dbe9; box-shadow: 0 4px 16px #0003; font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; pointer-events: none; }
.image-transform__dimensions small { color: #8997ad; font-size: 10px; }
.image-transform__dimensions.is-dragging { color: #e2ebff; border-color: #80a6ff80; background: #233556f5; }
.image-transform__swatches { display: flex; gap: 7px; flex-wrap: wrap; }
.image-transform__swatches button { width: 26px; height: 26px; padding: 0; border: 1px solid #ffffff30; border-radius: 50%; }
.image-transform .is-transparent { background: repeating-conic-gradient(#aaa 0% 25%, white 0% 50%) 0 0 / 10px 10px; }
.image-transform__swatches .is-selected { outline: 2px solid #73a5ff; outline-offset: 2px; }
.image-transform__color { display: grid; grid-template-columns: 38px 1fr; gap: 8px; margin-top: 18px; }
.image-transform__color input[type=color] { height: 38px; padding: 5px; cursor: pointer; }
.image-transform__footer { display: flex; flex: none; align-items: center; gap: 10px; padding: 12px 22px; border-top: 1px solid #ffffff0d; }
.image-transform__footer span { flex: 1; color: #7f8999; font-size: 11px; }
.image-transform .image-transform__save { background: #d5dfff; color: #202b47; border-color: #d5dfff; font-weight: 600; padding: 8px 20px; }
.image-transform .image-transform__save:hover:not(:disabled) { background: #e5ebff; }
.image-transform__status { display: grid; gap: 12px; text-align: center; max-width: 85%; color: #acb5c3; }
@media (max-width: 720px) { .image-transform { width: calc(100vw - 16px); height: calc(100dvh - 16px); } .image-transform__body { grid-template-columns: minmax(0, 1fr) 205px; } .image-transform__settings { padding: 18px 12px; } .image-transform__header, .image-transform__footer { padding: 12px; } .image-transform__heading small { display: none; } .image-transform__toolbar { padding: 8px; } }
</style>
