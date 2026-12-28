<template>
  <section class="doodle-board" role="dialog" aria-modal="true" aria-labelledby="doodle-board-title" @pointerdown.stop @click.stop>
    <header class="doodle-board__header">
      <div><span>DOODLE TO IMAGE</span><h2 id="doodle-board-title">专业涂鸦画板</h2><p>用画笔、形状和文字快速表达构图，完成后可直接作为图片生成参考。</p></div>
      <div class="doodle-board__header-meta"><small>{{ activeRatio.label }} · {{ activeRatio.width }} × {{ activeRatio.height }}</small><button type="button" aria-label="关闭涂鸦画板" @click="emit('close')">×</button></div>
    </header>

    <div class="doodle-board__workspace">
      <nav class="doodle-board__tool-rail" aria-label="绘图工具">
        <button v-for="item in drawingTools" :key="item.id" type="button" :class="{ 'is-active': tool === item.id }" :aria-label="item.label" :title="`${item.label} (${item.shortcut})`" @click="selectTool(item.id)">
          <b>{{ item.icon }}</b><span>{{ item.label }}</span><kbd>{{ item.shortcut }}</kbd>
        </button>
      </nav>

      <div class="doodle-board__canvas-viewport" :class="{ 'has-grid': showGrid }">
        <div class="doodle-board__canvas-wrap" :style="{ aspectRatio: activeRatio.css, width: `${zoom}%` }">
          <canvas ref="canvasRef" :width="activeRatio.width" :height="activeRatio.height" aria-label="涂鸦画板" @pointerenter="updateCursor" @pointerdown="startStroke" @pointermove="handlePointerMove" @pointerup="endStroke" @pointercancel="cancelStroke" @pointerleave="hideCursor" />
          <div v-if="!hasDrawn" class="doodle-board__hint" aria-hidden="true"><b>从一个轮廓开始</b><span>支持压感画笔、几何形状、文字和快捷键</span></div>
          <i v-if="cursor.visible && tool !== 'text'" class="doodle-board__cursor" :class="{ 'is-eraser': tool === 'eraser' }" :style="cursorStyle" aria-hidden="true" />
        </div>
      </div>

      <aside class="doodle-board__side">
        <section><h3>画布</h3><div class="doodle-board__ratios"><button v-for="ratio in ratios" :key="ratio.label" type="button" :class="{ 'is-active': ratio.label === activeRatio.label }" @click="changeRatio(ratio)">{{ ratio.label }}</button></div></section>

        <section v-if="tool !== 'text'">
          <div class="doodle-board__property-title"><h3>{{ tool === 'eraser' ? '橡皮擦大小' : '笔触大小' }}</h3><output>{{ activeSize }} px</output></div>
          <input class="doodle-board__range" type="range" :min="tool === 'eraser' ? 8 : 1" :max="tool === 'eraser' ? 180 : 80" :value="activeSize" :aria-label="tool === 'eraser' ? '橡皮擦大小' : '笔触大小'" @input="setActiveSizeFromEvent">
          <div class="doodle-board__sizes"><button v-for="size in activeSizePresets" :key="size" type="button" :class="{ 'is-active': size === activeSize }" :aria-label="`${size} 像素`" @click="setActiveSize(size)"><i :style="sizePreviewStyle(size)" /></button></div>
        </section>

        <section v-if="tool !== 'eraser' && tool !== 'text'">
          <div class="doodle-board__property-title"><h3>不透明度</h3><output>{{ opacity }}%</output></div>
          <input v-model.number="opacity" class="doodle-board__range" type="range" min="5" max="100" aria-label="不透明度">
        </section>

        <section v-if="isFreehandTool">
          <div class="doodle-board__property-title"><h3>线条平滑</h3><output>{{ smoothing }}%</output></div>
          <input v-model.number="smoothing" class="doodle-board__range" type="range" min="0" max="90" aria-label="线条平滑度">
        </section>

        <section v-if="isShapeTool" class="doodle-board__shape-options"><h3>形状样式</h3><label><input v-model="shapeFill" type="checkbox"><span>填充形状</span></label><small>按住 Shift 绘制正圆、正方形或吸附角度</small></section>

        <section v-if="tool === 'text'" class="doodle-board__text-options">
          <h3>文字内容</h3><textarea v-model="textValue" maxlength="80" rows="3" placeholder="输入文字后点击画布放置" />
          <div class="doodle-board__property-title"><h3>字号</h3><output>{{ fontSize }} px</output></div>
          <input v-model.number="fontSize" class="doodle-board__range" type="range" min="16" max="120" aria-label="文字大小">
        </section>

        <section v-if="tool !== 'eraser'"><h3>颜色</h3><div class="doodle-board__colors"><button v-for="color in colors" :key="color" type="button" :class="{ 'is-active': color === brushColor }" :style="{ '--swatch': color }" :aria-label="`选择颜色 ${color}`" @click="selectColor(color)" /><label title="自定义颜色"><input v-model="brushColor" type="color" aria-label="自定义画笔颜色"><span>+</span></label></div></section>

        <section class="doodle-board__tips"><h3>快捷操作</h3><p><kbd>[</kbd><kbd>]</kbd> 调整大小</p><p><kbd>⌘ Z</kbd> 撤销 · <kbd>⇧ ⌘ Z</kbd> 重做</p></section>
      </aside>
    </div>

    <footer class="doodle-board__footer">
      <div class="doodle-board__tools" role="toolbar" aria-label="画板操作">
        <button type="button" :disabled="historyIndex <= 0" title="撤销 (⌘Z)" @click="undo"><span>↶</span>撤销</button><button type="button" :disabled="historyIndex >= history.length - 1" title="重做 (⇧⌘Z)" @click="redo"><span>↷</span>重做</button><button type="button" :disabled="!hasDrawn" @click="clearCanvas"><span>⌫</span>清空</button><i />
        <button type="button" :class="{ 'is-active': showGrid }" @click="showGrid = !showGrid"><span>#</span>网格</button><button type="button" aria-label="缩小画板" @click="changeZoom(-10)">−</button><output class="doodle-board__zoom">{{ zoom }}%</output><button type="button" aria-label="放大画板" @click="changeZoom(10)">+</button><button type="button" :disabled="!hasDrawn" title="下载 PNG" @click="downloadCanvas"><span>⇩</span>下载</button>
      </div>
      <div class="doodle-board__actions"><button type="button" class="is-secondary" :disabled="!hasDrawn || saving" @click="save(false)">保存到画布</button><button type="button" class="is-primary" :disabled="!hasDrawn || saving" @click="save(true)">{{ saving ? '正在保存…' : '作为参考图生成效果图' }}<span aria-hidden="true">→</span></button></div>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

type DoodleRatio = { label: string; css: string; width: number; height: number }
type DrawingTool = 'brush' | 'pencil' | 'marker' | 'eraser' | 'line' | 'arrow' | 'rect' | 'ellipse' | 'text'
type Point = { x: number; y: number; pressure: number }
type DoodleSnapshot = { image: ImageData; hasDrawn: boolean }

const emit = defineEmits<{ close: []; save: [payload: { blob: Blob; width: number; height: number; createGeneration: boolean }] }>()
const ratios: DoodleRatio[] = [{ label: '1:1', css: '1 / 1', width: 1024, height: 1024 }, { label: '4:3', css: '4 / 3', width: 1200, height: 900 }, { label: '16:9', css: '16 / 9', width: 1280, height: 720 }]
const drawingTools: Array<{ id: DrawingTool; label: string; icon: string; shortcut: string }> = [
  { id: 'brush', label: '画笔', icon: '✎', shortcut: 'B' }, { id: 'pencil', label: '铅笔', icon: '╱', shortcut: 'P' }, { id: 'marker', label: '马克笔', icon: '▬', shortcut: 'M' },
  { id: 'eraser', label: '橡皮擦', icon: '◇', shortcut: 'E' }, { id: 'line', label: '直线', icon: '╱', shortcut: 'L' }, { id: 'arrow', label: '箭头', icon: '↗', shortcut: 'A' },
  { id: 'rect', label: '矩形', icon: '□', shortcut: 'R' }, { id: 'ellipse', label: '椭圆', icon: '○', shortcut: 'O' }, { id: 'text', label: '文字', icon: 'T', shortcut: 'T' }
]
const brushSizePresets = [4, 8, 16, 32]
const eraserSizePresets = [16, 32, 64, 96]
const colors = [
  '#111111',
  '#ef4444',
  '#f97316',
  '#facc15',
  '#22c55e',
  '#0ea5e9',
  '#2563eb',
  '#7c3aed',
  '#ec4899',
  '#ffffff'
]
const canvasRef = ref<HTMLCanvasElement>()
const activeRatio = ref<DoodleRatio>(ratios[1])
const tool = ref<DrawingTool>('brush')
const brushSize = ref(16)
const eraserSize = ref(48)
const brushColor = ref('#111111')
const opacity = ref(100)
const smoothing = ref(55)
const shapeFill = ref(false)
const textValue = ref('')
const fontSize = ref(42)
const zoom = ref(100)
const showGrid = ref(false)
const drawing = ref(false)
const hasDrawn = ref(false)
const saving = ref(false)
const history = ref<DoodleSnapshot[]>([])
const historyIndex = ref(-1)
const cursor = ref({ visible: false, x: 0, y: 0, diameter: 16 })
let startPoint: Point = { x: 0, y: 0, pressure: 1 }
let lastPoint: Point = { x: 0, y: 0, pressure: 1 }
let lastMidpoint: Point = { x: 0, y: 0, pressure: 1 }
let strokeSnapshot: ImageData | null = null
let strokeMoved = false

const context = computed(() => canvasRef.value?.getContext('2d', { willReadFrequently: true }) || null)
const activeSize = computed(() => tool.value === 'eraser' ? eraserSize.value : brushSize.value)
const activeSizePresets = computed(() => tool.value === 'eraser' ? eraserSizePresets : brushSizePresets)
const isFreehandTool = computed(() => ['brush', 'pencil', 'marker', 'eraser'].includes(tool.value))
const isShapeTool = computed(() => ['line', 'arrow', 'rect', 'ellipse'].includes(tool.value))
const cursorStyle = computed(() => ({ left: `${cursor.value.x}px`, top: `${cursor.value.y}px`, width: `${cursor.value.diameter}px`, height: `${cursor.value.diameter}px`, borderColor: tool.value === 'eraser' ? '#111827' : brushColor.value }))

const fillWhite = () => { const canvas = canvasRef.value; const ctx = context.value; if (!canvas || !ctx) return; ctx.save(); ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1; ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, canvas.width, canvas.height); ctx.restore() }
const pushHistory = () => { const canvas = canvasRef.value; const ctx = context.value; if (!canvas || !ctx) return; const next = history.value.slice(0, historyIndex.value + 1); next.push({ image: ctx.getImageData(0, 0, canvas.width, canvas.height), hasDrawn: hasDrawn.value }); if (next.length > 12) next.shift(); history.value = next; historyIndex.value = next.length - 1 }
const restoreSnapshot = (index: number) => { const ctx = context.value; const snapshot = history.value[index]; if (!ctx || !snapshot) return; ctx.putImageData(snapshot.image, 0, 0); hasDrawn.value = snapshot.hasDrawn; historyIndex.value = index }
const pointFromEvent = (event: PointerEvent): Point => { const canvas = canvasRef.value!; const rect = canvas.getBoundingClientRect(); return { x: (event.clientX - rect.left) * canvas.width / rect.width, y: (event.clientY - rect.top) * canvas.height / rect.height, pressure: event.pointerType === 'pen' && event.pressure > 0 ? 0.3 + event.pressure * 0.7 : 1 } }
const updateCursor = (event: PointerEvent) => { const canvas = canvasRef.value; if (!canvas) return; const rect = canvas.getBoundingClientRect(); const size = tool.value === 'marker' ? activeSize.value * 1.8 : activeSize.value; cursor.value = { visible: true, x: event.clientX - rect.left, y: event.clientY - rect.top, diameter: Math.max(4, size * rect.width / canvas.width) } }
const hideCursor = () => { if (!drawing.value) cursor.value.visible = false }
const configureStroke = (ctx: CanvasRenderingContext2D, point: Point) => { ctx.lineCap = tool.value === 'marker' ? 'square' : 'round'; ctx.lineJoin = 'round'; const multiplier = tool.value === 'marker' ? 1.8 : tool.value === 'pencil' ? 0.7 : 1; ctx.lineWidth = activeSize.value * multiplier * point.pressure; ctx.strokeStyle = tool.value === 'eraser' ? '#ffffff' : brushColor.value; ctx.fillStyle = tool.value === 'eraser' ? '#ffffff' : brushColor.value; ctx.globalAlpha = tool.value === 'eraser' ? 1 : Math.max(0.05, opacity.value / 100) * (tool.value === 'marker' ? 0.36 : 1); ctx.globalCompositeOperation = 'source-over' }
const drawDot = (point: Point) => { const ctx = context.value; if (!ctx) return; ctx.save(); configureStroke(ctx, point); ctx.beginPath(); ctx.arc(point.x, point.y, ctx.lineWidth / 2, 0, Math.PI * 2); ctx.fill(); ctx.restore() }
const snapLinePoint = (from: Point, to: Point): Point => { const distance = Math.hypot(to.x - from.x, to.y - from.y); const angle = Math.atan2(to.y - from.y, to.x - from.x); const snapped = Math.round(angle / (Math.PI / 4)) * Math.PI / 4; return { ...to, x: from.x + Math.cos(snapped) * distance, y: from.y + Math.sin(snapped) * distance } }
const normalizedShapePoint = (from: Point, to: Point, shift: boolean): Point => { if (!shift) return to; if (tool.value === 'line' || tool.value === 'arrow') return snapLinePoint(from, to); const size = Math.max(Math.abs(to.x - from.x), Math.abs(to.y - from.y)); return { ...to, x: from.x + Math.sign(to.x - from.x || 1) * size, y: from.y + Math.sign(to.y - from.y || 1) * size } }
const drawArrowHead = (ctx: CanvasRenderingContext2D, from: Point, to: Point) => { const angle = Math.atan2(to.y - from.y, to.x - from.x); const length = Math.max(18, Math.min(70, activeSize.value * 3.2)); ctx.moveTo(to.x, to.y); ctx.lineTo(to.x - length * Math.cos(angle - Math.PI / 6), to.y - length * Math.sin(angle - Math.PI / 6)); ctx.moveTo(to.x, to.y); ctx.lineTo(to.x - length * Math.cos(angle + Math.PI / 6), to.y - length * Math.sin(angle + Math.PI / 6)) }

const drawShape = (toPoint: Point, shift: boolean) => {
  const ctx = context.value; if (!ctx || !strokeSnapshot) return
  const to = normalizedShapePoint(startPoint, toPoint, shift); ctx.putImageData(strokeSnapshot, 0, 0); ctx.save(); configureStroke(ctx, to); ctx.lineWidth = brushSize.value; ctx.globalAlpha = Math.max(0.05, opacity.value / 100); ctx.beginPath()
  if (tool.value === 'line' || tool.value === 'arrow') { ctx.moveTo(startPoint.x, startPoint.y); ctx.lineTo(to.x, to.y); if (tool.value === 'arrow') drawArrowHead(ctx, startPoint, to); ctx.stroke() }
  else if (tool.value === 'rect') { const x = Math.min(startPoint.x, to.x); const y = Math.min(startPoint.y, to.y); const width = Math.abs(to.x - startPoint.x); const height = Math.abs(to.y - startPoint.y); if (shapeFill.value) { ctx.save(); ctx.globalAlpha *= 0.22; ctx.fillRect(x, y, width, height); ctx.restore() } ctx.strokeRect(x, y, width, height) }
  else if (tool.value === 'ellipse') { const centerX = (startPoint.x + to.x) / 2; const centerY = (startPoint.y + to.y) / 2; ctx.ellipse(centerX, centerY, Math.abs(to.x - startPoint.x) / 2, Math.abs(to.y - startPoint.y) / 2, 0, 0, Math.PI * 2); if (shapeFill.value) { ctx.save(); ctx.globalAlpha *= 0.22; ctx.fill(); ctx.restore() } ctx.stroke() }
  ctx.restore()
}

const placeText = (point: Point) => { const ctx = context.value; const text = textValue.value.trim(); if (!ctx || !text) return; ctx.save(); ctx.globalAlpha = Math.max(0.05, opacity.value / 100); ctx.fillStyle = brushColor.value; ctx.font = `700 ${fontSize.value}px Inter, "PingFang SC", "Microsoft YaHei", sans-serif`; ctx.textBaseline = 'top'; text.split(/\n/).forEach((line, index) => ctx.fillText(line, point.x, point.y + index * fontSize.value * 1.25)); ctx.restore(); hasDrawn.value = true; pushHistory() }
const startStroke = (event: PointerEvent) => { if (event.button !== 0 || !canvasRef.value) return; updateCursor(event); startPoint = pointFromEvent(event); lastPoint = startPoint; lastMidpoint = startPoint; strokeMoved = false; if (tool.value === 'text') { placeText(startPoint); return } drawing.value = true; canvasRef.value.setPointerCapture(event.pointerId); if (isShapeTool.value) { strokeSnapshot = context.value?.getImageData(0, 0, canvasRef.value.width, canvasRef.value.height) || null; return } hasDrawn.value = true; drawDot(startPoint) }
const drawFreehandSegment = (point: Point) => { const ctx = context.value; if (!ctx) return; const follow = Math.max(0.2, 1 - smoothing.value / 115); const smoothed: Point = { x: lastPoint.x + (point.x - lastPoint.x) * follow, y: lastPoint.y + (point.y - lastPoint.y) * follow, pressure: point.pressure }; const midpoint: Point = { x: (lastPoint.x + smoothed.x) / 2, y: (lastPoint.y + smoothed.y) / 2, pressure: smoothed.pressure }; ctx.save(); configureStroke(ctx, smoothed); ctx.beginPath(); ctx.moveTo(lastMidpoint.x, lastMidpoint.y); ctx.quadraticCurveTo(lastPoint.x, lastPoint.y, midpoint.x, midpoint.y); ctx.stroke(); ctx.restore(); lastMidpoint = midpoint; lastPoint = smoothed }
const drawStroke = (event: PointerEvent) => { if (!drawing.value) return; const events = typeof event.getCoalescedEvents === 'function' ? event.getCoalescedEvents() : [event]; events.forEach((item) => { const point = pointFromEvent(item); if (Math.hypot(point.x - startPoint.x, point.y - startPoint.y) > 1) strokeMoved = true; if (isShapeTool.value) drawShape(point, event.shiftKey); else drawFreehandSegment(point) }) }
const handlePointerMove = (event: PointerEvent) => { updateCursor(event); drawStroke(event) }
const finishStroke = (event: PointerEvent, cancelled = false) => { if (!drawing.value) return; drawing.value = false; if (canvasRef.value?.hasPointerCapture(event.pointerId)) canvasRef.value.releasePointerCapture(event.pointerId); if (cancelled && strokeSnapshot && context.value) context.value.putImageData(strokeSnapshot, 0, 0); else if (!isShapeTool.value || strokeMoved) { if (isShapeTool.value) hasDrawn.value = true; pushHistory() } strokeSnapshot = null; cursor.value.visible = false }
const endStroke = (event: PointerEvent) => finishStroke(event)
const cancelStroke = (event: PointerEvent) => finishStroke(event, true)
const undo = () => { if (historyIndex.value > 0) restoreSnapshot(historyIndex.value - 1) }
const redo = () => { if (historyIndex.value < history.value.length - 1) restoreSnapshot(historyIndex.value + 1) }
const clearCanvas = () => { fillWhite(); hasDrawn.value = false; pushHistory() }
const selectTool = (next: DrawingTool) => { tool.value = next; cursor.value.visible = false }
const selectColor = (color: string) => { brushColor.value = color }
const setActiveSize = (value: string | number) => { const number = Number(value); if (!Number.isFinite(number)) return; if (tool.value === 'eraser') eraserSize.value = Math.max(8, Math.min(180, number)); else brushSize.value = Math.max(1, Math.min(80, number)) }
const setActiveSizeFromEvent = (event: Event) => setActiveSize((event.target as HTMLInputElement).value)
const sizePreviewStyle = (size: number) => { const diameter = Math.max(4, Math.min(24, tool.value === 'eraser' ? size / 4 : size / 1.6)); return { width: `${diameter}px`, height: `${diameter}px` } }
const changeZoom = (delta: number) => { zoom.value = Math.max(50, Math.min(200, zoom.value + delta)) }

const changeRatio = async (ratio: DoodleRatio) => { if (ratio.label === activeRatio.value.label) return; const canvas = canvasRef.value; const previous = canvas ? document.createElement('canvas') : null; if (canvas && previous) { previous.width = canvas.width; previous.height = canvas.height; previous.getContext('2d')?.drawImage(canvas, 0, 0) } activeRatio.value = ratio; await nextTick(); fillWhite(); const nextCanvas = canvasRef.value; const ctx = context.value; if (previous && nextCanvas && ctx && hasDrawn.value) { const scale = Math.min(nextCanvas.width / previous.width, nextCanvas.height / previous.height); const width = previous.width * scale; const height = previous.height * scale; ctx.drawImage(previous, (nextCanvas.width - width) / 2, (nextCanvas.height - height) / 2, width, height) } history.value = []; historyIndex.value = -1; pushHistory() }
const save = (createGeneration: boolean) => { const canvas = canvasRef.value; if (!canvas || !hasDrawn.value || saving.value) return; saving.value = true; canvas.toBlob((blob) => { saving.value = false; if (blob) emit('save', { blob, width: canvas.width, height: canvas.height, createGeneration }) }, 'image/png') }
const downloadCanvas = () => { const canvas = canvasRef.value; if (!canvas || !hasDrawn.value) return; canvas.toBlob((blob) => { if (!blob) return; const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = `doodle-${Date.now()}.png`; link.click(); window.setTimeout(() => URL.revokeObjectURL(url), 0) }, 'image/png') }

const handleKeydown = (event: KeyboardEvent) => {
  const target = event.target as HTMLElement | null; const isEditing = target?.matches('input, textarea, select, [contenteditable="true"]')
  if (event.key === 'Escape') { emit('close'); return }
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'z') { event.preventDefault(); event.shiftKey ? redo() : undo(); return }
  if (isEditing || event.metaKey || event.ctrlKey || event.altKey) return
  const map: Record<string, DrawingTool> = { b: 'brush', p: 'pencil', m: 'marker', e: 'eraser', l: 'line', a: 'arrow', r: 'rect', o: 'ellipse', t: 'text' }
  const next = map[event.key.toLowerCase()]; if (next) selectTool(next)
  if (event.key === '[') setActiveSize(activeSize.value - (tool.value === 'eraser' ? 4 : 2)); if (event.key === ']') setActiveSize(activeSize.value + (tool.value === 'eraser' ? 4 : 2)); if (event.key === '-' || event.key === '_') changeZoom(-10); if (event.key === '+' || event.key === '=') changeZoom(10)
}
onMounted(() => { fillWhite(); pushHistory(); window.addEventListener('keydown', handleKeydown) })
onBeforeUnmount(() => window.removeEventListener('keydown', handleKeydown))
</script>

<style scoped>
.doodle-board,
.doodle-board *,
.doodle-board *::before,
.doodle-board *::after {
  box-sizing: border-box;
}

.doodle-board {
  --blue: #f5f5f5;
  --blue-bright: #ffffff;
  --blue-soft: rgba(255, 255, 255, .1);
  --panel: #111111;
  --panel-raised: #181818;
  --line: rgba(255, 255, 255, .11);
  display: grid;
  width: min(1480px, calc(100vw - 44px));
  height: min(900px, calc(100dvh - 44px));
  min-height: 560px;
  grid-template-rows: auto minmax(0, 1fr) auto;
  overflow: hidden;
  border: 1px solid rgba(105, 158, 218, .24);
  border-radius: 24px;
  color: #f4f8ff;
  background: #090e16;
  box-shadow: 0 36px 110px rgba(0, 0, 0, .72), 0 0 0 1px rgba(19, 110, 224, .06), inset 0 1px 0 rgba(255, 255, 255, .04);
}

.doodle-board button,
.doodle-board input,
.doodle-board textarea {
  font: inherit;
}

.doodle-board button:focus-visible,
.doodle-board input:focus-visible,
.doodle-board textarea:focus-visible {
  outline: 2px solid var(--blue-bright);
  outline-offset: 2px;
}

.doodle-board__header {
  display: flex;
  min-height: 88px;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 16px 24px;
  border-bottom: 1px solid var(--line);
  background: linear-gradient(180deg, #101824 0%, #0c121c 100%);
}

.doodle-board__header > div:first-child > span {
  display: inline-flex;
  align-items: center;
  min-height: 23px;
  border: 1px solid rgba(54, 163, 255, .22);
  border-radius: 7px;
  color: #8ecaff;
  background: rgba(38, 132, 255, .11);
  padding: 3px 9px;
  font-size: 10px;
  font-weight: 900;
  letter-spacing: .17em;
}

.doodle-board__header h2 {
  margin: 7px 0 3px;
  font-size: 22px;
  line-height: 1.1;
  letter-spacing: -.02em;
}

.doodle-board__header p {
  margin: 0;
  color: #8492a6;
  font-size: 12px;
}

.doodle-board__header-meta {
  display: flex;
  align-items: center;
  gap: 18px;
}

.doodle-board__header-meta small {
  color: #64748b;
  font-variant-numeric: tabular-nums;
}

.doodle-board__header-meta button {
  width: 40px;
  height: 40px;
  border: 1px solid rgba(134, 170, 211, .12);
  border-radius: 12px;
  color: #8b9bb0;
  background: #151e2b;
  font-size: 25px;
  line-height: 1;
  cursor: pointer;
  transition: .18s ease;
}

.doodle-board__header-meta button:hover {
  border-color: rgba(54, 163, 255, .35);
  color: #fff;
  background: #1a293c;
}

.doodle-board__workspace {
  display: grid;
  min-height: 0;
  grid-template-columns: 70px minmax(0, 1fr) 250px;
  gap: 14px;
  padding: 14px 18px;
  background: #090e16;
}

.doodle-board__tool-rail {
  display: flex;
  min-height: 0;
  overflow-x: hidden;
  overflow-y: auto;
  flex-direction: column;
  align-items: stretch;
  gap: 4px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--panel);
  padding: 6px;
  scrollbar-width: thin;
}

.doodle-board__tool-rail button {
  position: relative;
  display: grid;
  min-height: 46px;
  flex: 0 0 clamp(46px, 6.5vh, 55px);
  place-items: center;
  gap: 2px;
  border: 1px solid transparent;
  border-radius: 10px;
  color: #75859a;
  background: transparent;
  cursor: pointer;
  transition: color .16s ease, border-color .16s ease, background .16s ease, transform .16s ease;
}

.doodle-board__tool-rail button:hover {
  border-color: rgba(88, 145, 207, .18);
  color: #dbeafe;
  background: rgba(38, 132, 255, .08);
}

.doodle-board__tool-rail button.is-active {
  border-color: rgba(83, 169, 255, .7);
  color: #fff;
  background: linear-gradient(145deg, #1769e0, #258ee8);
  box-shadow: 0 8px 20px rgba(21, 104, 224, .3), inset 0 1px 0 rgba(255, 255, 255, .18);
}

.doodle-board__tool-rail b {
  font-size: 19px;
  line-height: 1;
}

.doodle-board__tool-rail span {
  font-size: 9px;
  font-weight: 800;
}

.doodle-board__tool-rail kbd {
  position: absolute;
  right: 4px;
  top: 3px;
  color: rgba(220, 235, 255, .38);
  font-size: 8px;
}

.doodle-board__canvas-viewport {
  display: flex;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  align-items: center;
  justify-content: center;
  border: 1px solid rgba(85, 130, 181, .2);
  border-radius: 16px;
  background: #070b11;
  padding: 18px;
  box-shadow: inset 0 0 32px rgba(0, 0, 0, .32);
}

.doodle-board__canvas-viewport.has-grid {
  background-color: #080d15;
  background-image: linear-gradient(rgba(56, 139, 232, .07) 1px, transparent 1px), linear-gradient(90deg, rgba(56, 139, 232, .07) 1px, transparent 1px);
  background-size: 24px 24px;
}

.doodle-board__canvas-wrap {
  position: relative;
  flex: 0 0 auto;
  max-width: none;
  overflow: hidden;
  border: 1px solid rgba(91, 145, 207, .24);
  border-radius: 8px;
  background: #fff;
  box-shadow: 0 18px 48px rgba(0, 0, 0, .46), 0 0 0 1px rgba(255, 255, 255, .025);
}

.doodle-board canvas {
  position: relative;
  z-index: 1;
  display: block;
  width: 100%;
  height: 100%;
  cursor: none;
  touch-action: none;
}

.doodle-board__hint {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: grid;
  place-content: center;
  gap: 7px;
  color: #9aa6b5;
  text-align: center;
  pointer-events: none;
}

.doodle-board__hint b {
  color: #465568;
  font-size: 17px;
}

.doodle-board__hint span {
  color: #8997a8;
  font-size: 11px;
}

.doodle-board__cursor {
  position: absolute;
  z-index: 4;
  border: 1.5px solid;
  border-radius: 50%;
  box-shadow: 0 0 0 1px rgba(255, 255, 255, .85);
  transform: translate(-50%, -50%);
  pointer-events: none;
}

.doodle-board__cursor.is-eraser {
  border-style: dashed;
  background: rgba(255, 255, 255, .28);
}

.doodle-board__side {
  display: flex;
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  flex-direction: column;
  gap: 18px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--panel);
  padding: 16px;
  scrollbar-color: #27415f transparent;
  scrollbar-width: thin;
}

.doodle-board__side section {
  display: grid;
  gap: 10px;
}

.doodle-board__side h3 {
  margin: 0;
  color: #9aabc0;
  font-size: 12px;
  font-weight: 800;
}

.doodle-board__property-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.doodle-board__property-title output {
  color: #66b5ff;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.doodle-board__range {
  width: 100%;
  height: 4px;
  accent-color: var(--blue);
  cursor: pointer;
}

.doodle-board__ratios,
.doodle-board__sizes {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.doodle-board__colors {
  display: grid;
  grid-template-columns: repeat(6, 31px);
  gap: 7px;
}

.doodle-board__ratios button {
  min-width: 54px;
  height: 34px;
  border: 1px solid rgba(128, 164, 204, .17);
  border-radius: 8px;
  color: #8798ad;
  background: #111a27;
  cursor: pointer;
}

.doodle-board__ratios button:hover {
  color: #dceeff;
  border-color: rgba(54, 163, 255, .34);
}

.doodle-board__ratios button.is-active {
  border-color: #328ef2;
  color: #fff;
  background: rgba(38, 132, 255, .18);
  box-shadow: inset 0 0 0 1px rgba(54, 163, 255, .12);
}

.doodle-board__sizes button,
.doodle-board__colors button,
.doodle-board__colors label {
  display: grid;
  width: 36px;
  height: 36px;
  place-items: center;
  border: 1px solid rgba(131, 168, 209, .18);
  border-radius: 50%;
  background: #131d2b;
  cursor: pointer;
}

.doodle-board__colors button,
.doodle-board__colors label {
  width: 31px;
  height: 31px;
}

.doodle-board__sizes button i {
  border: 1px solid rgba(255, 255, 255, .2);
  border-radius: 50%;
  background: #d5e1ef;
}

.doodle-board__sizes button.is-active {
  border-color: #3c9dff;
  background: rgba(38, 132, 255, .2);
  box-shadow: 0 0 0 2px rgba(38, 132, 255, .1);
}

.doodle-board__colors button {
  background: var(--swatch);
  box-shadow: inset 0 0 0 2px rgba(255, 255, 255, .16);
}

.doodle-board__colors button.is-active {
  outline: 2px solid #3a9eff;
  outline-offset: 2px;
}

.doodle-board__colors label {
  position: relative;
  color: #a7bdd4;
}

.doodle-board__colors input {
  position: absolute;
  inset: 0;
  opacity: 0;
  cursor: pointer;
}

.doodle-board__shape-options label {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #a2b2c6;
  font-size: 12px;
}

.doodle-board__shape-options input {
  accent-color: var(--blue);
}

.doodle-board__shape-options small {
  color: #5f7085;
  font-size: 10px;
  line-height: 1.45;
}

.doodle-board__text-options textarea {
  width: 100%;
  resize: vertical;
  border: 1px solid rgba(127, 164, 207, .18);
  border-radius: 9px;
  outline: 0;
  color: #eaf4ff;
  background: #101a28;
  padding: 10px;
  font-size: 12px;
}

.doodle-board__text-options textarea:focus {
  border-color: var(--blue);
}

.doodle-board__tips {
  border-top: 1px solid var(--line);
  padding-top: 14px;
}

.doodle-board__tips p {
  margin: 0;
  color: #607187;
  font-size: 10px;
}

.doodle-board kbd {
  min-width: 16px;
  border: 1px solid rgba(128, 166, 209, .18);
  border-radius: 4px;
  color: #8397ae;
  background: #141f2d;
  padding: 1px 4px;
  font: 9px/1.4 ui-monospace, monospace;
}

.doodle-board__footer {
  position: relative;
  z-index: 5;
  display: flex;
  min-height: 72px;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 18px;
  border-top: 1px solid var(--line);
  background: linear-gradient(180deg, #0c131e 0%, #0a1019 100%);
  box-shadow: 0 -10px 28px rgba(0, 0, 0, .14);
}

.doodle-board__tools,
.doodle-board__actions {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 6px;
}

.doodle-board__tools > i {
  width: 1px;
  height: 27px;
  flex: 0 0 1px;
  margin: 0 4px;
  background: var(--line);
}

.doodle-board__tools button {
  display: inline-flex;
  height: 38px;
  flex: 0 0 auto;
  align-items: center;
  gap: 6px;
  border: 1px solid transparent;
  border-radius: 9px;
  color: #8293a8;
  background: transparent;
  padding: 0 10px;
  cursor: pointer;
  transition: .16s ease;
}

.doodle-board__tools button:hover,
.doodle-board__tools button.is-active {
  border-color: rgba(64, 145, 235, .18);
  color: #e4f2ff;
  background: rgba(38, 132, 255, .1);
}

.doodle-board__tools button span {
  color: #669ed7;
  font-size: 17px;
}

.doodle-board__tools button:disabled,
.doodle-board__actions button:disabled {
  cursor: not-allowed;
  filter: saturate(.5);
  opacity: .36;
}

.doodle-board__zoom {
  min-width: 44px;
  color: #71839a;
  text-align: center;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.doodle-board__actions {
  flex: 0 0 auto;
}

.doodle-board__actions button {
  height: 44px;
  border-radius: 10px;
  padding: 0 18px;
  font-size: 13px;
  font-weight: 800;
  white-space: nowrap;
  cursor: pointer;
  transition: transform .16s ease, border-color .16s ease, background .16s ease, box-shadow .16s ease;
}

.doodle-board__actions button:not(:disabled):hover {
  transform: translateY(-1px);
}

.doodle-board__actions .is-secondary {
  border: 1px solid rgba(93, 146, 207, .3);
  color: #c8d8e9;
  background: #121d2b;
}

.doodle-board__actions .is-secondary:hover {
  border-color: rgba(77, 163, 255, .55);
  background: #17273a;
}

.doodle-board__actions .is-primary {
  display: inline-flex;
  align-items: center;
  gap: 11px;
  border: 1px solid #388fe8;
  color: #fff;
  background: linear-gradient(135deg, #176bdf 0%, #258de9 58%, #2a9be8 100%);
  box-shadow: 0 10px 26px rgba(18, 105, 224, .3), inset 0 1px 0 rgba(255, 255, 255, .18);
}

.doodle-board__actions .is-primary:hover {
  background: linear-gradient(135deg, #2178ec 0%, #3099f2 100%);
  box-shadow: 0 12px 30px rgba(18, 105, 224, .42), inset 0 1px 0 rgba(255, 255, 255, .2);
}

/* Monochrome studio theme */
.doodle-board {
  border-color: rgba(255, 255, 255, .18);
  color: #f5f5f5;
  background: #080808;
  box-shadow: 0 36px 110px rgba(0, 0, 0, .76), 0 0 0 1px rgba(255, 255, 255, .025), inset 0 1px 0 rgba(255, 255, 255, .05);
}

.doodle-board__header {
  background: linear-gradient(180deg, #151515 0%, #0d0d0d 100%);
}

.doodle-board__header > div:first-child > span {
  border-color: rgba(255, 255, 255, .16);
  color: #e5e5e5;
  background: rgba(255, 255, 255, .07);
}

.doodle-board__header p,
.doodle-board__header-meta small {
  color: #777;
}

.doodle-board__header-meta button {
  border-color: rgba(255, 255, 255, .1);
  color: #929292;
  background: #1a1a1a;
}

.doodle-board__header-meta button:hover {
  border-color: rgba(255, 255, 255, .3);
  background: #252525;
}

.doodle-board__workspace {
  background: #080808;
}

.doodle-board__tool-rail button {
  color: #7a7a7a;
}

.doodle-board__tool-rail button:hover {
  border-color: rgba(255, 255, 255, .13);
  color: #e5e5e5;
  background: rgba(255, 255, 255, .055);
}

.doodle-board__tool-rail button.is-active {
  border-color: #fff;
  color: #0a0a0a;
  background: linear-gradient(145deg, #fff, #dedede);
  box-shadow: 0 8px 22px rgba(255, 255, 255, .11), inset 0 1px 0 rgba(255, 255, 255, .8);
}

.doodle-board__tool-rail button.is-active kbd {
  border-color: rgba(0, 0, 0, .16);
  color: rgba(0, 0, 0, .52);
  background: rgba(0, 0, 0, .06);
}

.doodle-board__canvas-viewport {
  border-color: rgba(255, 255, 255, .12);
  background: #050505;
}

.doodle-board__canvas-viewport.has-grid {
  background-color: #080808;
  background-image: linear-gradient(rgba(255, 255, 255, .055) 1px, transparent 1px), linear-gradient(90deg, rgba(255, 255, 255, .055) 1px, transparent 1px);
}

.doodle-board__canvas-wrap {
  border-color: rgba(255, 255, 255, .15);
}

.doodle-board__hint b {
  color: #505050;
}

.doodle-board__hint,
.doodle-board__hint span {
  color: #929292;
}

.doodle-board__side {
  scrollbar-color: #3b3b3b transparent;
}

.doodle-board__side h3 {
  color: #a0a0a0;
}

.doodle-board__property-title output {
  color: #f1f1f1;
}

.doodle-board__ratios button {
  border-color: rgba(255, 255, 255, .13);
  color: #8e8e8e;
  background: #181818;
}

.doodle-board__ratios button:hover {
  border-color: rgba(255, 255, 255, .28);
  color: #ededed;
}

.doodle-board__ratios button.is-active {
  border-color: #fff;
  color: #090909;
  background: #f3f3f3;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, .48), 0 4px 12px rgba(255, 255, 255, .06);
}

.doodle-board__sizes button,
.doodle-board__colors label {
  border-color: rgba(255, 255, 255, .14);
  background: #1a1a1a;
}

.doodle-board__sizes button i {
  background: #d8d8d8;
}

.doodle-board__sizes button.is-active {
  border-color: #fff;
  background: rgba(255, 255, 255, .12);
  box-shadow: 0 0 0 2px rgba(255, 255, 255, .06);
}

.doodle-board__colors button.is-active {
  outline-color: #fff;
}

.doodle-board__colors label,
.doodle-board__shape-options label {
  color: #aaa;
}

.doodle-board__shape-options small,
.doodle-board__tips p {
  color: #666;
}

.doodle-board__text-options textarea {
  border-color: rgba(255, 255, 255, .14);
  color: #f2f2f2;
  background: #181818;
}

.doodle-board kbd {
  border-color: rgba(255, 255, 255, .13);
  color: #888;
  background: #1b1b1b;
}

.doodle-board__footer {
  background: linear-gradient(180deg, #111 0%, #0a0a0a 100%);
}

.doodle-board__tools button {
  color: #838383;
}

.doodle-board__tools button:hover,
.doodle-board__tools button.is-active {
  border-color: rgba(255, 255, 255, .13);
  color: #f2f2f2;
  background: rgba(255, 255, 255, .07);
}

.doodle-board__tools button span {
  color: #b0b0b0;
}

.doodle-board__zoom {
  color: #747474;
}

.doodle-board__actions .is-secondary {
  border-color: rgba(255, 255, 255, .2);
  color: #d4d4d4;
  background: #181818;
}

.doodle-board__actions .is-secondary:hover {
  border-color: rgba(255, 255, 255, .42);
  background: #242424;
}

.doodle-board__actions .is-primary {
  border-color: #fff;
  color: #090909;
  background: linear-gradient(135deg, #fff 0%, #e5e5e5 100%);
  box-shadow: 0 10px 26px rgba(255, 255, 255, .11), inset 0 1px 0 rgba(255, 255, 255, .9);
}

.doodle-board__actions .is-primary:hover {
  background: linear-gradient(135deg, #fff 0%, #d8d8d8 100%);
  box-shadow: 0 12px 30px rgba(255, 255, 255, .17), inset 0 1px 0 rgba(255, 255, 255, .9);
}

@media (max-width: 1120px) {
  .doodle-board__workspace {
    grid-template-columns: 64px minmax(0, 1fr) 224px;
    gap: 10px;
    padding: 12px;
  }

  .doodle-board__side {
    padding: 13px;
  }

  .doodle-board__tools button {
    padding: 0 7px;
  }

  .doodle-board__actions button {
    padding: 0 13px;
  }
}

@media (max-width: 940px) {
  .doodle-board {
    height: calc(100dvh - 24px);
    min-height: 0;
  }

  .doodle-board__workspace {
    overflow-y: auto;
    grid-template-columns: 58px minmax(0, 1fr);
  }

  .doodle-board__side {
    grid-column: 1 / -1;
    display: grid;
    overflow: visible;
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .doodle-board__canvas-viewport {
    min-height: 400px;
  }

  .doodle-board__footer {
    align-items: stretch;
    flex-direction: column;
    gap: 8px;
  }

  .doodle-board__tools {
    overflow-x: auto;
  }

  .doodle-board__actions {
    justify-content: flex-end;
  }
}

@media (max-width: 640px) {
  .doodle-board {
    width: calc(100vw - 12px);
    height: calc(100dvh - 12px);
    border-radius: 16px;
  }

  .doodle-board__header {
    min-height: 70px;
    padding: 12px 14px;
  }

  .doodle-board__header p,
  .doodle-board__header-meta small {
    display: none;
  }

  .doodle-board__workspace {
    grid-template-columns: 1fr;
    padding: 8px;
  }

  .doodle-board__tool-rail {
    flex-direction: row;
    grid-row: 1;
    overflow-x: auto;
    overflow-y: hidden;
  }

  .doodle-board__tool-rail button {
    min-width: 51px;
    flex-basis: 51px;
  }

  .doodle-board__canvas-viewport {
    min-height: 330px;
    grid-row: 2;
    padding: 10px;
  }

  .doodle-board__side {
    grid-row: 3;
    grid-template-columns: 1fr 1fr;
  }

  .doodle-board__footer {
    padding: 9px;
  }

  .doodle-board__actions {
    display: grid;
    grid-template-columns: 1fr 1.35fr;
  }

  .doodle-board__actions button {
    width: 100%;
    padding: 0 8px;
    font-size: 11px;
  }
}
</style>
