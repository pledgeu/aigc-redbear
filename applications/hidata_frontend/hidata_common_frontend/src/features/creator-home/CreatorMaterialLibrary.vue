<template>
  <section id="materials" ref="librarySection" class="material-library" aria-labelledby="materials-title">
    <header class="material-heading">
      <div><h2 id="materials-title">精选案例</h2><p class="case-heading-subtitle">看作品，了解创作过程</p></div>
      <div class="material-heading-actions"><span class="material-count" role="status">{{ visibleMaterials.length }} 个案例</span><button class="material-saved-filter" :class="{ 'is-active': onlySaved }" :aria-pressed="onlySaved" title="收藏保存在当前浏览器" @click="onlySaved = !onlySaved"><el-icon><StarFilled v-if="onlySaved" /><Star v-else /></el-icon>我的收藏 <span>{{ savedIds.length }}</span></button></div>
    </header>

    <div class="material-media-types" aria-label="案例类型"><button v-for="type in mediaTypes" :key="type.id" :class="{ 'is-active': mediaType === type.id }" :aria-pressed="mediaType === type.id" @click="mediaType = type.id">{{ type.label }} <span>{{ type.count }}</span></button></div>
    <p v-if="loading" class="material-load-status" role="status">正在加载更多案例…</p>
    <p v-if="loadError" class="material-load-status" role="alert">更多案例暂时无法加载。<button @click="loadMaterials">重新加载</button></p>
    <div class="material-toolbar">
      <div class="material-category-navigation">
        <button class="material-category-arrow" :disabled="!canScrollBack" aria-label="向左浏览案例分类" @click="scrollCategories(-1)"><el-icon><ArrowLeft /></el-icon></button>
        <div ref="categoryStrip" class="material-categories" aria-label="案例分类" @scroll.passive="updateCategoryScroll">
          <button v-for="item in filters" :key="item.id" :class="{ 'is-active': activeFilter === item.id }" :aria-pressed="activeFilter === item.id" @click="activeFilter = item.id">{{ item.label }}</button>
        </div>
        <button class="material-category-arrow" :disabled="!canScrollForward" aria-label="向右浏览案例分类" @click="scrollCategories(1)"><el-icon><ArrowRight /></el-icon></button>
      </div>
      <label class="material-search"><input v-model="query" type="search" aria-label="搜索精选案例" placeholder="搜索案例，发现创作灵感"><button v-if="query" aria-label="清空案例搜索" @click="query = ''"><el-icon><Close /></el-icon></button><el-icon v-else><Search /></el-icon></label>
    </div>

    <div v-if="visibleMaterials.length" class="material-grid">
      <article v-for="item in displayedMaterials" :key="item.id" class="material-card">
        <button class="material-card-open" :aria-label="`查看案例：${item.title}`" @click="openMaterial(item)">
          <img :src="item.image" :alt="item.title" loading="lazy" decoding="async">
          <span v-if="item.mediaType !== 'video'" class="material-image-badge">图片案例</span><span v-if="item.mediaType === 'video'" class="material-video-badge"><el-icon><VideoPlay /></el-icon>{{ durationLabel(item.duration) }}</span>
          <span class="material-card-shade"></span>
          <span class="material-card-cta"><el-icon><View /></el-icon>查看案例</span>
        </button>
        <div class="material-card-meta">
          <img class="material-card-avatar" :src="item.image" alt="" loading="lazy">
          <div class="material-card-info"><button class="material-card-title" @click="openMaterial(item)">{{ item.title }}</button><div class="material-card-byline"><span class="material-card-category">{{ item.category }}</span><span>{{ item.author || '精选' }}</span></div></div>
          <button class="material-save" :class="{ 'is-saved': isSaved(item) }" :aria-pressed="isSaved(item)" :aria-label="`${isSaved(item) ? '取消收藏' : '收藏'}：${item.title}`" @click="toggleSaved(item)"><el-icon><StarFilled v-if="isSaved(item)" /><Star v-else /></el-icon></button>
        </div>
      </article>
    </div>
    <div v-else class="material-empty" role="status"><el-icon><Collection /></el-icon><h3>{{ onlySaved ? '没有符合条件的收藏' : '暂时没有找到相关案例' }}</h3><p>{{ onlySaved ? '点击案例下方的星标，留住喜欢的灵感。' : '试试「人像」「产品」或「电影」，也可以切换分类。' }}</p><button @click="resetFilters">查看全部案例</button></div>
    <div v-if="visibleMaterials.length > visibleLimit" class="material-load-more"><button @click="visibleLimit += pageSize">加载更多 <span>{{ displayedMaterials.length }} / {{ visibleMaterials.length }}</span><el-icon><ArrowDown /></el-icon></button></div>
    <p class="material-endnote">{{ onlySaved ? '收藏仅保存在当前浏览器' : '每一个灵感，都是创作的开始' }}<span>✦</span></p>
  </section>

  <dialog ref="detailDialog" :class="['material-detail', {'is-process': detailMode === 'process'}]" :aria-label="detailMode === 'process' ? selected?.title : undefined" :aria-labelledby="detailMode === 'process' ? undefined : 'material-detail-title'" @click="onBackdropClick" @cancel="onDetailCancel" @close="selected = null">
    <template v-if="selected">
      <button v-if="detailMode !== 'process'" class="material-detail-close" autofocus aria-label="关闭案例详情" :disabled="copying" @click="closeDetail"><el-icon><Close /></el-icon></button>

      <CaseProcessViewer v-if="detailMode === 'process' && canRemix && selectedProcess" :process="selectedProcess" :title="selected.title" :copying="copying" :copy-progress="copyProgress" :copy-error="copyError" @copy="copyToCanvas" @close="detailMode = 'preview'" />
      <template v-else>
        <div class="material-detail-preview"><video v-if="selected.mediaType === 'video'" :key="selected.id" :src="selected.mediaUrl" :poster="selected.image" :aria-label="selected.title" controls playsinline preload="metadata"></video><img v-else :src="selected.mediaUrl || selected.image" :alt="selected.title"></div>
        <div class="material-detail-body">
          <span class="material-eyebrow">{{ selected.mediaType === 'video' ? '视频案例' : '图片案例' }} / {{ selected.category }}</span>
          <h2 id="material-detail-title">{{ selected.title }}</h2>
          <p class="case-detail-author">{{ selected.author || '精选' }}</p>
          <p>{{ caseDescription(selected) }}</p>
          <div class="material-detail-tags"><span v-for="tag in selected.tags" :key="tag">{{ tag }}</span></div>
          <p v-if="selected.width && selected.height" class="material-file-info">{{ selected.width }} × {{ selected.height }}<span v-if="selected.mediaType === 'video' && selected.duration"> · {{ durationLabel(selected.duration) }}</span></p>
          <div v-if="canRemix" class="case-remix-intro"><strong>参考图与提示词已备齐</strong><p>查看制作节点、连接关系和提示词，找到你的创作思路。</p></div>
          <div class="material-detail-actions">
            <button v-if="canRemix" class="creator-primary-button case-remix-button" @click="showProcess">查看制作过程 <el-icon><TopRight /></el-icon></button>
            <button class="creator-outline-button" :aria-pressed="isSaved(selected)" @click="toggleSaved(selected)"><el-icon><StarFilled v-if="isSaved(selected)" /><Star v-else /></el-icon>{{ isSaved(selected) ? '已收藏' : '收藏' }}</button>
            <a @click.prevent="downloadSelected" :href="selected.mediaUrl || selected.image" :download="`${selected.id}.${(selected.mediaUrl || selected.image).split('.').pop()?.split('?')[0] || 'webp'}`"><el-icon><Download /></el-icon>下载作品</a>
          </div>
          <small v-if="canRemix" class="material-detail-note">查看制作过程后，可复制项目到自己的画布。</small>
          <small v-else-if="processLoading" class="material-detail-note" role="status">正在检查制作资料…</small>
          <small v-else-if="processError" class="material-detail-note">制作资料暂时无法加载。<button @click="loadSelectedProcess">重试</button></small>
          <small v-else class="material-detail-note">作品欣赏 · 暂未提供完整参考图与提示词</small>
        </div>
      </template>
    </template>
  </dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElIcon, ElMessage } from 'element-plus'
import { ArrowDown, ArrowLeft, ArrowRight, VideoPlay, Close, Collection, Download, Search, Star, StarFilled, TopRight, View } from '@element-plus/icons-vue'
import { collectionLabels, filterMaterials, homeMaterials, type HomeMaterial, type MaterialCollection } from './materialCatalog'
import { loadImportedMaterials } from './importedMaterials'
import './material-library.css'
import CaseProcessViewer from './CaseProcessViewer.vue'
import { canRemixCase, isMilitaryCase, loadCaseProcess, orderHomeCases, type CaseProcess } from './caseProcess'
import { createCaseCanvasCopy } from './caseCanvasCopy'
import { downloadMaterial } from './materialMedia'
import { canvasApi } from '../canvas-integration/api/canvas-api'
import { ensureAuthSession, getCachedUser } from '../../shared/api/auth'
import { workspaceUrl } from '../../shared/lib/workspace-navigation'
import { useRoute, useRouter } from 'vue-router'

const downloading = ref(false)
async function downloadSelected() {
  if (!selected.value || downloading.value) return
  downloading.value = true
  try {
    const url = selected.value.mediaUrl || selected.value.image
    await downloadMaterial(url, `${selected.value.id}.${url.split('.').pop()?.split('?')[0] || 'webp'}`)
  } catch { ElMessage.error('素材下载失败，请稍后重试') }
  finally { downloading.value = false }
}
const router = useRouter(), route = useRoute()
const copying = ref(false), copyProgress = ref(''), copyError = ref('')
let copySession: ReturnType<typeof createCaseCanvasCopy> | undefined
let copyUserId: number | undefined
async function copyToCanvas() {
  if (copying.value || !selected.value || !selectedProcess.value || !canRemix.value) return
  const item = selected.value, process = selectedProcess.value
  copying.value = true; copyError.value = ''
  copyProgress.value = '正在确认登录状态…'
  try {
    const user = getCachedUser() ? await ensureAuthSession({ silent:true }) : null
    if (!user) {
      copying.value = false
      closeDetail()
      await router.push({path:'/login',query:{redirect:`${route.path}?case=${encodeURIComponent(item.id)}#cases`}})
      return
    }
    if (!copySession || copyUserId !== Number(user.id)) {
      copyUserId = Number(user.id)
      copySession = createCaseCanvasCopy(process,item.title,materials.value,{
        userId:copyUserId,currentUserId:() => Number(getCachedUser()?.id || 0),
        createId:() => crypto.randomUUID(),
        fetchFile:async url => { const response = await fetch(url,{signal:AbortSignal.timeout(120000)}); if (!response.ok) throw new Error('参考文件暂时无法读取'); return response.blob() },
        uploadMedia:canvasApi.uploadMedia,saveCanvas:canvasApi.saveCanvas
      })
    }
    const id = await copySession.copy(message => { copyProgress.value = message })
    const failure = undefined
    window.location.assign(workspaceUrl(`/canvas/${encodeURIComponent(id)}`))
    if (failure) throw new Error('画布已创建，但暂时无法打开')
    ElMessage.success('已创建新画布，节点和提示词已复制')
  } catch (cause) {
    if (!getCachedUser()) {
      copying.value = false
      closeDetail()
      await router.push({path:'/login',query:{redirect:`${route.path}?case=${encodeURIComponent(item.id)}#cases`}})
    } else copyError.value = cause instanceof Error ? cause.message : '创建画布失败，请重试'
  } finally { copying.value = false }
}

const detailMode = ref<'preview' | 'process'>('preview')
const imported = ref<HomeMaterial[]>([])
const materials = computed(() => orderHomeCases([...imported.value, ...homeMaterials]))
const loading = ref(false)
const loadError = ref(false)
let disposed = false
const pageSize = 12
const visibleLimit = ref(pageSize)
const librarySection = ref<HTMLElement>()
let libraryObserver: IntersectionObserver | undefined
let catalogRequested = false
let catalogPromise: Promise<void> | undefined
const mediaType = ref('all')
const mediaTypes = computed(() => [
  { id: 'all', label: '全部案例', count: materials.value.length },
  { id: 'image', label: '图片', count: materials.value.filter(item => item.mediaType !== 'video').length },
  { id: 'video', label: '视频', count: materials.value.filter(item => item.mediaType === 'video').length },
])
function loadMaterials(): Promise<void> {
  if (catalogPromise) return catalogPromise
  if (catalogRequested && !loadError.value) return Promise.resolve()
  catalogRequested = true
  loading.value = true
  loadError.value = false
  catalogPromise = (async () => {
    try { const items = await loadImportedMaterials(); if (!disposed) imported.value = items }
    catch { if (!disposed) loadError.value = true }
    finally { catalogPromise = undefined; if (!disposed) { loading.value = false; await nextTick(); updateCategoryScroll() } }
  })()
  return catalogPromise
}
const activeFilter = ref('all')
const query = ref('')
const onlySaved = ref(false)
const categoryStrip = ref<HTMLElement>()
const canScrollBack = ref(false)
const canScrollForward = ref(false)
let categoryObserver: ResizeObserver | undefined
const filters = computed<{ id: string; label: string; collection: MaterialCollection | 'all'; category: string }[]>(() => [
  { id: 'all', label: '全部', collection: 'all', category: '全部' },
  ...Object.entries(collectionLabels).map(([key, label]) => ({ id: key, label, collection: key as MaterialCollection, category: '全部' })),
  { id: 'military', label: '军事专题', collection: 'all', category: '全部' },
  ...[...new Set(materials.value.map(item => item.category))].map(category => ({ id: `category-${category}`, label: category, collection: 'all' as const, category })),
])
const storageKey = 'hidataai.home.material-favorites.v1'
const savedIds = ref<string[]>(readSaved())
const selected = ref<HomeMaterial | null>(null)
const selectedProcess = ref<CaseProcess>()
const processLoading = ref(false), processError = ref(false)
let processRequest: AbortController | undefined
const canRemix = computed(() => canRemixCase(selectedProcess.value))
async function loadSelectedProcess() {
  processRequest?.abort()
  selectedProcess.value = undefined
  processError.value = false
  processLoading.value = false
  const item = selected.value
  if (!item) return
  const request = new AbortController()
  processRequest = request
  processLoading.value = true
  try {
    const data = await loadCaseProcess(item, request.signal)
    if (!request.signal.aborted && selected.value?.id === item.id) selectedProcess.value = data
  } catch {
    if (!request.signal.aborted) processError.value = true
  } finally {
    if (processRequest === request) processLoading.value = false
  }
}
watch(() => selected.value?.id, () => { void loadSelectedProcess() }, { flush: 'sync' })
function showProcess() { if (canRemix.value) detailMode.value = 'process' }
const detailDialog = ref<HTMLDialogElement>()
const visibleMaterials = computed(() => {
  const filter = filters.value.find(item => item.id === activeFilter.value) || filters.value[0]!
  return filterMaterials(materials.value, filter.collection, filter.category, query.value).filter(item => (activeFilter.value !== 'military' || isMilitaryCase(item)) && (!onlySaved.value || isSaved(item)) && (mediaType.value === 'all' || (item.mediaType || 'image') === mediaType.value))
})
const displayedMaterials = computed(() => visibleMaterials.value.slice(0, visibleLimit.value))
watch([activeFilter, query, onlySaved, mediaType], () => { visibleLimit.value = pageSize })
function durationLabel(duration = 0) {
  return `${Math.floor(duration / 60)}:${Math.floor(duration % 60).toString().padStart(2, '0')}`
}
function updateCategoryScroll() {
  const strip = categoryStrip.value
  if (!strip) return
  canScrollBack.value = strip.scrollLeft > 1
  canScrollForward.value = strip.scrollLeft + strip.clientWidth < strip.scrollWidth - 1
}
function scrollCategories(direction: number) {
  const strip = categoryStrip.value
  strip?.scrollBy({ left: direction * strip.clientWidth * .7, behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
}
onMounted(() => {
  libraryObserver = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) {
      libraryObserver?.disconnect()
      void loadMaterials()
    }
  }, { rootMargin: '300px' })
  if (librarySection.value) libraryObserver.observe(librarySection.value)
  categoryObserver = new ResizeObserver(updateCategoryScroll)
  if (categoryStrip.value) categoryObserver.observe(categoryStrip.value)
  updateCategoryScroll()
})

function readSaved(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(storageKey) || '[]')
    return Array.isArray(value) ? [...new Set(value.filter((id): id is string => typeof id === 'string' && /^[a-z0-9-]{1,100}$/.test(id)))] : []
  } catch { return [] }
}
function isSaved(item: HomeMaterial) { return savedIds.value.includes(item.id) }
function toggleSaved(item: HomeMaterial) {
  savedIds.value = isSaved(item) ? savedIds.value.filter(id => id !== item.id) : [...savedIds.value, item.id]
  try { localStorage.setItem(storageKey, JSON.stringify(savedIds.value)) }
  catch { ElMessage.info('当前浏览器无法保存收藏，收藏仅在本次访问中有效。') }
}
function resetFilters() { activeFilter.value = 'all'; query.value = ''; mediaType.value = 'all'; onlySaved.value = false; categoryStrip.value?.scrollTo({ left: 0 }) }
async function openMaterial(item: HomeMaterial) {
  if (copying.value) return
  copySession = undefined; copyUserId = undefined; copyError.value = ''
  detailMode.value = 'preview'
  selected.value = item
  await nextTick()
  if (selected.value && !detailDialog.value?.open) detailDialog.value?.showModal()
}
function closeDetail() { if (!copying.value) detailDialog.value?.close() }
function onDetailCancel(event: Event) { if (copying.value) event.preventDefault() }
function onBackdropClick(event: MouseEvent) {
  if (event.target !== detailDialog.value) return
  const bounds = detailDialog.value.getBoundingClientRect()
  if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) closeDetail()
}
function caseDescription(item: HomeMaterial) {
  return item.sourceIds?.length ? `${item.category}创作案例，探索画面细节与视觉表达。` : item.description
}
onBeforeUnmount(() => { disposed = true; processRequest?.abort(); categoryObserver?.disconnect(); libraryObserver?.disconnect(); closeDetail() })
async function openMaterialById(id: string) {
  await loadMaterials()
  if (disposed) return
  const item = materials.value.find(candidate => candidate.id === id)
  if (item) await openMaterial(item)
}
defineExpose({ openMaterial, openMaterialById })
</script>
