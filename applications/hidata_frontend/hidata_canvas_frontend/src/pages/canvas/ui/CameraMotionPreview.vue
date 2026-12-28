<template>
  <span ref="host" class="motion-scene" role="img" :aria-label="name + '三维运镜预览'"
    :style="{ backgroundPosition: posterPosition }">
    <canvas v-show="playing" ref="canvas" width="448" height="280" aria-hidden="true"></canvas>
  </span>
</template>
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{ id: string; name: string; active: boolean }>()
const host = ref<HTMLElement>()
const canvas = ref<HTMLCanvasElement>()
const playing = ref(false)
const visible = ref(false)
// Six columns by eight rows, ordered by the stable motion IDs.
const posterPosition = computed(() => {
  const index = Number(props.id.slice('motion-'.length)) - 1
  return (index % 6) * 20 + '% ' + Math.floor(index / 6) / 7 * 100 + '%'
})

let renderer: ReturnType<typeof import('../../../features/canvas/model/camera-motion-preview').acquireCameraPreview> | undefined
let release: (() => void) | undefined
let observer: IntersectionObserver | undefined
let frame = 0
let unavailable = false

watch([() => props.active, visible], async ([active, onScreen], _, cleanup) => {
  if (!active || !onScreen || unavailable || matchMedia('(prefers-reduced-motion: reduce)').matches) return
  let cancelled = false
  cleanup(() => {
    cancelled = true
    cancelAnimationFrame(frame)
    playing.value = false
  })
  try {
    if (!renderer) {
      const module = await import('../../../features/canvas/model/camera-motion-preview')
      if (cancelled) return
      renderer = module.acquireCameraPreview()
      release = module.releaseCameraPreview
    }
    await renderer.ready
    if (cancelled) return
    const start = performance.now()
    let last = -Infinity
    const draw = (now: number) => {
      if (cancelled || !canvas.value || !renderer) return
      if (now - last >= 32) {
        try {
          renderer.draw(canvas.value, props.id, ((now - start) / 6000) % 1)
          playing.value = true
          last = now
        } catch {
          unavailable = true
          playing.value = false
          return
        }
      }
      frame = requestAnimationFrame(draw)
    }
    draw(start)
  } catch {
    // The original poster remains visible when WebGL is unavailable.
    unavailable = true
  }
})

onMounted(() => {
  observer = new IntersectionObserver(([entry]) => { visible.value = Boolean(entry?.isIntersecting) })
  if (host.value) observer.observe(host.value)
})
onBeforeUnmount(() => {
  observer?.disconnect()
  cancelAnimationFrame(frame)
  release?.()
})
</script>
<style scoped>
.motion-scene, canvas { display: block; width: 100%; height: 100%; }
.motion-scene {
  background-image: url('../../../shared/assets/camera-motion/harbor-shots.webp');
  background-size: 600% 800%;
  background-repeat: no-repeat;
}
</style>
