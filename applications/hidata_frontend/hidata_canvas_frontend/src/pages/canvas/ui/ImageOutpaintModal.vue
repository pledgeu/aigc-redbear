<template>
  <div class="image-outpaint" role="dialog" aria-modal="true" aria-label="扩图" @pointerdown.stop @click.stop>
    <header class="image-outpaint__header">
      <div>
        <strong>扩图</strong>
        <small>选择目标比例，并描述需要延展的画面内容</small>
      </div>
      <button type="button" aria-label="关闭扩图" @click="$emit('close')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
      </button>
    </header>

    <main class="image-outpaint__body">
      <section class="image-outpaint__preview">
        <div class="image-outpaint__stage-shell">
          <div ref="stageRef" class="image-outpaint__stage" :style="{ aspectRatio: String(targetRatio) }">
            <div class="image-outpaint__grid"></div>
            <div
              v-if="previewUrl"
              class="image-outpaint__source"
              :style="placementStyle"
              @pointerdown.stop="startPlacementInteraction($event, 'move')"
            >
              <img :src="previewUrl" alt="">
            </div>
            <div v-if="loading" class="image-outpaint__loading">正在载入原图…</div>
            <div v-else-if="loadError" class="image-outpaint__loading is-error">{{ loadError }}</div>
            <i
              v-for="handle in placementHandles"
              :key="handle"
              class="image-outpaint__handle"
              :class="'is-' + handle"
              @pointerdown.stop="startPlacementInteraction($event, handle)"
            ></i>
          </div>

          <div class="image-outpaint__canvas-meta">
            <div class="image-outpaint__ratio-select">
              <span>目标比例</span>
              <div ref="ratioMenuRef" class="image-outpaint__ratio-menu">
                <button type="button" class="image-outpaint__ratio-trigger" :aria-expanded="ratioMenuOpen" aria-haspopup="menu" @click="ratioMenuOpen = !ratioMenuOpen">
                  {{ selectedRatioLabel }}
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m8 10 4 4 4-4"/></svg>
                </button>
                <div v-if="ratioMenuOpen" class="image-outpaint__ratio-popover" role="menu">
                  <button
                    v-for="item in ratios"
                    :key="item.value"
                    type="button"
                    role="menuitem"
                    :class="{ 'is-active': selectedRatio === item.value }"
                    @click="selectRatioAndClose(item.value)"
                  >
                    {{ item.label }}
                    <span v-if="selectedRatio === item.value">✓</span>
                  </button>
                </div>
              </div>
            </div>
            <label class="image-outpaint__dimension">
              <span class="sr-only">宽度</span>
              <input
                v-model.number="targetWidth"
                type="text"
                inputmode="numeric"
                aria-label="宽度"
                @input="markCustomDimensions"
                @change="applyCustomDimensions"
                @keydown.enter="applyCustomDimensions"
              >
            </label>
            <b>×</b>
            <label class="image-outpaint__dimension">
              <span class="sr-only">高度</span>
              <input
                v-model.number="targetHeight"
                type="text"
                inputmode="numeric"
                aria-label="高度"
                @input="markCustomDimensions"
                @change="applyCustomDimensions"
                @keydown.enter="applyCustomDimensions"
              >
            </label>
            <em>px</em>
          </div>
        </div>
      </section>
    </main>

    <footer class="image-outpaint__footer">
      <div class="image-outpaint__prompt-shell">
        <textarea
          v-model="prompt"
          maxlength="1200"
          placeholder="描述希望扩展出的画面内容"
          aria-label="描述希望扩展出的画面内容"
        ></textarea>
        <button
          type="button"
          aria-label="开始智能扩图"
          title="使用智能扩图服务开始处理"
          :disabled="loading || Boolean(loadError)"
          @click="confirm"
        >
          <span>ϟ</span>
          <b>{{ cost }}</b>
        </button>
      </div>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

type Placement = { x: number; y: number; width: number; height: number }
type PlacementHandle = 'move' | 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w'

const props = defineProps<{
  sourceBlob?: Blob | null
  title?: string
  cost?: number
}>()

const emit = defineEmits<{
  close: []
  confirm: [payload: {
    prompt: string
    ratio: string
    width: number
    height: number
    placement: Placement
  }]
}>()

const ratios = [
  { value: 'original', label: '原始' },
  { value: '16:9', label: '16:9' },
  { value: '9:16', label: '9:16' },
  { value: '1:1', label: '1:1' },
  { value: '3:4', label: '3:4' },
  { value: '4:3', label: '4:3' },
  { value: '21:9', label: '21:9' },
  { value: '9:21', label: '9:21' }
]
const placementHandles: Exclude<PlacementHandle, 'move'>[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']
const stageRef = ref<HTMLElement>()
const previewUrl = ref('')
const loading = ref(true)
const loadError = ref('')
const prompt = ref('')
const sourceWidth = ref(1)
const sourceHeight = ref(1)
const selectedRatio = ref('original')
const ratioMenuOpen = ref(false)
const ratioMenuRef = ref<HTMLElement | null>(null)
const targetWidth = ref(1920)
const targetHeight = ref(1080)
const placement = ref<Placement>({ x: .25, y: .2, width: .5, height: .6 })
const MIN_OUTPUT_PIXELS = 3_686_400
const MAX_OUTPUT_PIXELS = 16_777_216
const MIN_OUTPUT_RATIO = 1 / 3
const MAX_OUTPUT_RATIO = 3
let interaction: {
  handle: PlacementHandle
  startX: number
  startY: number
  startWidth: number
  startHeight: number
  startRectWidth: number
  startRectHeight: number
  origin: Placement
} | null = null

const cost = computed(() => Math.max(0, Number(props.cost || 30)))
const sourceRatio = computed(() => sourceWidth.value / Math.max(1, sourceHeight.value))
const targetRatio = computed(() => targetWidth.value / Math.max(1, targetHeight.value))
const selectedRatioLabel = computed(() => ratios.find((item) => item.value === selectedRatio.value)?.label || '自定义')
const placementStyle = computed(() => ({
  left: `${placement.value.x * 100}%`,
  top: `${placement.value.y * 100}%`,
  width: `${placement.value.width * 100}%`,
  height: `${placement.value.height * 100}%`
}))

const normalizeCanvasDimensions = (width: number, height: number) => {
  const rawWidth = Math.max(1, Number(width) || 1)
  const rawHeight = Math.max(1, Number(height) || 1)
  const ratio = Math.max(MIN_OUTPUT_RATIO, Math.min(MAX_OUTPUT_RATIO, rawWidth / rawHeight))
  const rawPixels = rawWidth * rawHeight
  const pixels = Math.max(MIN_OUTPUT_PIXELS, Math.min(MAX_OUTPUT_PIXELS, rawPixels))
  const roundToStep = rawPixels < MIN_OUTPUT_PIXELS
    ? (value: number) => Math.ceil(value / 8) * 8
    : rawPixels > MAX_OUTPUT_PIXELS
      ? (value: number) => Math.floor(value / 8) * 8
      : (value: number) => Math.round(value / 8) * 8
  return {
    width: Math.max(256, Math.min(8192, roundToStep(Math.sqrt(pixels * ratio)))),
    height: Math.max(256, Math.min(8192, roundToStep(Math.sqrt(pixels / ratio))))
  }
}

const ratioNumber = (value: string) => {
  if (value === 'original') return sourceRatio.value
  if (value === 'custom') return targetRatio.value
  const [width, height] = value.split(':').map(Number)
  return width / height
}

const fitSourcePlacement = (scale = .34) => {
  const width = scale
  const height = Math.min(.88, width * targetRatio.value / sourceRatio.value)
  const normalizedWidth = height >= .88 ? .88 * sourceRatio.value / targetRatio.value : width
  placement.value = {
    x: (1 - normalizedWidth) / 2,
    y: (1 - Math.min(.88, height)) / 2,
    width: normalizedWidth,
    height: Math.min(.88, height)
  }
}

const updateTargetDimensions = (ratio: number) => {
  const baseWidth = Math.max(sourceWidth.value, sourceHeight.value * ratio)
  const baseHeight = Math.max(sourceHeight.value, sourceWidth.value / ratio)
  const normalized = normalizeCanvasDimensions(baseWidth * 1.5, baseHeight * 1.5)
  targetWidth.value = normalized.width
  targetHeight.value = normalized.height
  fitSourcePlacement()
}

const selectRatio = (value: string) => {
  selectedRatio.value = value
  if (value !== 'custom') updateTargetDimensions(ratioNumber(value))
}

const selectRatioAndClose = (value: string) => {
  selectRatio(value)
  ratioMenuOpen.value = false
}

const applyCustomDimensions = () => {
  const normalized = normalizeCanvasDimensions(Number(targetWidth.value) || 1024, Number(targetHeight.value) || 1024)
  targetWidth.value = normalized.width
  targetHeight.value = normalized.height
  selectedRatio.value = 'custom'
  fitSourcePlacement()
}

const markCustomDimensions = () => {
  selectedRatio.value = 'custom'
}

const startPlacementInteraction = (event: PointerEvent, handle: PlacementHandle) => {
  const target = event.currentTarget as HTMLElement
  const stageRect = stageRef.value?.getBoundingClientRect()
  target.setPointerCapture(event.pointerId)
  interaction = {
    handle,
    startX: event.clientX,
    startY: event.clientY,
    startWidth: targetWidth.value,
    startHeight: targetHeight.value,
    startRectWidth: stageRect?.width || 1,
    startRectHeight: stageRect?.height || 1,
    origin: { ...placement.value }
  }
  target.addEventListener('pointermove', updatePlacementInteraction)
  target.addEventListener('pointerup', endPlacementInteraction, { once: true })
  target.addEventListener('pointercancel', endPlacementInteraction, { once: true })
}

const updatePlacementInteraction = (event: PointerEvent) => {
  const stage = stageRef.value
  if (!stage || !interaction) return
  const normalizedDx = (event.clientX - interaction.startX) / Math.max(1, interaction.startRectWidth)
  const normalizedDy = (event.clientY - interaction.startY) / Math.max(1, interaction.startRectHeight)
  const origin = interaction.origin
  if (interaction.handle === 'move') {
    placement.value = {
      ...origin,
      x: Math.max(0, Math.min(1 - origin.width, origin.x + normalizedDx)),
      y: Math.max(0, Math.min(1 - origin.height, origin.y + normalizedDy))
    }
    return
  }

  const startWidth = interaction.startWidth
  const startHeight = interaction.startHeight
  const sourcePixelWidth = origin.width * startWidth
  const sourcePixelHeight = origin.height * startHeight
  let left = origin.x * startWidth
  let right = (1 - origin.x - origin.width) * startWidth
  let top = origin.y * startHeight
  let bottom = (1 - origin.y - origin.height) * startHeight
  const dx = normalizedDx * startWidth
  const dy = normalizedDy * startHeight
  if (interaction.handle.includes('w')) left = Math.max(0, left - dx)
  if (interaction.handle.includes('e')) right = Math.max(0, right + dx)
  if (interaction.handle.includes('n')) top = Math.max(0, top - dy)
  if (interaction.handle.includes('s')) bottom = Math.max(0, bottom + dy)
  const width = Math.round((left + sourcePixelWidth + right) / 8) * 8
  const height = Math.round((top + sourcePixelHeight + bottom) / 8) * 8
  const ratio = width / Math.max(1, height)
  if (width < 256 || height < 256 || width > 8192 || height > 8192 || ratio < MIN_OUTPUT_RATIO || ratio > MAX_OUTPUT_RATIO) return
  targetWidth.value = width
  targetHeight.value = height
  selectedRatio.value = 'custom'
  placement.value = {
    x: left / width,
    y: top / height,
    width: sourcePixelWidth / width,
    height: sourcePixelHeight / height
  }
}

const endPlacementInteraction = (event: PointerEvent) => {
  const target = event.currentTarget as HTMLElement
  target.removeEventListener('pointermove', updatePlacementInteraction)
  interaction = null
}

const confirm = () => {
  // Normalize dimensions without resetting the placement the user just
  // adjusted. The old flow called applyCustomDimensions() here and silently
  // moved the image back to the center before submission.
  const normalized = normalizeCanvasDimensions(Number(targetWidth.value) || 1024, Number(targetHeight.value) || 1024)
  targetWidth.value = normalized.width
  targetHeight.value = normalized.height
  emit('confirm', {
    prompt: prompt.value.trim(),
    ratio: selectedRatio.value === 'custom'
      ? `${targetWidth.value}:${targetHeight.value}`
      : selectedRatio.value === 'original'
        ? `${sourceWidth.value}:${sourceHeight.value}`
        : selectedRatio.value,
    width: targetWidth.value,
    height: targetHeight.value,
    placement: { ...placement.value }
  })
}

const handleKeydown = (event: KeyboardEvent) => {
  if (event.key !== 'Escape') return
  if (ratioMenuOpen.value) {
    ratioMenuOpen.value = false
    return
  }
  emit('close')
}

const handleDocumentPointerdown = (event: PointerEvent) => {
  if (!ratioMenuOpen.value) return
  const target = event.target
  if (target instanceof Node && !ratioMenuRef.value?.contains(target)) {
    ratioMenuOpen.value = false
  }
}

watch(
  () => props.sourceBlob,
  async (blob) => {
    if (!blob) return
    loading.value = true
    loadError.value = ''
    if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
    try {
      const bitmap = await createImageBitmap(blob)
      sourceWidth.value = bitmap.width
      sourceHeight.value = bitmap.height
      bitmap.close()
      previewUrl.value = URL.createObjectURL(blob)
      selectedRatio.value = 'original'
      updateTargetDimensions(sourceRatio.value)
    } catch (error: any) {
      loadError.value = error?.message || '原图载入失败'
    } finally {
      loading.value = false
    }
  },
  { immediate: true }
)

onMounted(() => {
  window.addEventListener('keydown', handleKeydown)
  window.addEventListener('pointerdown', handleDocumentPointerdown)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown)
  window.removeEventListener('pointerdown', handleDocumentPointerdown)
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
})
</script>

<style scoped>
.image-outpaint {
  position: fixed;
  inset: 5vh 5vw;
  z-index: 220;
  display: grid;
  grid-template-rows: 52px minmax(0,1fr) auto;
  overflow: hidden;
  border: 1px solid rgba(255,255,255,.16);
  border-radius: 22px;
  background: #222224;
  color: #fff;
  box-shadow: 0 36px 120px rgba(0,0,0,.72);
}
.image-outpaint__header {
  padding: 0 28px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-bottom: 1px solid rgba(255,255,255,.1);
}
.image-outpaint__header > div { display: flex; align-items: baseline; gap: 12px; }
.image-outpaint__header strong { font-size: 18px; letter-spacing: -.02em; }
.image-outpaint__header small { color: rgba(255,255,255,.37); font-size: 13px; }
.image-outpaint__header button {
  width: 28px; height: 28px; display: grid; place-items: center; border: 0; border-radius: 10px;
  background: transparent; color: rgba(255,255,255,.9); cursor: pointer;
}
.image-outpaint__header button:hover { background: rgba(255,255,255,.07); }
.image-outpaint__header button svg { width: 19px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; }
.image-outpaint__body {
  min-height: 0;
  padding: 0 30px;
}
.image-outpaint__preview {
  width: 100%;
  height: 100%;
  min-height: 0;
  display: grid;
  align-items: start;
  justify-items: center;
  box-sizing: border-box;
  padding-top: 30px;
  overflow: visible;
}
.image-outpaint__stage-shell {
  position: relative;
  display: grid;
  place-items: center;
  padding-bottom: 59px;
}
.image-outpaint__stage {
  position: relative;
  width: auto;
  height: min(46.5vh, 560px);
  max-height: calc(100vh - 340px);
  max-width: min(900px, 78vw);
  border: 1.5px solid rgba(255,255,255,.72);
  background: #19191a;
  box-shadow: 0 18px 60px rgba(0,0,0,.28);
}
.image-outpaint__grid {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image:
    linear-gradient(to right, transparent 33.15%, rgba(255,255,255,.11) 33.28%, transparent 33.42%, transparent 66.51%, rgba(255,255,255,.11) 66.64%, transparent 66.78%),
    linear-gradient(to bottom, transparent 33.15%, rgba(255,255,255,.11) 33.28%, transparent 33.42%, transparent 66.51%, rgba(255,255,255,.11) 66.64%, transparent 66.78%);
}
.image-outpaint__source {
  position: absolute;
  box-sizing: border-box;
  touch-action: none;
  cursor: move;
}
.image-outpaint__source img { width: 100%; height: 100%; display: block; object-fit: fill; pointer-events: none; user-select: none; }
.image-outpaint__handle {
  position: absolute;
  z-index: 6;
  width: 10px; height: 10px;
  border: 1px solid rgba(0,0,0,.18);
  border-radius: 3px;
  background: #fff;
  box-shadow: 0 1px 5px rgba(0,0,0,.35);
  touch-action: none;
}
.image-outpaint__handle.is-nw { left: -6px; top: -6px; cursor: nwse-resize; }
.image-outpaint__handle.is-n { left: 50%; top: -6px; transform: translateX(-50%); cursor: ns-resize; }
.image-outpaint__handle.is-ne { right: -6px; top: -6px; cursor: nesw-resize; }
.image-outpaint__handle.is-e { right: -6px; top: 50%; transform: translateY(-50%); cursor: ew-resize; }
.image-outpaint__handle.is-se { right: -6px; bottom: -6px; cursor: nwse-resize; }
.image-outpaint__handle.is-s { left: 50%; bottom: -6px; transform: translateX(-50%); cursor: ns-resize; }
.image-outpaint__handle.is-sw { left: -6px; bottom: -6px; cursor: nesw-resize; }
.image-outpaint__handle.is-w { left: -6px; top: 50%; transform: translateY(-50%); cursor: ew-resize; }
.image-outpaint__loading { position: absolute; inset: 0; display: grid; place-items: center; background: rgba(9,9,10,.88); color: rgba(255,255,255,.62); }
.image-outpaint__loading.is-error { color: #ff9b9b; }
.image-outpaint__canvas-meta {
  position: absolute;
  left: 50%;
  bottom: 0;
  z-index: 4;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: max-content;
  height: 40px;
  padding: 0 8px;
  box-sizing: border-box;
  border: 1px solid rgba(255,255,255,.13);
  border-radius: 30px;
  background: rgba(28,28,30,.96);
  box-shadow: 0 14px 40px rgba(0,0,0,.48);
  backdrop-filter: blur(18px);
}
.image-outpaint__canvas-meta b { color: rgba(255,255,255,.78); font-size: 14px; }
.image-outpaint__canvas-meta em { color: rgba(255,255,255,.8); font-size: 13px; font-style: normal; font-weight: 800; }
.image-outpaint__ratio-select { display: flex; align-items: center; gap: 8px; }
.image-outpaint__ratio-select span { color: rgba(255,255,255,.78); font-size: 14px; font-weight: 800; }
.image-outpaint__ratio-menu { position: relative; }
.image-outpaint__ratio-trigger {
  min-width: 58px;
  height: 24px;
  padding: 0 4px;
  border: 0;
  outline: none;
  background: transparent;
  color: #fff;
  font: 800 14px/1 Inter, "PingFang SC", sans-serif;
  cursor: pointer;
}
.image-outpaint__ratio-trigger svg { width: 14px; margin-left: 2px; fill: none; stroke: currentColor; stroke-width: 1.8; vertical-align: -3px; }
.image-outpaint__ratio-popover {
  position: absolute;
  left: -5px;
  bottom: calc(100% + 7px);
  z-index: 12;
  width: 86px;
  padding: 7px;
  border: 1px solid rgba(255,255,255,.12);
  border-radius: 14px;
  background: rgba(25,25,26,.98);
  box-shadow: 0 15px 42px rgba(0,0,0,.45);
}
.image-outpaint__ratio-popover button {
  width: 100%;
  height: 30px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 7px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: rgba(255,255,255,.86);
  font: 700 13px/1 Inter, "PingFang SC", sans-serif;
  cursor: pointer;
}
.image-outpaint__ratio-popover button:hover,
.image-outpaint__ratio-popover button.is-active { background: rgba(255,255,255,.07); color: #fff; }
.image-outpaint__ratio-popover button span { color: #fff; }
.image-outpaint__dimension input {
  width: 64px;
  height: 24px;
  padding: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: #fff;
  text-align: center;
  font: 800 14px/1 Inter, "PingFang SC", sans-serif;
}
.image-outpaint__dimension input:focus { border-radius: 7px; background: rgba(255,255,255,.07); }
.image-outpaint__dimension input::-webkit-inner-spin-button { display: none; }
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0,0,0,0);
  white-space: nowrap;
  border: 0;
}
.image-outpaint__footer {
  min-height: 121px;
  padding: 20px;
  box-sizing: border-box;
  border-top: 1px solid rgba(255,255,255,.1);
}
.image-outpaint__prompt-shell {
  position: relative;
  width: 100%;
  height: 80px;
  min-height: 80px;
  border-radius: 18px;
  background: rgba(255,255,255,.045);
}
.image-outpaint__prompt-shell textarea {
  width: 100%;
  height: 100%;
  min-height: 80px;
  box-sizing: border-box;
  resize: none;
  padding: 14px 80px 14px 10px;
  border: 1px solid transparent;
  border-radius: 18px;
  outline: none;
  background: transparent;
  color: #fff;
  font: 14px/1.6 Inter, "PingFang SC", sans-serif;
}
.image-outpaint__prompt-shell textarea::placeholder { color: rgba(255,255,255,.31); font-weight: 700; }
.image-outpaint__prompt-shell textarea:focus { border-color: rgba(255,255,255,.12); }
.image-outpaint__prompt-shell > button {
  position: absolute;
  right: 12px;
  bottom: 11px;
  min-width: 52px;
  height: 36px;
  padding: 0 13px;
  border: 0;
  border-radius: 24px;
  background: #f4f5f7;
  color: #111;
  font: 900 15px/1 Inter, "PingFang SC", sans-serif;
  cursor: pointer;
  box-shadow: 0 8px 22px rgba(0,0,0,.2);
}
.image-outpaint__prompt-shell > button span { margin-right: 6px; font-size: 20px; vertical-align: -1px; }
.image-outpaint__prompt-shell > button:disabled { opacity: .35; cursor: not-allowed; }
.image-outpaint__prompt-shell > button:not(:disabled):hover { transform: translateY(-1px); background: #fff; }
@media (max-width: 900px) {
  .image-outpaint { inset: 2vh 2vw; }
  .image-outpaint__header > div { display: grid; }
  .image-outpaint__header small { display: none; }
  .image-outpaint__body { padding-inline: 12px; }
  .image-outpaint__stage { max-width: 88vw; }
  .image-outpaint__canvas-meta { transform: translateX(-50%) scale(.9); }
}
</style>
