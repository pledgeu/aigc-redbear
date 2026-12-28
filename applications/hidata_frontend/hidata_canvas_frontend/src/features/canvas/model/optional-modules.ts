import { defineAsyncComponent, h, ref, reactive } from 'vue'
import type {
  CanvasSkillDefinition,
  CanvasSkillGroup
} from './skills'

export type ImageFeatureMenuType = '' | 'quick-edit' | 'multi-grid' | 'more' | 'edit' | 'layers' | 'panorama'
export type ImageMultiGridFeatureId = 'character-three-view' | 'multi-camera-nine-grid' | 'storyboard-nine-grid' | 'super-storyboard'
export type ImageEditorTool = 'move' | 'crop' | 'scale' | 'brush' | 'text' | 'number' | 'arrow' | 'shape' | 'rect' | 'circle'
export type CanvasSearchScope = 'all' | 'name' | 'prompt'

export const ImageCollageModal = defineAsyncComponent(
  () => import('../../../pages/canvas/ui/ImageCollageModal.vue')
)
export const ImageTransformModal = defineAsyncComponent(
  () => import('../../../pages/canvas/ui/ImageTransformModal.vue')
)
export const ImageEditorModal = defineAsyncComponent(
  () => import('@hidata/frontend-sdk/image-editor')
)
export const ImageInpaintModal = defineAsyncComponent(
  () => import('../../../pages/canvas/ui/ImageInpaintModal.vue')
)
export const ImageOutpaintModal = defineAsyncComponent(
  () => import('../../../pages/canvas/ui/ImageOutpaintModal.vue')
)
export const DoodleBoardModal = defineAsyncComponent(
  () => import('../../../pages/canvas/ui/DoodleBoardModal.vue')
)
export const VideoEditor = defineAsyncComponent(
  () => import('../../../pages/canvas/ui/VideoEditor.vue')
)

export const loadCanvasAssetManager = () => (
  import('../../../pages/canvas/ui/CanvasAssetManager.vue')
)
export const CanvasAssetManager = defineAsyncComponent({
  loader: loadCanvasAssetManager,
  delay: 0,
  loadingComponent: {
    render: () => h('section', {
      'aria-live': 'polite',
      style: {
        position: 'fixed',
        zIndex: 125,
        left: '24px',
        top: '82px',
        padding: '16px 20px',
        border: '1px solid #363943',
        borderRadius: '12px',
        color: '#e8eaf0',
        background: '#181a20',
        boxShadow: '0 18px 50px #0008'
      }
    }, '正在载入资产管理…')
  }
})

export { loadImageProcessing } from '../lib/image-processing-loader'

export const createCanvasSkillCatalogLoader = () => {
  const canvasSkillColumns = ref<CanvasSkillGroup[][]>([])
  const canvasVideoSkills = ref<CanvasSkillDefinition[]>([])
  const canvasSkillMap = reactive(new Map<string, CanvasSkillDefinition>())
  let loading: Promise<void> | null = null

  const ensureCanvasSkills = () => {
    if (!loading) {
      loading = import('./skills').then((catalog) => {
        canvasSkillColumns.value = catalog.canvasSkillColumns
        canvasVideoSkills.value = catalog.canvasVideoSkills
        canvasSkillMap.clear()
        catalog.canvasSkillMap.forEach((skill, skillId) => {
          canvasSkillMap.set(skillId, skill)
        })
      }).catch((error) => {
        loading = null
        throw error
      })
    }
    return loading
  }

  return {
    canvasSkillColumns,
    canvasVideoSkills,
    canvasSkillMap,
    ensureCanvasSkills,
    isCanvasSkillSupported: (
      skill: CanvasSkillDefinition,
      nodeType: string
    ) => (skill.nodeType || 'image') === nodeType
  }
}
