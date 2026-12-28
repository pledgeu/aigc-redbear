<script setup lang="ts">
import SharedMaterialLibrary from './SharedMaterialLibrary.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ElIcon, ElMessage } from 'element-plus'
import { ArrowLeft, ArrowRight, Close, Document, Download, Filter, Folder, Grid, List, MoreFilled, Plus, Search, Sort, Upload, VideoPlay } from '@element-plus/icons-vue'
import { assetLibraryApi, type LibraryAsset, type AssetFolder } from '../../../features/canvas/api/asset-library-api'
import { canvasApi } from '../../../features/canvas/api/canvas-api'
import { getNodeOutputUrl, getNodeCanvasThumbnailUrl, formatMediaFileSize } from '../../../features/canvas/model/media-presentation'
import { inferMaterialFolder, materialFolders } from '../../../features/canvas/model/material-folders'
import { downloadMaterial, fetchMaterialImage, materialLogicalPath } from '../../../features/creator-home/material-media'
import { loadImportedMaterials } from '../../../features/creator-home/imported-materials'
import type { HomeMaterial } from '../../../features/creator-home/material-catalog'
import type { CanvasNode } from '../../../entities/canvas/model/types'
const props = defineProps<{ visible: boolean; nodes: CanvasNode[]; workflowId: string; readOnly: boolean }>()
const emit = defineEmits<{ close: []; manage: []; upload: []; createFolder: []; import: [assets: LibraryAsset[]]; preview: [asset: LibraryAsset]; focus: [node: CanvasNode] }>()
type Entry = { key: string; name: string; kind: string; image: string; folder: string; category: string; author: string; node?: CanvasNode; asset?: LibraryAsset; material?: HomeMaterial }
const tab = ref('project')
const view = ref('list')
const folder = ref('')
const query = ref('')
const kind = ref('image')
const collection = ref('all')
const author = ref('all')
const descending = ref(false)
const filtersOpen = ref(false)
const addOpen = ref(false)
const multi = ref(false)
const selected = ref(new Map<string, Entry>())
const curated = ref<HomeMaterial[]>([])
const personal = ref<LibraryAsset[]>([])
const userFolders = ref<AssetFolder[]>([])
const total = ref(0)
const page = ref(0)
const loading = ref(false)
const error = ref('')
const busy = ref(false)
const limit = ref(36)
const preview = ref<Entry | null>(null)
const previewFailed = ref(false)
const downloading = ref(false)
async function downloadPreview() {
  if (!preview.value?.material || downloading.value) return
  downloading.value = true
  try {
    const url = preview.value.material.mediaUrl || preview.value.image
    await downloadMaterial(url, `${preview.value.name}.${url.split('.').pop()?.split('?')[0] || 'png'}`)
  } catch { ElMessage.error('素材下载失败，请稍后重试') }
  finally { downloading.value = false }
}

let controller: AbortController | undefined
let importController: AbortController | undefined
let disposed = false
let timer: ReturnType<typeof setTimeout> | undefined
const tabs = [{ id: 'project', label: '本项目' }, { id: 'personal', label: '跨项目' }, { id: 'curated', label: '精选图片' }, { id: 'shared', label: '分享素材' }]
const entries = computed<Entry[]>(() => {
  if (tab.value === 'project') return props.nodes.filter(node => !node.data?.hiddenFromCanvas && (node.type === 'image' && getNodeOutputUrl(node))).map(node => ({ key: node.id, name: node.name || '未命名素材', kind: node.type === 'music' ? 'audio' : node.type, image: node.type === 'image' ? getNodeCanvasThumbnailUrl(node) : '', folder: inferMaterialFolder(node.type, node.name, String(node.inputs?.prompt || '')), category: '本项目', author: '', node }))
  if (tab.value === 'personal') return personal.value.filter(asset => asset.kind === 'image').map(asset => ({ key: String(asset.id), name: asset.name, kind: asset.kind, image: asset.kind !== 'audio' ? asset.thumbnail_url || asset.url : '', folder: asset.folder_id ? `custom:${asset.folder_id}` : inferMaterialFolder(asset.kind, asset.name), category: asset.source === 'upload' ? '上传素材' : '生成素材', author: '', asset }))
  return curated.value.filter(material => material.mediaType !== 'video').map(material => ({ key: material.id, name: material.title, kind: material.mediaType || 'image', image: material.image, folder: material.folder || inferMaterialFolder(material.mediaType || 'image', material.title, material.category), category: material.category, author: material.author || '精选', material }))
})
const filtered = computed(() => entries.value.filter(item => (kind.value === 'all' || item.kind === kind.value)
  && (tab.value !== 'curated' || collection.value === 'all' || item.material?.collection === collection.value)
  && (tab.value !== 'curated' || author.value === 'all' || item.author === author.value)
  && query.value.toLowerCase().trim().split(/\s+/).every(term => `${item.name} ${item.category} ${item.folder} ${item.author}`.toLowerCase().includes(term))))
function matchesFolder(entry: Entry, key: string) {
  return key.startsWith('category:') ? entry.category === key.slice(9) : entry.folder === key
}
const folderList = computed(() => {
  const list = tab.value === 'curated'
    ? [...new Set(entries.value.map(item => item.category))].map(name => ({ key: `category:${name}`, name }))
    : [...materialFolders.map(name => ({ key: name, name })), ...(tab.value === 'personal' ? userFolders.value.map(item => ({ key: `custom:${item.id}`, name: item.name })) : [])]
  return list.map(item => ({ ...item, count: filtered.value.filter(entry => matchesFolder(entry, item.key)).length }))
    .filter(item => tab.value !== 'curated' || item.count > 0)
})
const folderTitle = computed(() => folder.value === '*' ? '全部素材' : folderList.value.find(item => item.key === folder.value)?.name || '全部')
const results = computed(() => {
  const items = filtered.value.filter(item => !folder.value || folder.value === '*' || matchesFolder(item, folder.value))
  return descending.value ? [...items].reverse() : items
})
const authors = computed(() => [...new Set(curated.value.map(item => item.author).filter((value): value is string => !!value))])
const folderView = computed(() => !folder.value && !query.value.trim() && (tab.value !== 'curated' || filtered.value.length > 0 || loading.value))
const hasMore = computed(() => tab.value === 'personal' && personal.value.length < total.value)
async function load(reset = true) {
  if (!props.visible || tab.value === 'project' || tab.value === 'shared') return
  controller?.abort(); const request = new AbortController(); controller = request
  const currentTab = tab.value
  loading.value = true; error.value = ''
  if (reset && currentTab === 'personal') { personal.value = []; page.value = 0; total.value = 0 }
  try {
    if (currentTab === 'curated') {
      const items = await loadImportedMaterials()
      if (!disposed && !request.signal.aborted) curated.value = items.filter(item => item.mediaType !== 'video')
    } else {
      const params = new URLSearchParams({ page: String(page.value + 1), page_size: '100', keyword: query.value, kind: kind.value, sort: 'newest' })
      const data = await assetLibraryApi.list(params, request.signal)
      if (disposed || request.signal.aborted) return
      personal.value = reset ? data.records : [...personal.value, ...data.records]; total.value = data.total; page.value++
      if (reset) userFolders.value = (await assetLibraryApi.folders()).folders
    }
  } catch (cause) { if (!disposed && !request.signal.aborted) error.value = cause instanceof Error ? cause.message : '素材加载失败，请重试' }
  finally { if (!disposed && controller === request) loading.value = false }
}
function changeTab(id: string) { tab.value = id; folder.value = ''; selected.value.clear(); query.value = ''; kind.value = 'image'; collection.value = 'all'; author.value = 'all'; multi.value = false; preview.value = null; limit.value = 36; void load() }
function openFolder(key: string) { folder.value = key; limit.value = 36; selected.value.clear() }
function toggle(entry: Entry) {
  if (selected.value.has(entry.key)) selected.value.delete(entry.key)
  else if (selected.value.size < 20) selected.value.set(entry.key, entry)
  else ElMessage.info('每次最多选择 20 个素材')
}
function open(entry: Entry, event: MouseEvent) {
  if (multi.value || event.metaKey || event.ctrlKey) { multi.value = true; toggle(entry); return }
  if (entry.node) { emit('focus', entry.node); return }
  if (entry.asset) { emit('preview', entry.asset); return }
  previewFailed.value = false; preview.value = entry
}
async function add(items: Entry[]) {
  items = items.filter(item => item.kind === 'image')
  if (busy.value || props.readOnly || !items.length) return
  const request = new AbortController(); importController = request
  busy.value = true; const assets: LibraryAsset[] = []
  try {
    for (const entry of items) {
      if (entry.asset) assets.push(entry.asset)
      else if (entry.material) {
        const material = entry.material
        const sourceUrl = material.mediaUrl || material.image
        let blob: Blob
        try {
          blob = await fetchMaterialImage(sourceUrl, AbortSignal.any([request.signal, AbortSignal.timeout(60000)]))
        } catch (cause) {
          throw new Error(`无法读取「${material.title}」：${cause instanceof Error ? cause.message : '素材读取失败，请稍后重试'}`)
        }
        const extension = materialLogicalPath(sourceUrl)?.split('.').pop() || 'png'
        const uploaded = await canvasApi.uploadMedia(new File([blob], `${material.title}.${extension}`, { type: blob.type }), { workflowId: props.workflowId, signal: request.signal })
          .catch(() => { throw new Error(`「${material.title}」上传失败，请稍后重试`) })
        if (disposed || request.signal.aborted) return
        assets.push({ id: uploaded.file_id || Date.now(), kind: material.mediaType || 'image', name: material.title, url: uploaded.url, thumbnail_url: uploaded.url, source: 'upload', folder_id: '', favorite: false, width: material.width, height: material.height, size: material.size })
      } else if (entry.node) emit('focus', entry.node)
      selected.value.delete(entry.key)
    }
    preview.value = null; multi.value = false
  } catch (cause) { if (!disposed && !request.signal.aborted) ElMessage.error(cause instanceof Error ? cause.message : '素材添加失败，请重试') }
  finally { busy.value = false; if (assets.length && !disposed && !request.signal.aborted) emit('import', assets) }
}
function escape() { if (preview.value) preview.value = null; else if (multi.value) { multi.value = false; selected.value.clear() } else emit('close') }
watch(() => props.visible, visible => { if (visible) { addOpen.value = false; void load() } else { controller?.abort(); importController?.abort(); preview.value = null } }, { immediate: true })
watch([query, kind], () => { limit.value = 36; clearTimeout(timer); if (tab.value === 'personal') timer = setTimeout(() => { void load() }, 250) })
watch([collection, author], () => { limit.value = 36; folder.value = ''; selected.value.clear() })
onBeforeUnmount(() => { disposed = true; controller?.abort(); importController?.abort(); clearTimeout(timer) })
</script>

<template>
  <section v-show="visible" class="material-browser" aria-label="素材库面板" @pointerdown.stop @mousedown.stop @keydown.stop @keydown.esc.prevent="escape">
    <header class="mb-header"><strong>素材库</strong><span class="mb-help" title="整理当前画布、跨项目图片和精选图片，可预览并添加到画布">?</span><div class="mb-views"><button :class="{ active: view === 'grid' }" aria-label="网格视图" :aria-pressed="view === 'grid'" @click="view = 'grid'"><el-icon><Grid /></el-icon></button><button :class="{ active: view === 'list' }" aria-label="列表视图" :aria-pressed="view === 'list'" @click="view = 'list'"><el-icon><List /></el-icon></button></div><button aria-label="关闭素材库" @click="emit('close')"><el-icon><Close /></el-icon></button></header>
    <nav class="mb-tabs" aria-label="素材范围"><button v-for="item in tabs" :key="item.id" :class="{ active: tab === item.id }" :aria-pressed="tab === item.id" @click="changeTab(item.id)">{{ item.label }}</button></nav>
    <SharedMaterialLibrary v-if="visible && tab === 'shared'" />
    <template v-if="tab !== 'shared'">
    <div class="mb-search-row"><label><el-icon><Search /></el-icon><input v-model="query" placeholder="搜索素材" aria-label="搜索素材库" type="search"></label><button :class="{ active: filtersOpen }" aria-label="筛选素材" :aria-expanded="filtersOpen" @click="filtersOpen = !filtersOpen"><el-icon><Filter /></el-icon></button><button v-if="!readOnly" aria-label="添加素材" :aria-expanded="addOpen" @click="addOpen = !addOpen"><el-icon><Plus /></el-icon></button></div>
    <div v-if="addOpen" class="mb-add-menu"><button @click="addOpen = false; emit('upload')"><el-icon><Upload /></el-icon>上传素材</button><button @click="addOpen = false; emit('createFolder')"><el-icon><Folder /></el-icon>新建文件夹</button><button @click="addOpen = false; emit('manage')">管理我的素材 <el-icon><ArrowRight /></el-icon></button></div>
    <div v-if="filtersOpen" class="mb-filters"><select v-model="kind" aria-label="筛选素材类型"><option value="image">图片素材</option></select><template v-if="tab === 'curated'"><select v-model="collection" aria-label="筛选素材板块"><option value="all">全部板块</option><option value="canvas">画布素材</option><option value="video">影视参考图</option></select><select v-model="author" aria-label="筛选素材作者"><option value="all">全部作者</option><option v-for="name in authors" :key="name">{{ name }}</option></select></template></div>
    <div class="mb-location"><button v-if="folder" aria-label="返回素材文件夹" @click="openFolder('')"><el-icon><ArrowLeft /></el-icon></button><strong>{{ folderTitle }}</strong><span v-if="!folderView">{{ results.length }} 项</span><button v-if="folderView" class="mb-show-all" @click="openFolder('*')">查看全部</button><button :aria-label="descending ? '恢复默认排序' : '反向排序'" :aria-pressed="descending" @click="descending = !descending"><el-icon><Sort /></el-icon></button></div>
    <div class="mb-scroll">
      <p v-if="error" class="mb-feedback" role="alert">{{ error }}<button @click="load()">重试</button></p>
      <p v-if="loading && !entries.length" class="mb-feedback" role="status">正在整理素材…</p>
      <div v-if="folderView" class="mb-folders" :class="{ 'is-grid': view === 'grid' }"><button v-for="item in folderList" :key="item.key" @click="openFolder(item.key)"><svg viewBox="0 0 48 40" aria-hidden="true"><path d="M3 8a5 5 0 0 1 5-5h11l5 6h16a5 5 0 0 1 5 5v20H3Z" fill="#686868"/><rect x="3" y="14" width="42" height="24" rx="5" fill="#858585"/></svg><span>{{ item.name }}</span><small>{{ item.count || '—' }}</small><el-icon><ArrowRight /></el-icon></button></div>
      <template v-else>
        <div v-if="!results.length && !loading" class="mb-empty"><el-icon><Folder /></el-icon><strong>这里还没有素材</strong><p>{{ query ? '试试其他关键词，或调整筛选条件。' : tab === 'project' ? '当前画布的素材会自动整理到这里。' : '切换文件夹，或浏览精选素材。' }}</p><button v-if="tab !== 'curated'" @click="changeTab('curated')">浏览精选素材</button></div>
        <div class="mb-items" :class="{ 'is-grid': view === 'grid' }"><article v-for="entry in results.slice(0, limit)" :key="entry.key" :class="{ selected: selected.has(entry.key) }"><button class="mb-item-open" :aria-label="`查看 ${entry.name}`" @click="open(entry, $event)"><span class="mb-thumbnail"><img v-if="entry.image" :src="entry.image" :alt="entry.name" loading="lazy"><el-icon v-else><VideoPlay v-if="entry.kind === 'video'" /><Document v-else /></el-icon><span v-if="entry.kind === 'video'" class="mb-video"><el-icon><VideoPlay /></el-icon></span></span><span class="mb-item-info"><strong>{{ entry.name }}</strong><small>{{ entry.category }}<template v-if="entry.author"> · {{ entry.author }}</template></small></span></button><input v-if="multi" type="checkbox" :aria-label="`选择 ${entry.name}`" :checked="selected.has(entry.key)" @change="toggle(entry)"><button v-else-if="!readOnly" class="mb-item-add" :disabled="busy" :aria-label="entry.node ? `定位 ${entry.name}` : `添加 ${entry.name} 到画布`" @click="add([entry])"><el-icon><Plus /></el-icon></button></article></div>
        <button v-if="results.length > limit" class="mb-more" @click="limit += 36">显示更多 · {{ Math.min(limit, results.length) }} / {{ results.length }}</button>
      </template>
      <button v-if="hasMore" class="mb-more" :disabled="loading" @click="load(false)">{{ loading ? '正在加载…' : `加载更多跨项目素材（${personal.length}/${total}）` }}</button>
      <p v-if="tab === 'personal' && entries.length" class="mb-personal-note">仅展示当前账号的图片 · 文件夹计数基于已加载内容</p>
    </div>
    <footer class="mb-footer"><template v-if="multi"><span>已选 {{ selected.size }} 项</span><button v-if="!readOnly" :disabled="busy || !selected.size" @click="add([...selected.values()])">{{ busy ? '正在添加…' : tab === 'project' ? '定位所选' : '添加到画布' }}</button><button @click="multi = false; selected.clear()">退出多选</button></template><template v-else><button @click="multi = true"><kbd>⌘</kbd> 进入多选模式</button><span><kbd>Esc</kbd> 关闭</span><button class="mb-manage" aria-label="管理我的素材" @click="emit('manage')"><el-icon><MoreFilled /></el-icon></button></template></footer>
    </template>
    <div v-if="busy" class="mb-busy" role="status">正在将素材添加到你的项目…</div>
    <div v-if="preview?.material" class="mb-preview" role="dialog" aria-modal="true" :aria-label="preview.name"><header><strong>{{ preview.category }}</strong><button aria-label="关闭精选素材预览" @click="preview = null"><el-icon><Close /></el-icon></button></header><div class="mb-preview-media"><p v-if="previewFailed">原文件加载失败，请稍后重试</p><video v-else-if="preview.kind === 'video'" :src="preview.material.mediaUrl" controls playsinline :poster="preview.image" @error="previewFailed = true"></video><img v-else :src="preview.material.mediaUrl || preview.image" :alt="preview.name" @error="previewFailed = true"></div><h3>{{ preview.name }}</h3><p>{{ preview.author }} · {{ preview.material.width }} × {{ preview.material.height }}<template v-if="preview.material.size"> · {{ formatMediaFileSize(preview.material.size) }}</template></p><div class="mb-preview-actions"><button v-if="!readOnly" :disabled="busy || previewFailed" @click="add([preview])">{{ busy ? '正在添加…' : '添加到画布' }}</button><a @click.prevent="downloadPreview" :href="preview.material.mediaUrl || preview.image" :download="preview.name"><el-icon><Download /></el-icon>下载原文件</a></div></div>
  </section>
</template>
<style scoped src="./canvas-material-browser.css"></style>
