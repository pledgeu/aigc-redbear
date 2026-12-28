<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { canvasApi, type CanvasRevision, type CanvasRevisionDocument } from '../../../features/canvas/api/canvas-api'
const props = defineProps<{ workflowId: string; busy: boolean; error: string }>()
const emit = defineEmits<{ close: []; restore: [revision: number, token: string, requestId: string] }>()
const items = ref<CanvasRevision[]>([])
const selected = ref<CanvasRevisionDocument | null>(null)
const loading = ref(false)
const readError = ref('')
const headToken = ref('')
const requestId = ref('')
const confirmed = ref(false)
const labels: Record<string, string> = { autosave: '自动备份', conflict: '冲突副本', before_restore: '恢复前备份', checkpoint: '查看时快照' }
const media = computed(() => (selected.value?.document.snapshot.nodes || []).filter(n => n.type === 'image' || n.type === 'video'))
const src = (n: any) => String(n.data?.src || n.outputs?.video_url || n.outputs?.image_url || n.outputUrl || '')
const date = (value: string) => new Date(value).toLocaleString()
let selection = 0
const load = async () => {
  loading.value = true; readError.value = ''; selected.value = null; confirmed.value = false; selection++
  try { const result = await canvasApi.listRevisions(props.workflowId); items.value = result.items; headToken.value = result.head_token }
  catch (error: any) { readError.value = error.message || '历史版本读取失败' }
  finally { loading.value = false }
}
const select = async (id: number) => {
  const attempt = ++selection; selected.value = null; confirmed.value = false; readError.value = ''
  try {
    const result = await canvasApi.getRevision(props.workflowId, id)
    if (attempt !== selection) return
    selected.value = result; requestId.value = crypto.randomUUID()
  } catch (error: any) { if (attempt === selection) readError.value = error.message || '版本读取失败' }
}
onMounted(load)
</script>
<template>
  <div class="history-overlay" @pointerdown.stop @mousedown.stop @wheel.stop>
    <section class="history-panel" role="dialog" aria-modal="true" aria-label="画布历史版本">
      <header><h2>历史版本</h2><button :disabled="busy" @click="emit('close')">关闭</button></header>
      <p>自动保存会保留近期版本；冲突修改保存在单独的副本中。恢复前会备份当前画布，不会重新运行历史生成任务。</p>
      <p v-if="error || readError" role="alert" class="history-error">{{ error || readError }}</p>
      <button :disabled="busy || loading" @click="load">{{ loading ? '正在读取…' : '刷新版本列表' }}</button>
      <div class="history-content">
        <nav aria-label="版本列表">
          <button v-for="item in items" :key="item.id" :disabled="busy" :class="{ selected: item.id === selected?.id }" @click="select(item.id)">
            <b>{{ labels[item.reason] || '备份' }} · {{ date(item.created_at) }}</b>
            <small>{{ item.node_count }} 个节点 · {{ item.image_count }} 张图片 · {{ item.video_count }} 个视频</small>
          </button>
          <p v-if="!loading && !items.length">暂无历史版本</p>
        </nav>
        <div v-if="selected" class="history-preview">
          <h3>{{ selected.title }}</h3>
          <div class="history-media">
            <figure v-for="node in media" :key="node.id">
              <video v-if="node.type === 'video' && src(node)" :src="src(node)" controls preload="metadata" />
              <img v-else-if="src(node)" :src="src(node)" loading="lazy" :alt="node.name || '历史图片'">
              <span v-else>此节点在该版本中还没有生成结果</span>
              <figcaption>{{ node.name || node.type }}</figcaption>
            </figure>
          </div>
          <label><input v-model="confirmed" type="checkbox" :disabled="busy">将当前画布恢复到此版本，当前内容自动备份</label>
          <button class="history-restore" :disabled="busy || !confirmed" @click="emit('restore', selected.id, headToken, requestId)">{{ busy ? '正在恢复…' : '恢复此版本' }}</button>
        </div>
        <p v-else>选择一个版本查看图片和视频</p>
      </div>
    </section>
  </div>
</template>
<style scoped>
.history-overlay{position:fixed;inset:0;z-index:10000;background:#0008;display:grid;place-items:center;color:#eee}.history-panel{width:min(1040px,92vw);max-height:88vh;overflow:auto;background:#22252a;border:1px solid #53565d;border-radius:16px;padding:24px;box-shadow:0 20px 80px #0008}.history-panel header{display:flex;align-items:center;justify-content:space-between}.history-panel h2{margin:0}.history-panel p{line-height:1.6;color:#b8bdc7}.history-panel button{color:inherit;background:#333740;border:1px solid #565c69;border-radius:8px;padding:10px 14px;cursor:pointer}.history-panel button:disabled{opacity:.45;cursor:default}.history-content{display:grid;grid-template-columns:320px 1fr;gap:24px;margin-top:16px}.history-content nav{max-height:54vh;overflow:auto}.history-content nav button{display:block;width:100%;text-align:left;margin-bottom:8px}.history-content small{display:block;margin-top:6px;color:#b8bdc7}.history-content .selected{border-color:#a9b7ff;background:#3a4161}.history-media{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;max-height:36vh;overflow:auto;margin-bottom:20px}.history-media figure{margin:0;background:#14161a;padding:8px;border-radius:8px}.history-media img,.history-media video{width:100%;height:150px;object-fit:contain}.history-media figcaption{margin-top:6px;font-size:12px}.history-preview label{display:block;font-size:13px}.history-restore{margin-top:16px}.history-panel .history-error{color:#ffb0a5}@media(max-width:700px){.history-content{grid-template-columns:1fr}.history-content nav{max-height:22vh}}
</style>
