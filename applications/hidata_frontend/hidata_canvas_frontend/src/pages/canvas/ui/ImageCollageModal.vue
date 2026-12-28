<script setup lang="ts">
import { computed, ref } from 'vue'
import { canvasToBlob } from '../../../features/canvas/lib/image-processing'
const props = defineProps<{ images: { id: string; name: string; url: string }[]; initialId: string; readImage: (url: string) => Promise<Blob> }>()
const emit = defineEmits<{ close: []; save: [payload: { blob: Blob; width: number; height: number; sourceIds: string[] }] }>()
const selected = ref([props.initialId])
const layout = ref('grid')
const gap = ref(12)
const background = ref('#ffffff')
const fit = ref('contain')
const busy = ref(false)
const error = ref('')
const chosen = computed(() => selected.value.map(id => props.images.find(image => image.id === id)).filter(Boolean) as typeof props.images)
const columns = computed(() => layout.value === 'horizontal' ? chosen.value.length : layout.value === 'vertical' ? 1 : Math.ceil(Math.sqrt(chosen.value.length)))
const toggle = (id: string) => {
  if (busy.value) return
  if (selected.value.includes(id)) selected.value = selected.value.filter(value => value !== id)
  else if (selected.value.length < 16) selected.value.push(id)
}
const move = (index: number, direction: number) => {
  const next = index + direction
  if (next < 0 || next >= selected.value.length) return
  const items = [...selected.value]; [items[index], items[next]] = [items[next]!, items[index]!]; selected.value = items
}
const generate = async () => {
  if (chosen.value.length < 2 || busy.value) return
  busy.value = true; error.value = ''
  const bitmaps: ImageBitmap[] = []
  try {
    const sources = [...chosen.value]
    for (const image of sources) bitmaps.push(await createImageBitmap(await props.readImage(image.url)))
    const cols = columns.value, rows = Math.ceil(bitmaps.length / cols)
    const spacing = Math.max(0, Math.min(64, Number(gap.value) || 0))
    const cell = Math.min(1024, Math.floor((8192 - spacing * (Math.max(cols, rows) + 1)) / Math.max(cols, rows)))
    const width = cols * cell + spacing * (cols + 1), height = rows * cell + spacing * (rows + 1)
    const canvas = document.createElement('canvas'); canvas.width = width; canvas.height = height
    const ctx = canvas.getContext('2d'); if (!ctx) throw new Error('浏览器无法创建拼图')
    ctx.fillStyle = background.value; ctx.fillRect(0, 0, width, height)
    bitmaps.forEach((bitmap, index) => {
      const x = spacing + index % cols * (cell + spacing), y = spacing + Math.floor(index / cols) * (cell + spacing)
      const scale = fit.value === 'cover' ? Math.max(cell / bitmap.width, cell / bitmap.height) : Math.min(cell / bitmap.width, cell / bitmap.height)
      const w = bitmap.width * scale, h = bitmap.height * scale
      ctx.save(); ctx.beginPath(); ctx.rect(x, y, cell, cell); ctx.clip(); ctx.drawImage(bitmap, x + (cell - w) / 2, y + (cell - h) / 2, w, h); ctx.restore()
    })
    emit('save', { blob: await canvasToBlob(canvas), width, height, sourceIds: sources.map(image => image.id) })
  } catch (cause: any) { error.value = cause?.message || '拼图失败，请重试' }
  finally { bitmaps.forEach(bitmap => bitmap.close()); busy.value = false }
}
</script>
<template>
  <Teleport to="body"><div class="canvas-document-backdrop" @pointerdown.stop @mousedown.stop @click.stop @wheel.stop>
    <section class="canvas-document-dialog canvas-collage-dialog" role="dialog" aria-modal="true" aria-label="图片拼图">
      <header><div><small>图片工具 · 本地拼接，不消耗生成积分</small><h2>拼图 <small>已选 {{ selected.length }}/16 张</small></h2></div><button type="button" :disabled="busy" aria-label="关闭拼图" @click="emit('close')">×</button></header>
      <div class="canvas-collage-body">
        <aside><p>点击图片按顺序加入</p><div class="canvas-collage-sources"><button v-for="image in images" :key="image.id" type="button" :aria-label="`选择拼图素材：${image.name}`" :aria-pressed="selected.includes(image.id)" :disabled="busy || (!selected.includes(image.id) && selected.length >= 16)" @click="toggle(image.id)"><img :src="image.url" alt=""><b v-if="selected.includes(image.id)">{{ selected.indexOf(image.id) + 1 }}</b><small>{{ image.name }}</small></button></div></aside>
        <main><div class="canvas-collage-options"><label>布局<select v-model="layout" :disabled="busy" aria-label="拼图布局"><option value="grid">网格</option><option value="horizontal">横向</option><option value="vertical">纵向</option></select></label><label>间距<input v-model.number="gap" :disabled="busy" type="number" min="0" max="64" aria-label="拼图间距"></label><label>背景<input v-model="background" :disabled="busy" type="color" aria-label="拼图背景"></label><label>画面<select v-model="fit" :disabled="busy" aria-label="拼图适配"><option value="contain">完整显示</option><option value="cover">填满裁切</option></select></label></div>
          <div class="canvas-collage-preview" :style="{ gridTemplateColumns: `repeat(${Math.max(1, columns)}, minmax(0, 1fr))`, gap: Math.min(64, Math.max(0, Number(gap) || 0)) / 2 + 'px', background }"><div v-for="(image, index) in chosen" :key="image.id"><img :src="image.url" :alt="image.name" :style="{ objectFit: fit === 'cover' ? 'cover' : 'contain' }"><nav><button type="button" :disabled="busy || index === 0" :aria-label="`前移第 ${index + 1} 张`" @click="move(index, -1)">←</button><span>{{ index + 1 }}</span><button type="button" :disabled="busy || index === chosen.length - 1" :aria-label="`后移第 ${index + 1} 张`" @click="move(index, 1)">→</button></nav></div></div>
        </main>
      </div><footer><span role="status">{{ error || '保留原图，生成新的 PNG 图片节点' }}</span><div><button type="button" :disabled="busy" @click="emit('close')">取消</button><button type="button" class="is-primary" :disabled="chosen.length < 2 || busy" @click="generate">{{ busy ? '正在拼接…' : '生成拼图' }}</button></div></footer>
    </section>
  </div></Teleport>
</template>
