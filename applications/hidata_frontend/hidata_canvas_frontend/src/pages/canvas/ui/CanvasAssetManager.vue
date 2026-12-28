<script setup lang="ts">
import CanvasMaterialBrowser from './CanvasMaterialBrowser.vue'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { assetLibraryApi, type AssetAction, type AssetFolder, type LibraryAsset } from '../../../features/canvas/api/asset-library-api'
import { canvasApi } from '../../../features/canvas/api/canvas-api'
import { validateAssetFile, createAssetUploadQueue, type AssetUploadTask } from '../../../features/canvas/model/asset-upload-queue'
import { formatMediaFileSize, getNodeOutputUrl, getNodeCanvasThumbnailUrl } from '../../../features/canvas/model/media-presentation'
import type { CanvasNode } from '../../../entities/canvas/model/types'

const props = defineProps<{ visible: boolean; nodes: CanvasNode[]; workflowId: string; readOnly: boolean }>()
const emit = defineEmits<{
  ready: []
  close: []
  import: [assets: LibraryAsset[]]
  preview: [asset: LibraryAsset]
  focus: [node: CanvasNode]
}>()
const manageMode = ref(false)
const tab = ref<'assets' | 'nodes'>('assets')
const scope = ref('all')
const query = ref('')
const kind = ref('image')
const source = ref('all')
const sort = ref('newest')
const view = ref<'grid' | 'list'>('grid')
const folders = ref<AssetFolder[]>([])
const records = ref<LibraryAsset[]>([])
const selected = ref(new Map<number, LibraryAsset>())
const total = ref(0)
const page = ref(0)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const folderError = ref('')
const input = ref<HTMLInputElement>()
const dragDepth = ref(0)
const showQueue = ref(true)
const tasks = reactive<AssetUploadTask[]>([])
const moveFolder = ref('')
let request: AbortController | undefined
let queryTimer: ReturnType<typeof setTimeout> | undefined
let refreshAfterLoad = false
let disposed = false
const folderId = computed(() => scope.value.startsWith('folder:') ? scope.value.slice(7) : '')
const scopeTitle = computed(() => folders.value.find(item => item.id === folderId.value)?.name || ({ all: '全部资产', favorite: '我的收藏', unfiled: '未分类', trash: '回收站' }[scope.value] || '全部资产'))
const completed = computed(() => tasks.filter(item => item.status === 'succeeded').length)
const failures = computed(() => tasks.filter(item => item.status === 'failed').length)
const uploading = computed(() => tasks.some(item => item.status === 'queued' || item.status === 'uploading'))
const allSelected = computed(() => records.value.length > 0 && records.value.every(item => selected.value.has(item.id)))
const filteredNodes = computed(() => props.nodes.filter(node => {
  const nodeKind = node.type === 'music' ? 'audio' : node.type
  return nodeKind === 'image' && `${node.name} ${node.inputs?.prompt || ''}`.toLowerCase().includes(query.value.trim().toLowerCase())
}))
const kindName = (value: string) => ({ image: '图片', video: '视频', audio: '音频', music: '音频', text: '文本' }[value] || '节点')
const stateName = (value: string) => ({ queued: '等待上传', uploading: '上传中…', succeeded: '已上传', failed: '上传失败', cancelled: '已取消' }[value] || value)

async function load(reset = true) {
  if (!reset && (loading.value || records.value.length >= total.value)) return
  request?.abort()
  const controller = new AbortController()
  request = controller
  const timeout = setTimeout(() => controller.abort(), 35_000)
  loading.value = true
  error.value = ''
  if (reset) { page.value = 0; records.value = []; total.value = 0 }
  const nextPage = page.value + 1
  const params = new URLSearchParams({ kind: kind.value, keyword: query.value, source: source.value, sort: sort.value, page: String(nextPage), page_size: '48', archived: String(scope.value === 'trash') })
  if (folderId.value || scope.value === 'unfiled') params.set('folder_id', folderId.value)
  if (scope.value === 'favorite') params.set('favorite', 'true')
  try {
    const data = await assetLibraryApi.list(params, controller.signal)
    if (request !== controller || disposed) return
    const images = data.records.filter(item => item.kind === 'image')
    records.value = reset ? images : [...records.value, ...images]
    page.value = nextPage
    total.value = data.total
  } catch (cause) {
    if (request === controller && !disposed) error.value = controller.signal.aborted ? '资产加载超时，请重试' : (cause as Error).message
  } finally {
    clearTimeout(timeout)
    if (request === controller) {
      loading.value = false
      if (refreshAfterLoad && !disposed) { refreshAfterLoad = false; void load() }
    }
  }
}
async function loadFolders() {
  folderError.value = ''
  try { folders.value = (await assetLibraryApi.folders()).folders }
  catch (cause) { folderError.value = (cause as Error).message }
}
const queue = createAssetUploadQueue({
  tasks,
  upload: async (file, destination, signal) => {
    await canvasApi.uploadMedia(file, { workflowId: props.workflowId, folderId: destination, signal })
  },
  onIdle: () => {
    if (loading.value) refreshAfterLoad = true
    else void load()
  }
})
function enqueueFiles(files: File[]) {
  manageMode.value = true
  if (props.readOnly || !files.length) return
  tab.value = 'assets'
  showQueue.value = true
  const images = files.filter(file => { try { return validateAssetFile(file).kind === 'image' } catch { return /\.(png|jpe?g|webp|gif)$/i.test(file.name) } })
  if (images.length !== files.length) ElMessage.info('素材库仅支持图片，视频和音频请从画布上传入口添加')
  queue.add(images, folderId.value)
}
function chooseFiles() { if (!props.readOnly) input.value?.click() }
function onFiles(event: Event) {
  const target = event.target as HTMLInputElement
  enqueueFiles(Array.from(target.files || []))
  target.value = ''
}
function dropFiles(event: DragEvent) {
  dragDepth.value = 0
  enqueueFiles(Array.from(event.dataTransfer?.files || []))
}
function toggle(asset: LibraryAsset) {
  if (selected.value.has(asset.id)) selected.value.delete(asset.id)
  else if (selected.value.size < 100) selected.value.set(asset.id, asset)
  else ElMessage.info('每次最多选择 100 个资产')
}
function selectPage() {
  if (allSelected.value) records.value.forEach(item => selected.value.delete(item.id))
  else for (const item of records.value) { if (selected.value.size < 100) selected.value.set(item.id, item) }
}
async function createFolder() {
  if (props.readOnly) return
  manageMode.value = true
  try {
    const { value } = await ElMessageBox.prompt('为资产创建一个文件夹', '新建文件夹', { inputPlaceholder: '如：角色、场景、产品素材', inputValidator: value => Boolean(value?.trim()) && value.trim().length <= 80 || '请输入 1–80 字的名称', confirmButtonText: '创建', cancelButtonText: '取消' })
    const folder = await assetLibraryApi.createFolder(value.trim())
    folders.value.push(folder)
    scope.value = `folder:${folder.id}`
  } catch (cause) { if (cause instanceof Error) ElMessage.error(cause.message) }
}
async function update(action: AssetAction, assets = [...selected.value.values()]) {
  if (props.readOnly || busy.value || !assets.length) return
  try {
    let name = ''
    if (action === 'rename') {
      const answer = await ElMessageBox.prompt('修改资产显示名称', '重命名', { inputValue: assets[0]!.name, inputValidator: value => Boolean(value?.trim()) && value.trim().length <= 200 || '请输入 1–200 字的名称', confirmButtonText: '保存', cancelButtonText: '取消' })
      name = answer.value.trim()
    }
    if (action === 'archive') await ElMessageBox.confirm(`将 ${assets.length} 个资产移入回收站？可随时恢复，已有画布仍可使用这些素材。`, '移入回收站', { confirmButtonText: '移入回收站', cancelButtonText: '取消', type: 'warning' })
    busy.value = true
    await assetLibraryApi.update(assets.map(item => item.id), action, action === 'rename' ? { name } : action === 'move' ? { folder_id: moveFolder.value } : {})
    selected.value.clear()
    await load()
  } catch (cause) { if (cause instanceof Error) ElMessage.error(cause.message) }
  finally { busy.value = false }
}
function importAssets(assets: LibraryAsset[]) {
  if (props.readOnly || !assets.length || scope.value === 'trash') return false
  emit('import', assets.filter(asset => asset.kind === 'image'))
  return true
}
function importSelected() {
  if (!importAssets([...selected.value.values()])) return
  selected.value.clear()
}
function refresh() { selected.value.clear(); void load(); void loadFolders() }
function thumbnailError(event: Event) { (event.target as HTMLImageElement).style.display = 'none' }
watch(() => props.visible, visible => { if (visible) { manageMode.value = false } })
watch(manageMode, value => { if (value && props.visible) refresh() })
watch([scope, kind, source, sort], () => { selected.value.clear(); if (props.visible) void load() })
watch(query, () => {
  clearTimeout(queryTimer)
  queryTimer = setTimeout(() => { selected.value.clear(); if (props.visible) void load() }, 300)
})
onMounted(() => {
  emit('ready')
  if (props.visible && manageMode.value) refresh()
})
onBeforeUnmount(() => { disposed = true; request?.abort(); queue.dispose(); clearTimeout(queryTimer) })
defineExpose({ enqueueFiles, chooseFiles })
</script>

<template>
  <CanvasMaterialBrowser v-if="!manageMode" :visible="visible" :nodes="nodes" :workflow-id="workflowId" :read-only="readOnly" @close="emit('close')" @manage="manageMode = true" @upload="chooseFiles" @create-folder="createFolder" @import="emit('import', $event)" @preview="emit('preview', $event)" @focus="emit('focus', $event)" />
  <section v-show="visible && manageMode" class="canvas-asset-manager" aria-label="资产管理" @pointerdown.stop @mousedown.stop @keydown.stop @keydown.esc="emit('close')"
    @dragenter.prevent="dragDepth++" @dragover.prevent @dragleave.prevent="dragDepth = Math.max(0, dragDepth - 1)" @drop.prevent.stop="dropFiles">
    <header class="cam-header">
      <div><button aria-label="返回素材库" @click="manageMode = false">←</button><strong>资产管理</strong><small>你的创作素材工作台</small></div>
      <button type="button" aria-label="收起资产管理" @click="emit('close')">×</button>
    </header>
    <nav class="cam-tabs" aria-label="资产视图">
      <button :class="{ active: tab === 'assets' }" @click="tab = 'assets'">个人资产</button>
      <button :class="{ active: tab === 'nodes' }" @click="tab = 'nodes'">画布节点 <span>{{ filteredNodes.length }}</span></button>
      <span class="cam-spacer"></span>
      <button :disabled="loading" @click="refresh">刷新</button>
      <button v-if="!readOnly" class="cam-primary" @click="chooseFiles">＋ 批量上传</button>
    </nav>
    <div class="cam-body">
      <aside v-if="tab === 'assets'" class="cam-folders">
        <button v-for="item in [{ id: 'all', name: '全部资产', icon: '▦' }, { id: 'favorite', name: '我的收藏', icon: '☆' }, { id: 'unfiled', name: '未分类', icon: '□' }]" :key="item.id" :class="{ active: scope === item.id }" @click="scope = item.id"><span>{{ item.icon }}</span>{{ item.name }}</button>
        <div class="cam-folder-heading"><small>文件夹</small><button v-if="!readOnly" aria-label="新建文件夹" @click="createFolder">＋</button></div>
        <p v-if="folderError" class="cam-error">{{ folderError }} <button @click="loadFolders">重试</button></p>
        <button v-for="folder in folders" :key="folder.id" :title="folder.name" :class="{ active: folderId === folder.id }" @click="scope = `folder:${folder.id}`"><span>▱</span>{{ folder.name }}</button>
        <small v-if="!folders.length && !folderError" class="cam-folder-hint">按角色、场景或项目整理素材</small>
        <button class="cam-trash" :class="{ active: scope === 'trash' }" @click="scope = 'trash'">♲ 回收站</button>
      </aside>
      <main class="cam-main">
        <div class="cam-title"><h3>{{ tab === 'nodes' ? '画布节点' : scopeTitle }}</h3><span>{{ tab === 'nodes' ? filteredNodes.length : total }} 项</span></div>
        <div class="cam-filters">
          <input v-model="query" type="search" :placeholder="tab === 'nodes' ? '搜索节点名称或提示词' : '搜索全部资产名称'" aria-label="搜索资产或节点" maxlength="200" data-review-browse>
          <span class="cam-image-label">图片素材</span>
          <select v-if="tab === 'assets'" v-model="source" aria-label="资产来源" data-review-browse><option value="all">全部来源</option><option value="upload">已上传</option><option value="generated">已生成</option></select>
          <select v-if="tab === 'assets'" v-model="sort" aria-label="资产排序" data-review-browse><option value="newest">最新优先</option><option value="oldest">最早优先</option><option value="name">按名称</option></select>
          <button :aria-label="view === 'grid' ? '切换列表视图' : '切换网格视图'" @click="view = view === 'grid' ? 'list' : 'grid'">{{ view === 'grid' ? '☷' : '▦' }}</button>
        </div>
        <div v-if="tab === 'assets' && !readOnly && scope !== 'trash'" class="cam-dropzone" @click="chooseFiles" @keydown.enter="chooseFiles" role="button" tabindex="0" aria-label="选择多个素材上传">
          <b>↑</b><span>拖放文件到这里，或<span class="cam-link">选择多个素材</span><small>图片 ≤ 20 MB · JPG / PNG / WebP / GIF</small></span>
        </div>
        <p v-if="scope === 'trash' && tab === 'assets'" class="cam-notice">移入回收站的资产可随时恢复，已有画布引用保持可用。</p>
        <div v-if="tab === 'assets' && records.length && !readOnly" class="cam-selection">
          <label><input type="checkbox" :checked="allSelected" @change="selectPage">选择本页</label>
          <span>已选 {{ selected.size }} 项</span><button v-if="selected.size" @click="selected.clear()">取消选择</button>
        </div>
        <div class="cam-content">
          <template v-if="tab === 'assets'">
            <div v-if="loading && !records.length" class="cam-empty" role="status">正在加载资产…</div>
            <div v-else-if="error && !records.length" class="cam-empty"><p>{{ error }}</p><button @click="load()">重新加载</button></div>
            <div v-else-if="!records.length" class="cam-empty"><b>▱</b><strong>{{ scope === 'trash' ? '回收站为空' : query || source !== 'all' ? '没有匹配的资产' : '还没有素材' }}</strong><span>{{ scope === 'trash' ? '移除的资产会显示在这里' : '上传素材，或调整搜索和筛选条件' }}</span><button v-if="!readOnly && scope !== 'trash'" @click="chooseFiles">上传素材</button></div>
            <div v-else class="cam-grid" :class="{ 'is-list': view === 'list' }">
              <article v-for="asset in records" :key="asset.id" :class="{ selected: selected.has(asset.id) }">
                <button class="cam-thumb" :aria-label="`预览 ${asset.name}`" @click="emit('preview', asset)">
                  <span class="cam-media-placeholder">{{ asset.kind === 'audio' ? '♫' : asset.kind === 'video' ? '▷' : '▧' }}</span>
                  <img v-if="asset.kind !== 'audio'" :src="asset.thumbnail_url || asset.url" :alt="asset.name" loading="lazy" @error="thumbnailError">
                  <small>{{ kindName(asset.kind) }}</small>
                </button>
                <input v-if="!readOnly" class="cam-checkbox" type="checkbox" :aria-label="`选择 ${asset.name}`" :checked="selected.has(asset.id)" @change="toggle(asset)">
                <button v-if="!readOnly && scope !== 'trash'" class="cam-star" :class="{ starred: asset.favorite }" :aria-label="`${asset.favorite ? '取消收藏' : '收藏'} ${asset.name}`" :disabled="busy" @click="update(asset.favorite ? 'unfavorite' : 'favorite', [asset])">{{ asset.favorite ? '★' : '☆' }}</button>
                <div class="cam-info"><strong :title="asset.name">{{ asset.name }}</strong><small>{{ asset.source === 'upload' ? '已上传' : '已生成' }} · {{ asset.size ? formatMediaFileSize(asset.size) : kindName(asset.kind) }}</small></div>
                <div v-if="!readOnly && scope !== 'trash'" class="cam-card-actions">
                  <button class="cam-add" :aria-label="`添加 ${asset.name} 到画布`" :disabled="busy" @click="importAssets([asset])">添加到画布</button>
                  <button class="cam-rename" :aria-label="`重命名 ${asset.name}`" :disabled="busy" @click="update('rename', [asset])">重命名</button>
                </div>
              </article>
            </div>
            <div v-if="records.length < total" class="cam-loadmore"><p v-if="error">{{ error }}</p><button :disabled="loading" @click="load(false)">{{ loading ? '正在加载…' : '加载更多' }}</button></div>
          </template>
          <template v-else>
            <div v-if="!filteredNodes.length" class="cam-empty">没有匹配的画布节点</div>
            <div class="cam-grid cam-nodes" :class="{ 'is-list': view === 'list' }">
              <article v-for="node in filteredNodes" :key="node.id">
                <button class="cam-thumb" :aria-label="`定位到节点 ${node.name}`" @click="emit('focus', node)"><span class="cam-media-placeholder">{{ node.type === 'music' ? '♫' : node.type === 'video' ? '▷' : '▧' }}</span><img v-if="node.type === 'image' && getNodeOutputUrl(node)" :src="getNodeCanvasThumbnailUrl(node)" :alt="node.name" loading="lazy" @error="thumbnailError"><small>{{ kindName(node.type) }}</small></button>
                <div class="cam-info"><strong>{{ node.name }}</strong><button @click="emit('focus', node)">定位到画布 ↗</button></div>
              </article>
            </div>
          </template>
        </div>
        <footer v-if="selected.size && tab === 'assets' && !readOnly" class="cam-batch">
          <template v-if="scope !== 'trash'">
            <button class="cam-primary" :disabled="busy" @click="importSelected">添加到画布 ({{ selected.size }})</button>
            <select v-model="moveFolder" aria-label="批量移动目标文件夹"><option value="">未分类</option><option v-for="folder in folders" :key="folder.id" :value="folder.id">{{ folder.name }}</option></select>
            <button :disabled="busy" @click="update('move')">移动</button><button :disabled="busy" @click="update('favorite')">收藏</button><button class="cam-danger" :disabled="busy" @click="update('archive')">移入回收站</button>
          </template>
          <button v-else class="cam-primary" :disabled="busy" @click="update('restore')">恢复所选资产</button>
        </footer>
      </main>
    </div>
    <section v-if="tasks.length" class="cam-queue" aria-label="上传队列">
      <header><button @click="showQueue = !showQueue">{{ showQueue ? '⌄' : '⌃' }} 上传队列</button><span role="status" aria-live="polite">{{ completed }}/{{ tasks.length }} 已上传<span v-if="failures"> · {{ failures }} 项失败</span></span><span class="cam-spacer"></span><button v-if="failures" @click="queue.retry()">重试失败</button><button v-if="uploading" @click="queue.cancelPending()">取消等待项</button><button v-if="!uploading" @click="tasks.splice(0)">清空记录</button></header>
      <progress :value="tasks.filter(item => !['queued', 'uploading'].includes(item.status)).length" :max="tasks.length" aria-label="上传队列完成进度"></progress>
      <ul v-show="showQueue"><li v-for="task in tasks" :key="task.id"><span class="cam-task-name" :title="task.name">{{ task.name }}</span><small>{{ formatMediaFileSize(task.size) }}</small><span :class="{ 'cam-error': task.status === 'failed' }" :title="task.error">{{ task.status === 'failed' ? task.error : stateName(task.status) }}</span><button v-if="task.status === 'failed'" @click="queue.retry(task.id)">重试</button></li></ul>
      <small v-if="uploading" class="cam-queue-hint">可收起面板继续创作；离开画布会中断尚未完成的上传。</small>
    </section>
    <div v-if="dragDepth > 0 && !readOnly" class="cam-drag-overlay"><b>释放文件，批量上传到「{{ folderId ? scopeTitle : '未分类' }}」</b></div>
    <input ref="input" hidden type="file" accept=".jpg,.jpeg,.png,.webp,.gif" multiple @change="onFiles">
  </section>
</template>

<style scoped>
.canvas-asset-manager {
  position:fixed;
  z-index:125;
  left:24px;
  top:82px;
  bottom:88px;
  width:min(960px,calc(100vw - 48px));
  display:flex;
  flex-direction:column;
  background:#181a20;
  color:#e8eaf0;
  border:1px solid #363943;
  border-radius:16px;
  box-shadow:0 24px 80px #0008;
  font-family:inherit;
  font-size:13px;
  line-height:1.5;
  overflow:hidden;
  color-scheme:dark
}

.canvas-asset-manager * {
  box-sizing:border-box
}
.canvas-asset-manager button,.canvas-asset-manager input,.canvas-asset-manager select {
  font:inherit
}
.canvas-asset-manager button {
  border:1px solid transparent;
  background:transparent;
  color:inherit;
  border-radius:7px;
  padding:6px 9px;
  cursor:pointer
}
.canvas-asset-manager button:hover {
  background:#ffffff0e
}
.canvas-asset-manager button:focus-visible,.canvas-asset-manager input:focus-visible,.canvas-asset-manager select:focus-visible {
  outline:2px solid #89dcce;
  outline-offset:2px
}
.canvas-asset-manager button:disabled {
  opacity:.4;
  cursor:not-allowed
}
.cam-header,.cam-header>div,.cam-tabs,.cam-queue header,.cam-title,.cam-selection,.cam-batch {
  display:flex;
  align-items:center;
  gap:10px
}
.cam-header {
  justify-content:space-between;
  padding:16px 20px;
  border-bottom:1px solid #30333b
}
.cam-header strong {
  font-size:16px
}
.cam-header small {
  color:#9398a6
}
.cam-header>button {
  font-size:23px;
  padding:0 8px
}
.cam-tabs {
  padding:10px 16px;
  border-bottom:1px solid #30333b
}
.cam-tabs .active,.cam-folders .active {
  color:#a6e9db;
  background:#80d8c815
}
.cam-tabs span:not(.cam-spacer) {
  color:#9398a6;
  margin-left:6px
}
.cam-spacer {
  flex:1
}
.canvas-asset-manager .cam-primary {
  background:#a1e5d7;
  color:#152c29;
  font-weight:600;
  white-space:nowrap
}
.cam-body {
  display:flex;
  flex:1;
  min-height:0
}
.cam-folders {
  flex:0 0 166px;
  border-right:1px solid #30333b;
  padding:16px 10px;
  overflow:auto;
  display:flex;
  flex-direction:column;
  gap:4px
}
.cam-folders>button {
  text-align:left;
  overflow:hidden;
  text-overflow:ellipsis;
  white-space:nowrap;
  flex-shrink:0
}
.cam-folders>button span {
  display:inline-block;
  width:24px;
  color:#a0a6b3
}
.cam-folder-heading {
  display:flex;
  align-items:center;
  justify-content:space-between;
  color:#969cab;
  margin:20px 6px 5px
}
.cam-folder-hint {
  color:#6f7788;
  padding:10px
}
.cam-folders .cam-trash {
  margin-top:auto;
  padding-top:12px
}
.cam-main {
  min-width:0;
  flex:1;
  display:flex;
  flex-direction:column;
  padding:16px 18px 0
}
.cam-title {
  margin-bottom:12px
}
.cam-title h3 {
  font-size:15px;
  margin:0
}
.cam-title span {
  color:#9299a9;
  font-size:12px
}
.cam-filters {
  display:flex;
  gap:6px;
  flex-wrap:wrap;
  margin-bottom:12px
}
.cam-filters input,.cam-filters select,.cam-batch select {
  color:inherit;
  background:#242730;
  border:1px solid #363a45;
  border-radius:7px;
  padding:7px;
  min-width:0
}
.cam-filters input {
  flex:1;
  min-width:150px
}
.cam-filters select {
  max-width:100px;
  font-size:12px
}
.cam-dropzone {
  border:1px dashed #4f6865;
  background:#8cdec908;
  border-radius:10px;
  display:flex;
  gap:14px;
  align-items:center;
  justify-content:center;
  padding:14px;
  cursor:pointer;
  margin-bottom:12px
}
.cam-dropzone>b {
  font-size:26px;
  color:#9de2d4
}
.cam-dropzone small {
  display:block;
  color:#8791a1;
  font-size:11px;
  margin-top:3px
}
.cam-link {
  color:#a6e9db;
  margin-left:4px
}
.cam-selection {
  font-size:12px;
  color:#a0a6b3;
  margin-bottom:8px;
  min-height:27px
}
.cam-selection label {
  display:flex;
  align-items:center;
  gap:5px
}
.cam-selection input,.cam-checkbox {
  accent-color:#91dece
}
.cam-content {
  flex:1;
  overflow:auto;
  min-height:80px;
  padding-bottom:16px
}
.cam-grid {
  display:grid;
  grid-template-columns:repeat(4,minmax(0,1fr));
  gap:12px
}
.cam-grid article {
  border:1px solid #333743;
  background:#20232b;
  border-radius:10px;
  position:relative;
  overflow:hidden
}
.cam-grid article.selected {
  border-color:#96e3d3;
  box-shadow:0 0 0 1px #96e3d3
}
.canvas-asset-manager .cam-thumb {
  display:block;
  position:relative;
  width:100%;
  aspect-ratio:4/3;
  background:#13161c;
  border-radius:0;
  padding:0;
  overflow:hidden
}
.cam-media-placeholder {
  position:absolute;
  inset:0;
  display:grid;
  place-items:center;
  font-size:35px;
  color:#667186
}
.cam-thumb img {
  position:absolute;
  inset:0;
  width:100%;
  height:100%;
  object-fit:cover;
  object-position:center
}
.cam-thumb small {
  position:absolute;
  bottom:7px;
  left:8px;
  font-size:10px;
  background:#111b;
  padding:1px 6px;
  border-radius:4px;
  color:#ddd
}
.cam-checkbox {
  position:absolute;
  top:9px;
  left:9px;
  width:16px;
  height:16px;
  cursor:pointer
}
.canvas-asset-manager .cam-star {
  position:absolute;
  top:4px;
  right:5px;
  background:#111a;
  padding:1px 6px;
  font-size:19px
}
.cam-star.starred {
  color:#f0ce75
}
.cam-info {
  padding:9px 11px 5px;
  min-width:0
}
.cam-info strong {
  display:block;
  white-space:nowrap;
  overflow:hidden;
  text-overflow:ellipsis;
  font-size:12px;
  font-weight:500
}
.cam-info small {
  color:#8d97a8;
  font-size:10px
}
.cam-card-actions {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:4px;
  padding:0 5px 5px
}
.canvas-asset-manager .cam-add,
.canvas-asset-manager .cam-rename {
  color:#939cab;
  font-size:10px;
}
.canvas-asset-manager .cam-add {
  color:#b9f0e5;
  border-color:#42645e;
  background:#23332f
}
.cam-grid.is-list {
  grid-template-columns:1fr;
  gap:7px
}
.cam-grid.is-list article {
  display:flex;
  align-items:center;
  padding-right:8px
}
.cam-grid.is-list .cam-thumb {
  width:84px;
  flex:0 0 84px;
  height:65px
}
.cam-grid.is-list .cam-info {
  flex:1;
  padding-left:12px
}
.cam-grid.is-list .cam-star {
  position:static;
  order:3;
  margin-right:5px
}
.cam-grid.is-list .cam-checkbox {
  top:6px;
  left:6px
}
.cam-grid.is-list .cam-card-actions {
  padding:0;
  order:4
}
.cam-empty {
  min-height:160px;
  display:flex;
  flex-direction:column;
  align-items:center;
  justify-content:center;
  gap:10px;
  color:#909bac;
  text-align:center;
  padding:20px
}
.cam-empty>b {
  font-size:40px;
  color:#60726d
}
.cam-empty>strong {
  color:#c5cedb
}
.cam-empty button,.cam-loadmore button {
  border-color:#39444d
}
.cam-loadmore {
  text-align:center;
  padding:14px
}
.cam-batch {
  border-top:1px solid #363943;
  flex-wrap:wrap;
  padding:12px 0;
  font-size:11px
}
.cam-batch select {
  max-width:130px
}
.canvas-asset-manager .cam-danger,.cam-error {
  color:#f19898
}
.cam-notice {
  color:#a2adbc;
  font-size:12px;
  padding:6px 0;
  margin:0 0 10px
}
.cam-queue {
  border-top:1px solid #363943;
  background:#1e2129
}
.cam-queue header {
  padding:8px 12px;
  font-size:11px
}
.cam-queue progress {
  display:block;
  appearance:none;
  width:100%;
  height:3px;
  border:0;
  background:#30353d
}
.cam-queue progress::-webkit-progress-bar {
  background:#30353d
}
.cam-queue progress::-webkit-progress-value {
  background:#9de2d4
}
.cam-queue ul {
  max-height:125px;
  overflow:auto;
  margin:0;
  padding:5px 18px;
  list-style:none
}
.cam-queue li {
  display:flex;
  gap:12px;
  align-items:center;
  font-size:11px;
  padding:5px 0
}
.cam-task-name {
  max-width:38%;
  overflow:hidden;
  text-overflow:ellipsis;
  white-space:nowrap;
  flex:1
}
.cam-queue li small {
  color:#8993a5
}
.cam-queue li>span:nth-of-type(2) {
  flex:1;
  text-align:right;
  overflow:hidden;
  text-overflow:ellipsis;
  white-space:nowrap
}
.cam-queue-hint {
  display:block;
  color:#8b95a7;
  padding:4px 18px 8px;
  font-size:10px
}
.cam-drag-overlay {
  position:absolute;
  inset:66px 8px 8px;
  border:2px dashed #a1e5d7;
  display:grid;
  place-items:center;
  background:#142d29ed;
  z-index:4;
  pointer-events:none;
  border-radius:12px;
  color:#b9f1e5
}
.cam-nodes .cam-info button {
  color:#9de2d4;
  font-size:11px;
  padding:5px 0
}

@media(max-width:760px) {
  .canvas-asset-manager {
  left:8px;
  right:8px;
  width:auto;
  top:68px;
  bottom:76px
}
.cam-folders {
  flex-basis:128px
}
.cam-header small {
  display:none
}
.cam-grid {
  grid-template-columns:repeat(2,minmax(0,1fr))
}
.cam-main {
  padding:12px 10px 0
}
.cam-filters select {
  max-width:85px
}
.cam-dropzone {
  padding:10px;
  font-size:11px
}
.cam-dropzone small {
  font-size:9px
}
.cam-queue header {
  gap:3px
}
.cam-header {
  padding:12px
}
.cam-tabs {
  padding:8px;
  gap:4px;
  font-size:12px
}

}

@media(max-height:700px) {

  .canvas-asset-manager {
  top:72px;
  bottom:64px
}

  .cam-header {
  padding:9px 16px
}

  .cam-tabs {
  padding:6px 12px
}

  .cam-main {
  padding-top:10px
}

  .cam-title {
  margin-bottom:7px
}

  .cam-filters {
  margin-bottom:8px
}

  .cam-dropzone {
  display:none
}

  .cam-thumb {
  aspect-ratio:16/10
}

  .cam-selection {
  margin-bottom:5px
}

  .cam-queue ul {
  max-height:80px
}


}

</style>
