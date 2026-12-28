<template>
  <div ref="guideRef" class="canvas-start-guide" @pointerdown.stop @mousedown.stop @dblclick.stop @keydown.esc.stop="activeCategory = ''">
    <p class="canvas-start-guide__hint"><el-icon><Mouse /></el-icon>双击空白处新建节点，开启创作</p>
    <div class="canvas-start-categories">
      <div v-for="category in categories" :key="category.id" class="canvas-start-category" :class="{ 'is-open': activeCategory === category.id }">
        <button class="canvas-start-category__trigger" type="button" :aria-expanded="activeCategory === category.id" :aria-controls="`canvas-start-${category.id}`" @click="activeCategory = activeCategory === category.id ? '' : category.id">
          <el-icon><component :is="category.icon" /></el-icon>
          <span>{{ category.label }}</span>
          <el-icon class="canvas-start-category__chevron"><ArrowDown /></el-icon>
        </button>
        <div v-if="activeCategory === category.id" :id="`canvas-start-${category.id}`" class="canvas-start-category__options">
          <button v-for="action in category.actions" :key="action.id" type="button" @click="runAction(action.id)">
            <el-icon><component :is="action.icon" /></el-icon>
            <span>{{ action.label }}</span>
            <el-icon class="canvas-start-category__arrow"><ArrowRight /></el-icon>
          </button>
        </div>
      </div>
    </div>
    <p class="canvas-start-guide__footer">从一个想法开始，让文字、画面与声音相连</p>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ElIcon } from 'element-plus'
import { ArrowDown, ArrowRight, Box, Document, EditPen, Film, Mouse, Picture, Upload } from '@element-plus/icons-vue'
import type { CanvasNodeType } from '../../../entities/canvas/model/types'

const emit = defineEmits<{
  create: [type: CanvasNodeType]
  upload: [kind: 'media' | 'audio']
  doodle: []
  story: []
  replace: []
}>()
const activeCategory = ref('')
const guideRef = ref<HTMLElement>()
const closeOutside = (event: PointerEvent) => {
  if (!guideRef.value?.contains(event.target as Node)) activeCategory.value = ''
}
onMounted(() => document.addEventListener('pointerdown', closeOutside, true))
onBeforeUnmount(() => document.removeEventListener('pointerdown', closeOutside, true))
const categories = [
  { id: 'text', label: '文字创作', icon: Document, actions: [
    { id: 'text', label: '新建文本', icon: Document }
  ] },
  { id: 'image', label: '图片创作', icon: Picture, actions: [
    { id: 'image', label: '生成图片', icon: Picture },
    { id: 'doodle', label: '涂鸦生成', icon: EditPen },
    { id: 'upload-image', label: '上传图片', icon: Upload }
  ] },
  { id: 'video', label: '视频创作', icon: Film, actions: [
    { id: 'story', label: '剧本制片 · 自动链路', icon: Document },
    { id: 'video', label: '生成视频', icon: Film },
    { id: 'replace', label: '元素替换 / 动作迁移', icon: Film },
    { id: 'upload-video', label: '上传视频', icon: Upload }
  ] },
  { id: 'scene3d', label: '3D 创作', icon: Box, actions: [{ id: 'scene3d', label: '3D Make', icon: Box }] }
]
function runAction(id: string) {
  if (id === 'replace') emit('replace')
  else if (id === 'story') emit('story')
  else if (id === 'doodle') emit('doodle')
  else if (id.startsWith('upload-')) emit('upload', id === 'upload-audio' ? 'audio' : 'media')
  else emit('create', id as CanvasNodeType)
  activeCategory.value = ''
}
</script>
