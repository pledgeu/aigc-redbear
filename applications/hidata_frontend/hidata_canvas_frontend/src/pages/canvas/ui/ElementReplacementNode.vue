<template>
  <section class="element-replacement" @pointerdown.stop @mousedown.stop @click.stop @dblclick.stop @wheel.stop @keydown.stop>
    <header @pointerdown.stop="$emit('drag', $event)"><span class="replacement-symbol">⇄</span><strong>元素替换</strong><button type="button" @pointerdown.stop aria-label="元素替换使用说明" :aria-expanded="help" @click="help = !help">?</button></header>
    <div class="replacement-tabs" role="tablist" aria-label="视频编辑模式">
      <button v-for="mode in modes" :key="mode.id" type="button" role="tab" :aria-selected="draft.mode === mode.id" :class="{ active: draft.mode === mode.id }" :disabled="locked" @click="update({ mode: mode.id })">{{ mode.label }}</button>
    </div>
    <p class="replacement-intro">{{ draft.mode === 'replace' ? '替换指定元素，让原有动作与镜头继续。' : '沿用动作与运镜，用新素材重塑画面。' }}</p>
    <p v-if="help" class="replacement-help">{{ draft.mode === 'replace' ? '选择模型和参数后，添加参考视频和替换图片即可自动生成。如需先编辑描述，可关闭自动生成，点击图片编号指定替换关系。' : '添加参考视频和图片，填写动作描述，再点击开始生成。' }}元素替换保留其余画面，动作迁移重新生成视觉内容。生成结果会出现在右侧，原片保留。</p>
    <label v-if="draft.mode === 'replace'" class="replacement-auto"><input type="checkbox" :checked="draft.autoGenerate !== false" :disabled="locked"
      @change="setAutoGenerate(($event.target as HTMLInputElement).checked)">素材就绪后自动生成（消耗积分）</label>
    <div class="replacement-body" tabindex="0" aria-label="元素替换设置">
      <div class="replacement-label"><strong>参考视频</strong><small v-if="draft.video">{{ draft.video.duration ? draft.video.duration.toFixed(1) + 's' : '读取中' }} · {{ draft.video.width || '—' }} × {{ draft.video.height || '—' }}</small></div>
      <div class="replacement-video" @dragover.prevent @drop.prevent="drop($event, 'video')">
        <video v-if="draft.video" :key="draft.video.url" :src="draft.video.url" controls playsinline preload="metadata" @loadedmetadata="videoMetadata" @error="error = '视频读取失败，请更换素材或重新上传。'" />
        <div v-else class="replacement-empty"><span>▷</span><b>添加原视频</b><small>拖入视频，或从当前画布选择</small></div>
      </div>
      <div class="replacement-actions"><button type="button" :disabled="locked" @click="videoInput?.click()">{{ draft.video ? '替换视频' : '上传视频' }}</button><button type="button" :disabled="locked" @click="picker = picker === 'video' ? '' : 'video'">从画布选择</button></div>
      <div class="replacement-label"><strong>替换素材</strong><small>{{ draft.images.length }} / {{ limit || '—' }}</small></div>
      <div class="replacement-images" @dragover.prevent @drop.prevent="drop($event, 'image')">
        <div v-for="(image, index) in draft.images" :key="image.url" class="replacement-image"><img :src="image.url" :alt="image.name" loading="lazy"><button class="replacement-number" type="button" :disabled="locked" :title="'插入图片' + (index + 1)" @mousedown.prevent @click="promptInput?.insertMention(index)">图片 {{ index + 1 }}<span v-if="draft.mode === 'replace' && draft.sameProduct && index === overviewIndex"> · 全貌</span></button><button class="replacement-remove" type="button" :disabled="locked" :aria-label="'删除图片' + (index + 1)" @click="update(removeReplacementImage(draft, index))">×</button></div>
        <button type="button" class="replacement-add" :disabled="locked || draft.images.length >= limit" aria-label="上传替换图片" @click="imageInput?.click()"><span>＋</span>上传图片</button>
      </div>
      <button class="replacement-canvas-pick" type="button" :disabled="locked || draft.images.length >= limit" @click="picker = picker === 'image' ? '' : 'image'">＋ 从画布添加图片</button>
      <div v-if="draft.mode === 'replace'" class="replacement-product">
        <label><input type="checkbox" :checked="!!draft.sameProduct" :disabled="locked" @change="update({ sameProduct: ($event.target as HTMLInputElement).checked })">素材是同一件商品的实拍图</label>
        <label v-if="draft.sameProduct && draft.images.length > 1">商品全貌图
          <select :value="draft.images[overviewIndex]?.url || ''" :disabled="locked" @change="update({ productOverviewUrl: ($event.target as HTMLSelectElement).value || undefined })">
            <option value="">自动选用商品全貌图</option>
            <option v-for="(image, i) in draft.images" :key="image.url" :value="image.url">图片 {{ i + 1 }} · {{ image.name }}</option>
          </select>
        </label>
      </div>
      <div v-if="picker" class="replacement-picker"><div><strong>选择{{ picker === 'video' ? '视频' : '图片' }}</strong><button type="button" aria-label="关闭素材选择" @click="picker = ''">×</button></div><p v-if="!candidates.length">画布上暂无可用{{ picker === 'video' ? '视频' : '图片' }}，可通过上方按钮上传。</p><div class="replacement-picker-grid"><button v-for="item in candidates" :key="item.id" type="button" :disabled="locked" @click="pickNode(item)"><img v-if="picker === 'image'" :src="getNodeOutputUrl(item)" alt=""><span v-else>▷</span><small>{{ item.name }}</small></button></div></div>
      <div class="replacement-label"><strong>生成设置</strong></div>
      <div class="replacement-settings">
        <label>模型<select :value="draft.model" :disabled="locked || !models.length" @change="changeModel(($event.target as HTMLSelectElement).value)">
          <option v-if="!selectedModel" :value="draft.model" disabled>{{ models.length ? '请选择可用模型' : '暂无可用模型' }}</option>
          <option v-for="model in models" :key="model.code" :value="model.code">{{ modelDisplayName(models, model.code) }}</option>
        </select></label>
        <label>清晰度（分辨率）<select :value="draft.resolution" :disabled="locked || !selectedModel" @change="update({ resolution: ($event.target as HTMLSelectElement).value })">
          <option v-for="value in replacementResolutions(selectedModel)" :key="value" :value="value">{{ value.toUpperCase() }}</option>
        </select></label>
        <label>输出时长<select :value="draft.duration ?? ''" :disabled="locked || !outputOptions.durations.length"
          @change="update({ duration: Number(($event.target as HTMLSelectElement).value) || undefined })">
          <option value="">跟随原片</option>
          <option v-for="seconds in outputOptions.durations" :key="seconds" :value="seconds">{{ seconds }} 秒</option>
        </select></label>
        <label>画面比例<select :value="draft.ratio ?? ''" :disabled="locked || !outputOptions.ratios.length"
          @change="update({ ratio: ($event.target as HTMLSelectElement).value || undefined })">
          <option value="">自动匹配原片</option>
          <option v-for="ratio in outputOptions.ratios" :key="ratio" :value="ratio">{{ ratio }}</option>
        </select></label>
      </div>
      <div class="replacement-label"><strong>{{ draft.mode === 'replace' ? '补充描述（可选）' : '描述' }}</strong><button type="button" :disabled="locked" @click="update({ prompt: replacementExample(draft) })">填入示例</button></div>
      <ReplacementPromptEditor ref="promptInput" :prompt="draft.prompt" :images="draft.images" :disabled="locked"
        :placeholder="draft.mode === 'replace' ? '留空时按参考图自动替换；可用 @ 指定替换关系。' : '描述要迁移的动作，输入 @ 选择角色或场景。'"
        @change="update({ prompt: $event })" />
      <p class="replacement-note">输入 @ 或点击素材编号，可在光标处引用图片。</p>
    </div>
    <footer>
      <div class="replacement-estimate" aria-live="polite">
        <strong>预估消耗</strong>
        <span v-if="cost">{{ cost.points }} 积分 <small>（{{ cost.sample ? '预设原片' : '原片' }} {{ Number(cost.seconds.toFixed(2)) }} 秒 · 输出 {{ cost.outputSeconds }} 秒 · {{ cost.count }} 张图）</small></span>
        <span v-else>请选择可用模型和分辨率</span>
      </div>
      <p v-if="error || validation" :class="{ 'replacement-error': error }" role="status">{{ error || validation }}</p><button class="replacement-generate" type="button" :disabled="locked || !!validation" @click="generate">{{ uploading ? '正在上传素材…' : busy ? '正在生成…' : autoReady ? '即将自动生成 · 立即开始' : '开始生成' }}</button><button v-if="result" class="replacement-result" type="button" @click="$emit('focus', result.id)">{{ result.status === 'running' ? '查看生成进度' : result.status === 'succeeded' ? '查看生成结果' : result.status === 'failed' ? '查看失败原因 / 重试' : '查看待生成节点' }} ↗</button></footer>
    <input ref="videoInput" hidden type="file" accept="video/mp4,video/webm,video/quicktime" @change="filesChanged($event, 'video')">
    <input ref="imageInput" hidden type="file" accept="image/jpeg,image/png,image/webp" multiple @change="filesChanged($event, 'image')">
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import ReplacementPromptEditor from './ReplacementPromptEditor.vue'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import { modelDisplayName, type EnabledModel } from '../../../entities/generation-model/model/catalog'
import { getNodeOutputUrl } from '../../../features/canvas/model/media-presentation'
import { replacementDraft, replacementExample, removeReplacementImage, productOverviewIndex, replacementError, replacementImageLimit, replacementModels, replacementModelSettings, replacementResolutions, replacementOutputOptions, type replacementEstimate, isElementReplacement, isReplacementMediaUrl, type ElementReplacementDraft, type ReplacementMedia } from '../../../features/canvas/model/element-replacement'
const props = defineProps<{ node: CanvasNode; nodes: CanvasNode[]; catalog: EnabledModel[]; readonly: boolean; busy: boolean; cost: ReturnType<typeof replacementEstimate>; upload: (file: File) => Promise<ReplacementMedia> }>()
const emit = defineEmits<{ change: [draft: ElementReplacementDraft]; generate: []; focus: [id: string]; drag: [event: PointerEvent] }>()
const modes = [{ id: 'replace' as const, label: '元素替换' }, { id: 'motion' as const, label: '动作迁移' }]
const draft = computed(() => replacementDraft(props.node))
const overviewIndex = computed(() => productOverviewIndex(draft.value))
const models = computed(() => replacementModels(props.catalog))
const selectedModel = computed(() => models.value.find(model => model.code === draft.value.model))
const outputOptions = computed(() => replacementOutputOptions(draft.value, selectedModel.value))
const limit = computed(() => replacementImageLimit(selectedModel.value))
const validation = computed(() => replacementError(draft.value, props.catalog))
const uploading = ref(false), error = ref(''), help = ref(false), picker = ref<'' | 'image' | 'video'>('')
const videoInput = ref<HTMLInputElement>(), imageInput = ref<HTMLInputElement>(), promptInput = ref<InstanceType<typeof ReplacementPromptEditor>>()
const locked = computed(() => props.readonly || props.busy || uploading.value)
const result = computed(() => props.nodes.find(node => node.id === props.node.data?.elementReplacementResultId))
const candidates = computed(() => props.nodes.filter(node => node.id !== props.node.id && node.type === picker.value && !isElementReplacement(node) && isReplacementMediaUrl(getNodeOutputUrl(node)) && node.status !== 'uploading' && !draft.value.images.some(image => image.url === getNodeOutputUrl(node))))
// Only an explicit media addition arms a run. Loading a saved draft or video
// metadata alone must never start a paid task.
const pendingMedia = ref(false)
const autoReady = computed(() => pendingMedia.value && draft.value.mode === 'replace' && draft.value.autoGenerate !== false
  && !locked.value && !validation.value && !error.value)
watch([autoReady, draft], ([ready], _, onCleanup) => {
  if (!ready) return
  const timer = window.setTimeout(() => { if (autoReady.value) generate() }, 1500)
  onCleanup(() => window.clearTimeout(timer))
}, { flush: 'post' })
watch(() => props.busy, busy => { if (busy) pendingMedia.value = false })

function generate() {
  if (locked.value || validation.value) return
  pendingMedia.value = false
  emit('generate')
}
function setAutoGenerate(enabled: boolean) {
  pendingMedia.value = false
  update({ autoGenerate: enabled })
}
function update(patch: Partial<ElementReplacementDraft>) {
  if (props.readonly) return
  if (patch.mode && patch.mode !== draft.value.mode) pendingMedia.value = false
  const next = { ...draft.value, ...patch }
  const model = models.value.find(item => item.code === next.model)
  if (model && (next.model !== draft.value.model || next.mode !== draft.value.mode || 'video' in patch)) {
    const options = replacementOutputOptions(next, model)
    if (next.duration !== undefined && !options.durations.includes(next.duration)) delete next.duration
    if (next.ratio && !options.ratios.includes(next.ratio)) delete next.ratio
  }
  error.value = ''
  emit('change', next)
}
function changeModel(code: string) {
  const model = models.value.find(item => item.code === code)
  if (model) update(replacementModelSettings(model, draft.value.resolution))
}
function videoMetadata(event: Event) {
  const player = event.currentTarget as HTMLVideoElement
  const video = draft.value.video
  if (video && player.getAttribute('src') === video.url && !props.readonly) {
    update({ video: { ...video, duration: player.duration, width: player.videoWidth, height: player.videoHeight } })
  }
}
function addMedia(kind: 'image' | 'video', media: ReplacementMedia[]) {
  if (kind === 'video') {
    if (media[0]?.url === draft.value.video?.url) return
    update({ video: media[0] })
  } else {
    update({ images: [...draft.value.images, ...media] })
  }
  pendingMedia.value = draft.value.mode === 'replace' && draft.value.autoGenerate !== false
}
function pickNode(node: CanvasNode) {
  if (locked.value || !picker.value) return
  const media = { url: getNodeOutputUrl(node), nodeId: node.id, name: node.name, duration: Number(node.data?.mediaDuration) || undefined }
  if (picker.value === 'image' && draft.value.images.length >= limit.value) return
  addMedia(picker.value, [media])
  if (picker.value === 'video') picker.value = ''
}
function filesChanged(event: Event, kind: 'image' | 'video') { const input = event.target as HTMLInputElement; void uploadFiles(Array.from(input.files || []), kind); input.value = '' }
function drop(event: DragEvent, kind: 'image' | 'video') { void uploadFiles(Array.from(event.dataTransfer?.files || []), kind) }
async function uploadFiles(files: File[], kind: 'image' | 'video') {
  if (locked.value || !files.length) return
  pendingMedia.value = false
  error.value = ''
  if (kind === 'video' && files.length !== 1) { error.value = '每次请选择一个参考视频。'; return }
  if (kind === 'image' && files.length + draft.value.images.length > limit.value) { error.value = `该模型最多支持 ${limit.value} 张图片。`; return }
  if (files.some(file => !(kind === 'video' ? ['video/mp4', 'video/webm', 'video/quicktime'] : ['image/jpeg', 'image/png', 'image/webp']).includes(file.type))) { error.value = kind === 'video' ? '请上传 MP4、WebM 或 MOV 视频。' : '请上传 JPG、PNG 或 WebP 图片。'; return }
  uploading.value = true
  try {
    const media: ReplacementMedia[] = []
    for (const file of files) media.push(await props.upload(file))
    if (!props.readonly && !props.busy) addMedia(kind, media)
  }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '上传失败，请重试。' }
  finally { uploading.value = false }
}
</script>

<style scoped>
.replacement-auto { display: flex; align-items: center; gap: 7px; color: #d0d0d5; font-size: 12px }
.replacement-estimate { display: flex; justify-content: space-between; gap: 8px; margin-bottom: 6px; font-size: 13px }
.replacement-estimate small { color: #babac2 }
.replacement-product { display: grid; gap: 6px; margin-top: 3px; color: #c6c6cc; font-size: 12px }
.replacement-product label { display: flex; align-items: center; gap: 7px }
.replacement-product input { margin: 0 }
.replacement-product select { flex: 1; min-width: 0; margin: 0; padding: 5px 8px }
.element-replacement{box-sizing:border-box;width:480px;height:850px;background:#202022;color:#eee;border:1px solid #414144;border-radius:18px;box-shadow:0 16px 45px #0003;display:flex;flex-direction:column;padding:20px;gap:12px;font:14px/1.5 system-ui,sans-serif;text-align:left;cursor:default}
header,.replacement-label,.replacement-actions,.replacement-picker>div:first-child{display:flex;align-items:center;justify-content:space-between;gap:10px}header{font-size:20px}header strong{flex:1}.replacement-symbol{background:#363639;border:1px solid #535359;border-radius:9px;padding:0 7px;font-size:25px}button,select{font:inherit;color:inherit}button{border:1px solid #444448;background:#2b2b2e;border-radius:8px;padding:7px 12px;cursor:pointer}button:hover:not(:disabled){background:#3c3c40}button:disabled{opacity:.45;cursor:not-allowed}header button{border-radius:50%;width:24px;height:24px;padding:0;font-size:14px}.replacement-tabs{display:flex;background:#131315;border:1px solid #343438;border-radius:10px;padding:4px;gap:4px}.replacement-tabs button{flex:1;border:0;background:transparent;color:#929299}.replacement-tabs button.active{background:#39393d;color:white;box-shadow:0 2px 6px #0003}.replacement-intro{margin:0;font-size:12px;color:#a9a9af}.replacement-help{margin:0;padding:10px;background:#303035;border-radius:8px;color:#d0d0d5;font-size:12px}.replacement-body{flex:1;min-height:0;overflow-y:auto;overscroll-behavior-y:contain;touch-action:pan-y;scrollbar-width:thin;scrollbar-color:#535359 transparent;padding-right:3px}.replacement-label{margin:14px 0 9px}.replacement-label:first-child{margin-top:0}.replacement-label strong{font-size:13px;font-weight:500}.replacement-label small,.replacement-note{color:#919198;font-size:11px}.replacement-label button{font-size:11px;padding:2px 8px}.replacement-video{height:175px;border-radius:11px;background:#151517;border:1px dashed #4a4a4f;overflow:hidden}.replacement-video video{width:100%;height:100%;object-fit:contain}.replacement-empty{height:100%;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:4px}.replacement-empty>span{font-size:35px;color:#9c9ca5}.replacement-empty small{color:#82828a;font-size:11px}.replacement-empty b{font-weight:500;font-size:13px}.replacement-actions{margin-top:9px;justify-content:flex-start}.replacement-actions button{font-size:12px;padding:6px 10px}.replacement-images{display:grid;grid-template-columns:repeat(5,1fr);gap:7px;max-height:190px;overflow:auto}.replacement-image,.replacement-add{aspect-ratio:1;position:relative;min-width:0;border-radius:9px;overflow:hidden;background:#131315}.replacement-image img{width:100%;height:100%;object-fit:cover}.replacement-number{position:absolute;bottom:0;left:0;right:0;background:#111c;border:0;border-radius:0;padding:2px;font-size:10px}.replacement-remove{position:absolute;top:3px;right:3px;width:18px;height:18px;padding:0;line-height:16px;border:0;border-radius:50%;background:#111c}.replacement-add{display:flex;flex-direction:column;align-items:center;justify-content:center;padding:0;border-style:dashed;font-size:10px;color:#aaa}.replacement-add span{font-size:23px}.replacement-canvas-pick{border:0;background:none;padding:6px 0;font-size:11px;color:#babac5}.replacement-settings{display:grid;grid-template-columns:1.5fr 1fr;gap:10px}.replacement-settings label{font-size:11px;color:#9c9ca4}select{width:100%;background:#151517;border:1px solid #45454b;border-radius:8px;padding:9px;margin-top:4px;font-size:12px;color:#eaeaea}select:focus{border-color:#a8a8b8}.replacement-note{margin:5px 0}footer{border-top:1px solid #39393d;padding-top:10px}footer p{font-size:11px;color:#a0a0a8;margin:0 0 8px}footer .replacement-error{color:#ffa998}.replacement-generate{display:flex;align-items:center;justify-content:center;width:100%;background:#eeeeef;color:#161618;font-weight:600;padding:11px 16px;border:0}.replacement-generate:hover:not(:disabled){background:white}.replacement-generate span{font-size:12px;font-weight:400}.replacement-result{width:100%;background:none;border:0;font-size:12px;color:#c5c5ce;padding:6px 0 0}.replacement-picker{background:#151517;border:1px solid #45454b;border-radius:9px;padding:10px;font-size:12px}.replacement-picker p{color:#999}.replacement-picker-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;max-height:190px;overflow:auto;margin-top:8px}.replacement-picker-grid button{min-width:0;padding:5px}.replacement-picker-grid img{width:100%;height:56px;object-fit:cover}.replacement-picker-grid span{font-size:25px}.replacement-picker-grid small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
</style>
