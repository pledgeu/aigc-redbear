<template>
  <Transition name="rose-loading-fade" @after-leave="finishLeave">
    <div v-show="visible" class="rose-loading" role="status" aria-live="polite" aria-label="页面加载中">
      <div ref="hostRef" class="rose-three-loader" aria-hidden="true"></div>
    </div>
  </Transition>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps<{
  visible: boolean
}>()

type RoseConfig = {
  particleCount: number
  trailSpan: number
  durationMs: number
  rotationDurationMs: number
  pulseDurationMs: number
  strokeWidth: number
  roseA: number
  roseABoost: number
  roseBreathBase: number
  roseBreathBoost: number
  roseK: number
  roseScale: number
  size: number
}

const SVG_NS = 'http://www.w3.org/2000/svg'
const config: RoseConfig = {
  particleCount: 76,
  trailSpan: 0.31,
  durationMs: 5300,
  rotationDurationMs: 28000,
  pulseDurationMs: 4400,
  strokeWidth: 4.6,
  roseA: 9.2,
  roseABoost: 0.6,
  roseBreathBase: 0.72,
  roseBreathBoost: 0.28,
  roseK: 3,
  roseScale: 3.25,
  size: 176,
}

const hostRef = ref<HTMLElement | null>(null)
let animationFrame = 0
let root: HTMLDivElement | null = null
let group: SVGGElement | null = null
let path: SVGPathElement | null = null
let particles: SVGCircleElement[] = []

function normalizeProgress(progress: number) {
  return ((progress % 1) + 1) % 1
}

function getPoint(progress: number, detailScale: number) {
  const t = progress * Math.PI * 2
  const a = config.roseA + detailScale * config.roseABoost
  const r = a * (config.roseBreathBase + detailScale * config.roseBreathBoost) * Math.cos(Math.round(config.roseK) * t)

  return {
    x: 50 + Math.cos(t) * r * config.roseScale,
    y: 50 + Math.sin(t) * r * config.roseScale,
  }
}

function buildPath(detailScale: number, steps = 360) {
  return Array.from({ length: steps + 1 }, (_, index) => {
    const point = getPoint(index / steps, detailScale)
    return `${index === 0 ? 'M' : 'L'} ${point.x.toFixed(2)} ${point.y.toFixed(2)}`
  }).join(' ')
}

function getDetailScale(time: number) {
  const pulseProgress = (time % config.pulseDurationMs) / config.pulseDurationMs
  const pulseAngle = pulseProgress * Math.PI * 2
  return 0.52 + ((Math.sin(pulseAngle + 0.55) + 1) / 2) * 0.48
}

function getRotation(time: number) {
  return -((time % config.rotationDurationMs) / config.rotationDurationMs) * 360
}

function getParticle(index: number, progress: number, detailScale: number) {
  const tailOffset = index / (config.particleCount - 1)
  const point = getPoint(normalizeProgress(progress - tailOffset * config.trailSpan), detailScale)
  const fade = Math.pow(1 - tailOffset, 0.56)

  return {
    x: point.x,
    y: point.y,
    radius: 0.9 + fade * 2.7,
    opacity: 0.04 + fade * 0.96,
  }
}

function render() {
  if (!group || !path) return

  // Keep one animation phase across app bootstraps and full-document jumps.
  // performance.now() restarts for every document and made the rose snap back
  // to its first frame when switching pages. Date.now() is shared by both
  // documents, so replacing one loader instance with another stays continuous.
  const time = Date.now()
  const progress = (time % config.durationMs) / config.durationMs
  const detailScale = getDetailScale(time)

  group.setAttribute('transform', `rotate(${getRotation(time)} 50 50)`)
  path.setAttribute('d', buildPath(detailScale))

  particles.forEach((node, index) => {
    const particle = getParticle(index, progress, detailScale)
    node.setAttribute('cx', particle.x.toFixed(2))
    node.setAttribute('cy', particle.y.toFixed(2))
    node.setAttribute('r', particle.radius.toFixed(2))
    node.setAttribute('opacity', particle.opacity.toFixed(3))
  })

  animationFrame = window.requestAnimationFrame(render)
}

function mountLoader() {
  if (!hostRef.value || root) return

  root = document.createElement('div')
  root.className = 'rose-three-loader__inner'
  root.style.setProperty('--rose-three-size', `${config.size}px`)

  const svg = document.createElementNS(SVG_NS, 'svg')
  svg.setAttribute('viewBox', '0 0 100 100')
  svg.setAttribute('fill', 'none')
  svg.setAttribute('aria-hidden', 'true')

  group = document.createElementNS(SVG_NS, 'g')
  path = document.createElementNS(SVG_NS, 'path')
  path.setAttribute('stroke', 'currentColor')
  path.setAttribute('stroke-width', String(config.strokeWidth))
  path.setAttribute('stroke-linecap', 'round')
  path.setAttribute('stroke-linejoin', 'round')
  path.setAttribute('opacity', '0.1')

  group.appendChild(path)
  svg.appendChild(group)
  root.appendChild(svg)
  hostRef.value.appendChild(root)

  particles = Array.from({ length: config.particleCount }, () => {
    const circle = document.createElementNS(SVG_NS, 'circle')
    circle.setAttribute('fill', 'currentColor')
    group?.appendChild(circle)
    return circle
  })

  // Populate the complete trail before the browser's first paint. Waiting for
  // the first animation frame left the host empty for one frame and made the
  // route transition appear to start with a broken/incomplete rose.
  render()
}

function finishLeave() {
  // Keep the rose animating throughout the fade. A rapid return to loading
  // cancels the leave and reuses the same host instead of an empty frame.
  if (!props.visible) destroyLoader()
}

function destroyLoader() {
  if (animationFrame) {
    window.cancelAnimationFrame(animationFrame)
    animationFrame = 0
  }

  root?.remove()
  root = null
  group = null
  path = null
  particles = []
}

watch(
  () => props.visible,
  async (visible) => {
    if (visible) {
      await nextTick()
      mountLoader()
    }
  },
  { immediate: true }
)

onBeforeUnmount(destroyLoader)
</script>

<style>
.rose-loading {
  position: fixed;
  inset: 0;
  z-index: 10000;
  display: grid;
  place-items: center;
  padding: 24px;
  background:
    radial-gradient(circle at 50% 42%, rgba(255, 255, 255, 0.1), transparent 26%),
    #050505;
  color: #fff;
}

.rose-three-loader {
  display: grid;
  place-items: center;
}

.rose-three-loader__inner {
  display: inline-grid;
  place-items: center;
  width: var(--rose-three-size, 176px);
  height: var(--rose-three-size, 176px);
  color: #fff;
}

.rose-three-loader__inner svg {
  width: 100%;
  height: 100%;
  overflow: visible;
}

.rose-loading-fade-enter-active {
  transition: opacity 120ms ease-out;
}

.rose-loading-fade-leave-active {
  transition: opacity 160ms ease;
}

.rose-loading-fade-enter-from,
.rose-loading-fade-leave-to {
  opacity: 0;
}

@media (prefers-reduced-motion: reduce) {
  .rose-loading-fade-enter-active,
  .rose-loading-fade-leave-active {
    transition-duration: 1ms;
  }
}
</style>
