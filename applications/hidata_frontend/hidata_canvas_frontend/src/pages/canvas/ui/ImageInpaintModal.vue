<template>
  <div class="image-inpaint" role="dialog" aria-modal="true" :aria-label="dialogTitle" @pointerdown.stop @click.stop>
    <header class="image-inpaint__header">
      <strong>{{ dialogTitle }}</strong>
      <button type="button" :aria-label="`关闭${dialogTitle}`" @click="$emit('close')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
      </button>
    </header>

    <main class="image-inpaint__body">
      <div class="image-inpaint__toolbar" aria-label="蒙版工具栏">
        <button type="button" :class="{ 'is-active': !eraser }" aria-label="画笔" title="画笔" @click="enableBrush">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15.3 5.2 3.5 3.5L9.2 18.3 5 19l.7-4.2 9.6-9.6Z"/><path d="m13.8 6.7 3.5 3.5"/></svg>
        </button>
        <button type="button" :class="{ 'is-active': eraser }" aria-label="橡皮擦" title="橡皮擦" @click="enableEraser">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m8.1 17.9-3-3a2 2 0 0 1 0-2.8l7.2-7.2a2 2 0 0 1 2.8 0l4 4a2 2 0 0 1 0 2.8l-6.2 6.2H8.1Z"/><path d="m10 7.2 6.8 6.8M8.1 17.9H20"/></svg>
        </button>
        <i aria-hidden="true"></i>
        <label>
          <span class="sr-only">画笔大小</span>
          <input v-model.number="brushSize" type="range" min="8" max="80" step="1" aria-label="画笔大小">
          <b>{{ brushSize }}</b>
        </label>
        <button type="button" aria-label="撤销" title="撤销" :disabled="!strokes.length" @click="undo">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 8-4 4 4 4"/><path d="M5 12h8a5 5 0 1 1 0 10"/></svg>
        </button>
        <button type="button" aria-label="重做" title="重做" :disabled="!redoStrokes.length" @click="redo">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 8 4 4-4 4"/><path d="M19 12h-8a5 5 0 1 0 0 10"/></svg>
        </button>
      </div>

      <section class="image-inpaint__stage-shell">
        <div class="image-inpaint__stage" :style="{ aspectRatio: stageRatio }">
          <canvas ref="sourceCanvasRef"></canvas>
          <canvas
            ref="overlayCanvasRef"
            class="image-inpaint__mask"
            :class="{ 'is-erasing': eraser }"
            @pointerdown="startSelection"
            @pointerenter="updateBrushCursor"
            @pointermove="handleMaskPointerMove"
            @pointerleave="hideBrushCursor"
            @pointerup="endSelection"
            @pointercancel="endSelection"
          ></canvas>
          <span v-show="brushCursor.visible" class="image-inpaint__brush-cursor" :style="brushCursorStyle" aria-hidden="true"></span>
          <div v-if="loading" class="image-inpaint__loading">正在载入原图…</div>
          <div v-else-if="loadError" class="image-inpaint__loading is-error">{{ loadError }}</div>
        </div>
      </section>
    </main>

    <footer class="image-inpaint__footer" :class="{ 'is-erase': mode === 'erase' }">
      <textarea
        v-if="mode !== 'erase'"
        v-model="prompt"
        maxlength="1200"
        :placeholder="promptPlaceholder"
        :aria-label="`${dialogTitle}文字指令`"
      ></textarea>
      <button
        type="button"
        :aria-label="confirmLabel"
        :title="confirmLabel"
        :disabled="loading || saving || Boolean(loadError)"
        @click="confirm"
      >
        <span aria-hidden="true">ϟ</span>
        <b>{{ cost }}</b>
      </button>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

type Point = { x: number; y: number }
type MaskStroke = { points: Point[]; size: number; erase: boolean }

const props = defineProps<{
  sourceBlob?: Blob | null
  mode: 'redraw' | 'erase'
  cost?: number
}>()

const emit = defineEmits<{
  close: []
  confirm: [payload: {
    prompt: string
    width: number
    height: number
    maskBlob: Blob
    guideBlob: Blob
  }]
}>()

const sourceCanvasRef = ref<HTMLCanvasElement>()
const overlayCanvasRef = ref<HTMLCanvasElement>()
const loading = ref(true)
const loadError = ref('')
const saving = ref(false)
const prompt = ref('')
const brushSize = ref(30)
const eraser = ref(false)
const imageSize = ref({ width: 1, height: 1 })
const strokes = ref<MaskStroke[]>([])
const redoStrokes = ref<MaskStroke[]>([])
const brushCursor = ref({ visible: false, x: 0, y: 0 })
let drawingStroke: MaskStroke | null = null
let sourceBitmap: ImageBitmap | null = null

const dialogTitle = computed(() => props.mode === 'erase' ? '局部擦除' : '局部重绘')
const promptPlaceholder = computed(() => '描述要生成或替换的内容')
const confirmLabel = computed(() => saving.value
  ? '正在准备蒙版'
  : props.mode === 'erase'
    ? '开始擦除'
    : '开始重绘')
const cost = computed(() => Math.max(0, Number(props.cost || 140)))
const stageRatio = computed(() => String(imageSize.value.width / Math.max(1, imageSize.value.height)))
const hasEditableMask = computed(() => strokes.value.some((stroke) => !stroke.erase))
const brushCursorStyle = computed(() => ({
  left: `${brushCursor.value.x}px`,
  top: `${brushCursor.value.y}px`,
  width: `${brushSize.value}px`,
  height: `${brushSize.value}px`
}))

const canvasToBlob = (canvas: HTMLCanvasElement) =>
  new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((blob) => blob ? resolve(blob) : reject(new Error('蒙版编码失败')), 'image/png')
  })

const pointerPoint = (event: PointerEvent): Point => {
  const canvas = overlayCanvasRef.value
  if (!canvas) return { x: 0, y: 0 }
  const rect = canvas.getBoundingClientRect()
  return {
    x: (event.clientX - rect.left) / Math.max(1, rect.width) * canvas.width,
    y: (event.clientY - rect.top) / Math.max(1, rect.height) * canvas.height
  }
}

const enableBrush = () => { eraser.value = false }
const enableEraser = () => { eraser.value = true }

const createCheckerPattern = (ctx: CanvasRenderingContext2D) => {
  const tile = document.createElement('canvas')
  const unit = Math.max(6, Math.round(imageSize.value.width / 110))
  tile.width = tile.height = unit * 2
  const tileContext = tile.getContext('2d')
  if (!tileContext) return '#d3d3d3'
  tileContext.fillStyle = '#eeeeee'
  tileContext.fillRect(0, 0, tile.width, tile.height)
  tileContext.fillStyle = '#b8b8b8'
  tileContext.fillRect(0, 0, unit, unit)
  tileContext.fillRect(unit, unit, unit, unit)
  return ctx.createPattern(tile, 'repeat') || '#d3d3d3'
}

const drawStroke = (ctx: CanvasRenderingContext2D, stroke: MaskStroke, mode: 'overlay' | 'mask' | 'guide') => {
  if (!stroke.points.length) return
  ctx.save()
  const eraseToBlack = mode === 'mask' && stroke.erase
  ctx.globalCompositeOperation = eraseToBlack ? 'source-over' : stroke.erase ? 'destination-out' : 'source-over'
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  ctx.strokeStyle = mode === 'mask'
    ? (eraseToBlack ? '#000000' : '#ffffff')
    : mode === 'guide'
      ? 'rgba(47, 128, 255, .58)'
      : createCheckerPattern(ctx)
  ctx.fillStyle = ctx.strokeStyle
  ctx.lineWidth = stroke.size
  const first = stroke.points[0]
  if (stroke.points.length === 1) {
    ctx.beginPath()
    ctx.arc(first.x, first.y, stroke.size / 2, 0, Math.PI * 2)
    ctx.fill()
  } else {
    ctx.beginPath()
    ctx.moveTo(first.x, first.y)
    stroke.points.slice(1).forEach((point) => ctx.lineTo(point.x, point.y))
    ctx.stroke()
  }
  ctx.restore()
}

const redrawOverlay = () => {
  const canvas = overlayCanvasRef.value
  const ctx = canvas?.getContext('2d')
  if (!canvas || !ctx) return
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  strokes.value.forEach((stroke) => drawStroke(ctx, stroke, 'overlay'))
  if (drawingStroke) drawStroke(ctx, drawingStroke, 'overlay')
}

const startSelection = (event: PointerEvent) => {
  if (loading.value || loadError.value) return
  const canvas = event.currentTarget as HTMLCanvasElement
  canvas.setPointerCapture(event.pointerId)
  const point = pointerPoint(event)
  drawingStroke = {
    points: [point],
    size: brushSize.value * imageSize.value.width / Math.max(320, canvas.getBoundingClientRect().width),
    erase: eraser.value
  }
  redoStrokes.value = []
  redrawOverlay()
}

const continueSelection = (event: PointerEvent) => {
  if (!drawingStroke) return
  const point = pointerPoint(event)
  const previous = drawingStroke.points[drawingStroke.points.length - 1]
  if (Math.hypot(point.x - previous.x, point.y - previous.y) < 2) return
  drawingStroke.points.push(point)
  redrawOverlay()
}

const updateBrushCursor = (event: PointerEvent) => {
  const canvas = overlayCanvasRef.value
  if (!canvas) return
  const rect = canvas.getBoundingClientRect()
  brushCursor.value = {
    visible: true,
    x: event.clientX - rect.left,
    y: event.clientY - rect.top
  }
}

const handleMaskPointerMove = (event: PointerEvent) => {
  updateBrushCursor(event)
  continueSelection(event)
}

const hideBrushCursor = () => { brushCursor.value.visible = false }

const endSelection = (event: PointerEvent) => {
  if (!drawingStroke) return
  const canvas = event.currentTarget as HTMLCanvasElement
  if (canvas.hasPointerCapture(event.pointerId)) canvas.releasePointerCapture(event.pointerId)
  strokes.value = [...strokes.value, drawingStroke]
  drawingStroke = null
  redrawOverlay()
}

const undo = () => {
  const item = strokes.value[strokes.value.length - 1]
  if (!item) return
  strokes.value = strokes.value.slice(0, -1)
  redoStrokes.value = [...redoStrokes.value, item]
  redrawOverlay()
}

const redo = () => {
  const item = redoStrokes.value[redoStrokes.value.length - 1]
  if (!item) return
  redoStrokes.value = redoStrokes.value.slice(0, -1)
  strokes.value = [...strokes.value, item]
  redrawOverlay()
}

const createMaskCanvas = () => {
  const canvas = document.createElement('canvas')
  canvas.width = imageSize.value.width
  canvas.height = imageSize.value.height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('浏览器无法创建蒙版')
  ctx.fillStyle = '#000000'
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  strokes.value.forEach((stroke) => drawStroke(ctx, stroke, 'mask'))
  return canvas
}

const confirm = async () => {
  const sourceCanvas = sourceCanvasRef.value
  if (!sourceCanvas || !hasEditableMask.value || saving.value) return
  saving.value = true
  try {
    const maskCanvas = createMaskCanvas()
    const guideCanvas = document.createElement('canvas')
    guideCanvas.width = sourceCanvas.width
    guideCanvas.height = sourceCanvas.height
    const guideCtx = guideCanvas.getContext('2d')
    if (!guideCtx) throw new Error('浏览器无法创建重绘参考图')
    guideCtx.drawImage(sourceCanvas, 0, 0)
    const guideLayer = document.createElement('canvas')
    guideLayer.width = sourceCanvas.width
    guideLayer.height = sourceCanvas.height
    const guideLayerContext = guideLayer.getContext('2d')
    if (!guideLayerContext) throw new Error('浏览器无法创建重绘参考层')
    strokes.value.forEach((stroke) => drawStroke(guideLayerContext, stroke, 'guide'))
    guideCtx.drawImage(guideLayer, 0, 0)
    emit('confirm', {
      prompt: prompt.value.trim(),
      width: sourceCanvas.width,
      height: sourceCanvas.height,
      maskBlob: await canvasToBlob(maskCanvas),
      guideBlob: await canvasToBlob(guideCanvas)
    })
  } catch (error: any) {
    loadError.value = error?.message || '蒙版准备失败'
  } finally {
    saving.value = false
  }
}

const handleKeydown = (event: KeyboardEvent) => {
  if (event.key === 'Escape') emit('close')
  if (!(event.metaKey || event.ctrlKey)) return
  if (event.key.toLowerCase() === 'z' && event.shiftKey) {
    event.preventDefault()
    redo()
  } else if (event.key.toLowerCase() === 'z') {
    event.preventDefault()
    undo()
  } else if (event.key.toLowerCase() === 'y') {
    event.preventDefault()
    redo()
  }
}

watch(
  () => props.sourceBlob,
  async (blob) => {
    if (!blob) return
    loading.value = true
    loadError.value = ''
    sourceBitmap?.close()
    sourceBitmap = null
    try {
      sourceBitmap = await createImageBitmap(blob)
      imageSize.value = { width: sourceBitmap.width, height: sourceBitmap.height }
      const sourceCanvas = sourceCanvasRef.value
      const overlayCanvas = overlayCanvasRef.value
      if (!sourceCanvas || !overlayCanvas) throw new Error('编辑画布初始化失败')
      sourceCanvas.width = overlayCanvas.width = sourceBitmap.width
      sourceCanvas.height = overlayCanvas.height = sourceBitmap.height
      sourceCanvas.getContext('2d')?.drawImage(sourceBitmap, 0, 0)
      strokes.value = []
      redoStrokes.value = []
      eraser.value = false
      redrawOverlay()
    } catch (error: any) {
      loadError.value = error?.message || '原图载入失败'
    } finally {
      loading.value = false
    }
  },
  { immediate: true }
)

onMounted(() => window.addEventListener('keydown', handleKeydown))
onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown)
  sourceBitmap?.close()
})
</script>

<style scoped>
.image-inpaint {
  position: fixed;
  inset: 5vh 5vw;
  z-index: 225;
  display: grid;
  grid-template-rows: 52px minmax(0, 1fr) auto;
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, .15);
  border-radius: 22px;
  background: #222224;
  color: #fff;
  box-shadow: 0 36px 120px rgba(0, 0, 0, .72);
}
.image-inpaint__header {
  padding: 0 28px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid rgba(255, 255, 255, .1);
}
.image-inpaint__header strong { font-size: 18px; letter-spacing: -.02em; }
.image-inpaint__header > button {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 10px;
  background: transparent;
  color: rgba(255, 255, 255, .9);
  cursor: pointer;
}
.image-inpaint__header > button:hover { background: rgba(255, 255, 255, .07); }
.image-inpaint__header svg { width: 19px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; }
.image-inpaint__body {
  min-height: 0;
  padding: 20px 30px 16px;
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  gap: 16px;
}
.image-inpaint__toolbar {
  justify-self: center;
  display: flex;
  align-items: center;
  gap: 0;
  height: 42px;
  padding: 7px 6px;
  box-sizing: border-box;
  border: 1px solid rgba(255, 255, 255, .1);
  border-radius: 30px;
  background: rgba(20, 20, 21, .98);
  box-shadow: 0 14px 40px rgba(0, 0, 0, .34);
}
.image-inpaint__toolbar button {
  width: 33px;
  height: 26px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: rgba(255, 255, 255, .62);
  cursor: pointer;
}
.image-inpaint__toolbar button.is-active { background: #f6f6f7; color: #141416; }
.image-inpaint__toolbar button:disabled { opacity: .25; cursor: not-allowed; }
.image-inpaint__toolbar button svg { width: 16px; fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }
.image-inpaint__toolbar > i { width: 1px; height: 20px; margin: 0 3px; background: rgba(255, 255, 255, .12); }
.image-inpaint__toolbar label { display: flex; align-items: center; gap: 3px; padding: 0; }
.image-inpaint__toolbar label input { width: 72px; accent-color: #a4a4a8; cursor: pointer; }
.image-inpaint__toolbar label b { min-width: 20px; color: rgba(255, 255, 255, .9); font-size: 13px; font-variant-numeric: tabular-nums; }
.image-inpaint__toolbar button:nth-last-child(-n + 2) { width: 29px; }
.image-inpaint__stage-shell { width: 100%; min-height: 0; display: grid; align-items: start; justify-items: center; overflow: hidden; }
.image-inpaint__stage {
  position: relative;
  height: calc(100% - 4px);
  box-sizing: border-box;
  max-height: min(54vh, 590px);
  max-width: min(1080px, 90vw);
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, .15);
  border-radius: 9px;
  background: #0a0a0b;
  box-shadow: 0 18px 60px rgba(0, 0, 0, .38);
}
.image-inpaint__stage canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
.image-inpaint__mask { touch-action: none; cursor: none; }
.image-inpaint__mask.is-erasing { cursor: none; }
.image-inpaint__brush-cursor {
  position: absolute;
  z-index: 4;
  transform: translate(-50%, -50%);
  box-sizing: border-box;
  border: 2px solid rgba(255, 255, 255, .92);
  border-radius: 50%;
  box-shadow: 0 0 0 1px rgba(0, 0, 0, .42);
  pointer-events: none;
}
.image-inpaint__loading { position: absolute; inset: 0; display: grid; place-items: center; background: rgba(9, 9, 10, .9); color: rgba(255, 255, 255, .62); }
.image-inpaint__loading.is-error { color: #ff9b9b; }
.image-inpaint__footer {
  position: relative;
  min-height: 127px;
  padding: 20px 20px 21px;
  box-sizing: border-box;
  border-top: 1px solid rgba(255, 255, 255, .1);
}
.image-inpaint__footer.is-erase { min-height: 127px; }
.image-inpaint__footer textarea {
  width: 100%;
  height: 80px;
  min-height: 80px;
  box-sizing: border-box;
  resize: none;
  padding: 14px 90px 14px 10px;
  border: 1px solid transparent;
  border-radius: 18px;
  outline: none;
  background: rgba(255, 255, 255, .05);
  color: #fff;
  font: 14px/1.6 Inter, "PingFang SC", sans-serif;
}
.image-inpaint__footer textarea::placeholder { color: rgba(255, 255, 255, .3); font-weight: 700; }
.image-inpaint__footer textarea:focus { border-color: rgba(255, 255, 255, .12); }
.image-inpaint__footer > button {
  position: absolute;
  right: 32px;
  bottom: 33px;
  min-width: 61px;
  width: 61px;
  height: 36px;
  padding: 0;
  border: 0;
  border-radius: 25px;
  background: #f6f6f7;
  color: #111;
  font: 900 15px/1 Inter, "PingFang SC", sans-serif;
  cursor: pointer;
  box-shadow: 0 8px 22px rgba(0, 0, 0, .2);
}
.image-inpaint__footer.is-erase > button { bottom: 33px; }
.image-inpaint__footer > button span { margin-right: 6px; font-size: 19px; vertical-align: -1px; }
.image-inpaint__footer > button:disabled { opacity: .35; cursor: not-allowed; }
.image-inpaint__footer > button:not(:disabled):hover { transform: translateY(-1px); background: #fff; }
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
@media (max-width: 900px) {
  .image-inpaint { inset: 2vh 2vw; }
  .image-inpaint__body { padding-inline: 12px; }
  .image-inpaint__toolbar label input { width: 86px; }
  .image-inpaint__stage { max-width: 92vw; }
}
</style>
