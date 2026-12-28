<template>
  <div class="story-production-backdrop" @pointerdown.stop @mousedown.stop @wheel.stop @click.stop>
    <section class="story-production-panel" role="dialog" aria-modal="true" aria-labelledby="story-production-title">
      <header><div><small>CANVAS · 剧本制片</small><h2 id="story-production-title">从剧本到每一个镜头</h2></div><button type="button" aria-label="关闭剧本制片" @click="$emit('close')">×</button></header>
      <p class="story-production-intro">读剧本 → 分镜 → 定妆 / 三视图 → 机位白模 → 分镜图 / 视频。自动在当前画布创建节点并连接参考。</p>
      <div v-if="state" class="story-production-progress" aria-live="polite">
        <div><strong>{{ state.status === 'succeeded' ? '制作完成' : state.status === 'failed' ? '制作中断' : productionStages[state.stage] }}</strong><span>{{ state.plan ? `${state.completed} / ${state.total} 个生成任务` : '正在解析剧本' }}</span></div>
        <progress :value="state.plan ? state.completed : undefined" :max="state.total"></progress><p>{{ state.message }}</p>
        <p v-if="state.plan" class="story-production-summary">《{{ state.plan.title }}》 · {{ state.plan.shots.length }} 镜 · {{ state.plan.shots.reduce((sum, shot) => sum + shot.duration, 0) }} 秒 · {{ state.plan.characters.length }} 位角色</p>
        <ol><li v-for="(stage, i) in productionStages" :key="stage" :class="{ active: state.stage === i, done: state.stage > i || state.status === 'succeeded', skipped: i === 5 && !state.options.videos }">{{ i + 1 }} · {{ stage }}</li></ol>
      </div>
      <div class="story-production-body">
      <section v-if="resultGroups.length" class="story-production-results" aria-label="生成节点">
        <div class="story-production-results-heading"><strong>生成节点</strong><span>展开阶段，点击结果可定位到画布编辑</span></div>
        <details v-for="group in resultGroups" :key="group.index" :open="state?.status !== 'succeeded' && state?.stage === group.index">
          <summary><strong>{{ group.name }}</strong><span>{{ group.nodes.filter(node => node.status === 'succeeded').length }} / {{ group.nodes.length }}</span></summary>
          <div class="story-production-result-list">
            <button v-for="item in group.nodes" :key="item.id" type="button" @click="emit('focus', item.id)">
              <span class="story-production-result-status" :class="item.status">{{ nodeStatus(item) }}</span><strong>{{ item.name }}</strong><span aria-hidden="true">↗</span>
            </button>
          </div>
        </details>
      </section>
      <div class="story-production-fields">
        <label class="story-production-script">剧本<textarea v-model="draft.script" aria-label="制片剧本" maxlength="50000" :disabled="busy" placeholder="粘贴剧本，可指定角色造型、场景、镜头、机位和时长。也可直接使用画布上的文本节点。" rows="9"></textarea></label>
        <div class="story-production-settings">
          <label>画面风格<input v-model="draft.style" :disabled="busy" maxlength="500" aria-label="制片画面风格"></label>
          <div class="story-production-pair"><label>画幅<select v-model="draft.ratio" :disabled="busy" aria-label="制片画幅"><option v-for="ratio in ratios" :key="ratio">{{ ratio }}</option></select></label><label>最多镜头<input v-model.number="draft.maxShots" :disabled="busy" type="number" min="1" max="12" aria-label="最多镜头"></label></div>
          <label>分镜解析模型<select v-model="draft.textModel" :disabled="busy" aria-label="分镜解析模型"><option value="" disabled>请选择模型</option><option v-for="model in textModels" :key="model.code" :value="model.code">{{ modelDisplayName(models, model.code) }}</option></select></label>
          <label>定妆 / 分镜图模型<select v-model="draft.imageModel" :disabled="busy" aria-label="制片图片模型"><option value="" disabled>请选择支持参考图的模型</option><option v-for="model in imageModels" :key="model.code" :value="model.code">{{ modelDisplayName(models, model.code) }}</option></select></label>
          <label>视频模型<select v-model="draft.videoModel" :disabled="busy || !draft.videos" aria-label="制片视频模型"><option value="" disabled>请选择图生视频模型</option><option v-for="model in videoModels" :key="model.code" :value="model.code">{{ modelDisplayName(models, model.code) }}</option></select></label>
          <label class="story-production-toggle"><input v-model="draft.videos" type="checkbox" :disabled="busy">分镜图完成后自动生成视频</label>
          <label v-if="state && !busy" class="story-production-toggle"><input v-model="newBatch" type="checkbox">以当前剧本和设置新建一批节点</label>
        </div>
      </div>
      <p class="story-production-note">定妆图作为三视图参考；三视图、场景和白模共同约束分镜图；分镜图作为视频首帧。白模为 AI 构图参考图。按各生成节点实际模型扣除积分，最多同时提交 2 个任务。关闭面板后继续执行，离开画布停止后续提交。</p>
      </div>
      <p v-if="error" class="story-production-error" role="alert">{{ error }}</p>
      <footer>
        <div v-if="!inspectCompleted" class="story-cost" role="status">
          <strong><el-icon aria-hidden="true"><Sunny /></el-icon>{{ continuing ? '剩余预计消耗' : '预计消耗' }} {{ points(estimate?.total) }}</strong>
          <span>剧本解析 {{ points(estimate?.parsing) }} · 后续生成 {{ points(estimate?.generation) }}</span>
          <small v-if="estimate && !currentPlan">按 1 位角色、1 个场景、{{ draft.maxShots }} 镜{{ draft.videos ? `、每镜 ${options.durations[0] || 5} 秒视频` : '' }}试算，解析按实际用量结算</small>
          <small v-else-if="currentPlan">按已解析的 {{ currentPlan.shots.length }} 镜计算，仅含待提交节点</small>
        </div>
        <span v-else>所有结果均保留在当前画布，可逐镜编辑。</span>
        <button v-if="busy" type="button" @click="$emit('stop')">停止后续提交</button>
        <button v-else class="story-production-primary" type="button" :disabled="readonly" @click="submit">{{ primaryLabel }}</button>
      </footer>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { ElIcon } from 'element-plus'
import { Sunny } from '@element-plus/icons-vue'
import { estimateStoryProduction } from '../../../features/canvas/model/story-production-cost'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import type { EnabledModel } from '../../../shared/api/models'
import { getActiveGenerationPricingPolicy, isModelVisible, modelDisplayName } from '../../../shared/api/models'
import { productionStages, storyOptionsKey, storyProductionState, type StoryProductionOptions } from '../../../features/canvas/model/story-production'
const props = defineProps<{ node: CanvasNode; nodes: CanvasNode[]; models: EnabledModel[]; busy: boolean; readonly: boolean }>()
const emit = defineEmits<{ close: []; start: [options: StoryProductionOptions, newBatch: boolean]; stop: []; focus: [nodeId: string] }>()
const state = computed(() => storyProductionState(props.node))
const resultNodes = computed(() => props.nodes.filter(node => node.data?.storyOwner === props.node.id && node.data?.storyRun === state.value?.runId))
const stageForKey = (key: string) => key === 'plan' || key === 'table' ? 0 : key.startsWith('appearance:') || key.startsWith('scene:') ? 1
  : key.startsWith('views:') ? 2 : key.startsWith('camera:') ? 3 : key.startsWith('frame:') ? 4 : key.startsWith('video:') ? 5 : -1
const resultGroups = computed(() => productionStages.map((name, index) => ({ name, index,
  nodes: resultNodes.value.filter(node => stageForKey(String(node.data?.storyKey || '')) === index)
})).filter(group => group.nodes.length))
const nodeStatus = (node: CanvasNode) => node.status === 'succeeded' ? '完成' : node.status === 'failed' ? '失败'
  : node.status === 'running' || node.status === 'uploading' ? '生成中' : '待生成'
const list = (type: string) => props.models.filter(m => m.model_type === type && isModelVisible(m))
const textModels = computed(() => list('text'))
const imageModels = computed(() => list('image').filter(m => (m.input_types || []).includes('image') || Number(m.capabilities?.max_reference_images) > 0))
const videoModels = computed(() => list('video').filter(m => (m.capabilities?.modes || []).some(mode => ['first_frame', 'image_to_video'].includes(mode)) || ((m.input_types || []).includes('image') && !(m.capabilities?.modes || []).length)))
const draft = reactive<StoryProductionOptions>({
  script: String(props.node.config.story_script || state.value?.options.script || props.node.outputText || props.node.outputs.output || props.node.inputs.prompt || ''),
  style: '电影感 3D 动画，统一角色造型、光线与色调', ratio: '16:9', maxShots: 6,
  textModel: textModels.value[0]?.code || '',
  imageModel: imageModels.value.find(m => m.capabilities.modes?.includes('text_to_image'))?.code || imageModels.value[0]?.code || '',
  videoModel: videoModels.value[0]?.code || '',
  imageResolution: '', videoResolution: '', durations: [], videos: true,
  ...state.value?.options
})
const newBatch = ref(false), error = ref('')
const image = computed(() => imageModels.value.find(m => m.code === draft.imageModel))
const video = computed(() => videoModels.value.find(m => m.code === draft.videoModel))
const options = computed<StoryProductionOptions>(() => {
  const resolutions = image.value?.capabilities.resolutions || []
  const videoResolutions = video.value?.capabilities.resolutions || []
  return { ...draft, script: draft.script.trim(), style: draft.style.trim(),
    imageResolution: resolutions.find(r => r.toLowerCase() === '2k') || resolutions[0] || '',
    videoResolution: videoResolutions.find(r => r.toLowerCase() === '720p') || videoResolutions[0] || '',
    durations: draft.videos ? (video.value?.capabilities.durations || []).map(Number).filter(n => n >= 1 && n <= 15) : []
  }
})
const matchesSavedOptions = computed(() => !!state.value && storyOptionsKey(options.value) === storyOptionsKey(state.value.options))
const continuing = computed(() => matchesSavedOptions.value && !newBatch.value)
const currentPlan = computed(() => continuing.value ? state.value?.plan : undefined)
const estimate = computed(() => {
  if (!Number.isInteger(draft.maxShots) || draft.maxShots < 1 || draft.maxShots > 12) return null
  return estimateStoryProduction(options.value, props.models, getActiveGenerationPricingPolicy(), currentPlan.value,
    continuing.value ? resultNodes.value : [])
})
const points = (value?: number | null) => value == null ? '待估算' : `${value.toLocaleString('zh-CN')} 积分`
const inspectCompleted = computed(() => state.value?.status === 'succeeded' && matchesSavedOptions.value && !newBatch.value)
const primaryLabel = computed(() => inspectCompleted.value ? '定位最后生成的结果' : !state.value ? '开始自动制片'
  : newBatch.value || !matchesSavedOptions.value ? '按当前设置新建一批' : '继续未完成节点')
const ratios = computed(() => {
  const supported = image.value?.capabilities.ratios || ['16:9', '9:16', '1:1']
  return supported.filter(r => r !== 'adaptive' && (!draft.videos || !video.value?.capabilities.ratios?.length || video.value.capabilities.ratios.includes(r)))
})
function submit() {
  error.value = ''
  if (inspectCompleted.value) {
    const result = [...resultNodes.value].reverse().find(node => node.status === 'succeeded' && (node.type === 'video' || node.type === 'image'))
    emit('focus', result?.id || props.node.id)
    return
  }
  if (!draft.script.trim()) { error.value = '请先提供剧本。'; return }
  if (!textModels.value.some(m => m.code === draft.textModel) || !image.value || (draft.videos && !video.value)) { error.value = '请为各阶段选择当前可用的模型。'; return }
  if (!ratios.value.includes(draft.ratio)) { error.value = '请选择图片和视频模型均支持的画幅。'; return }
  if (!Number.isInteger(draft.maxShots) || draft.maxShots < 1 || draft.maxShots > 12) { error.value = '最多镜头应为 1–12。'; return }
  emit('start', options.value, newBatch.value)
  newBatch.value = false
}
</script>

<style scoped>
.story-production-backdrop{position:fixed;inset:0;z-index:1200;background:#000000ab;display:grid;place-items:center;padding:24px;color:#ededed;backdrop-filter:blur(8px)}
.story-production-panel{box-sizing:border-box;width:min(100%,1060px);height:min(760px,calc(100dvh - 48px));min-height:0;overflow:hidden;display:flex;flex-direction:column;background:#141414;border:1px solid #383838;border-radius:20px;padding:24px 28px;box-shadow:0 24px 100px #0008}
header,footer,.story-production-progress>div{display:flex;align-items:center;justify-content:space-between;gap:20px}header{flex:none}header small{color:#bdbdbd;letter-spacing:.1em;font-size:11px}h2{margin:8px 0;font-size:25px}button{cursor:pointer;background:#252525;border:1px solid #454545;color:inherit;border-radius:9px;padding:10px 18px;font:inherit}header>button{font-size:25px;padding:1px 12px}button:hover:not(:disabled){background:#333333}button:disabled{opacity:.5;cursor:default}.story-production-intro{font-size:14px;color:#b0b0b0;margin:10px 0 14px;flex:none}
.story-production-body{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;padding:2px 3px 8px 0;scrollbar-width:thin;scrollbar-color:#474747 transparent}
.story-production-results{border:1px solid #383838;border-radius:10px;background:#1c1c1c;margin-bottom:18px;padding:10px 14px}
.story-production-results-heading,.story-production-results summary{display:flex;align-items:center;justify-content:space-between;gap:12px}
.story-production-results-heading{font-size:13px;margin-bottom:4px}.story-production-results-heading span,.story-production-results summary span{color:#999;font-size:11px}
.story-production-results details{border-top:1px solid #303030;padding:7px 0}.story-production-results summary{cursor:pointer;color:#d8d8d8;font-size:12px;list-style:revert}
.story-production-results summary strong{flex:1;font-weight:500}.story-production-results summary::before{content:'▸';display:inline-block;color:#aaa}.story-production-results details[open] summary::before{transform:rotate(90deg)}
.story-production-result-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:6px;margin:8px 0 2px}
.story-production-result-list button{display:flex;align-items:center;gap:8px;min-width:0;padding:7px 9px;text-align:left;font-size:12px}.story-production-result-list button strong{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500;flex:1}
.story-production-result-status{flex:none;color:#aaa;font-size:11px}.story-production-result-status.succeeded{color:#b9d8c3}.story-production-result-status.failed{color:#ffb1a5}
.story-production-fields{display:grid;grid-template-columns:1.5fr 1fr;gap:24px}label{display:flex;flex-direction:column;gap:8px;font-size:12px;color:#bdbdbd}input,textarea,select{box-sizing:border-box;width:100%;border:1px solid #3b3b3b;border-radius:8px;background:#0e0e0e;color:#ededed;padding:11px;font:inherit;font-size:13px;outline:none}textarea{resize:vertical;min-height:330px;line-height:1.8}input:focus,textarea:focus,select:focus{border-color:#8a8a8a}.story-production-settings{display:flex;flex-direction:column;gap:14px}.story-production-pair{display:grid;grid-template-columns:1fr 1fr;gap:12px}.story-production-toggle{flex-direction:row;align-items:center}.story-production-toggle input{width:15px;accent-color:#d4d4d4}.story-production-note,footer>span{font-size:12px;color:#999999;line-height:1.8}.story-production-note{margin:18px 0 0}footer{flex:none;border-top:1px solid #333333;padding-top:14px;margin-top:12px}.story-production-primary{background:#0e0e0e;color:#f5f5f5;border-color:#555555;font-weight:600;white-space:nowrap}.story-production-error{flex:none;color:#ffb1a5;font-size:13px}.story-production-progress{flex:none;border:1px solid #3b3b3b;background:#202020;border-radius:12px;padding:12px 14px;margin-bottom:14px}.story-production-progress span{font-size:12px;color:#b0b0b0}.story-production-progress progress{width:100%;height:7px;accent-color:#d4d4d4;margin-top:8px}.story-production-progress p{font-size:12px;line-height:1.4;margin:6px 0 0}.story-production-progress .story-production-summary{color:#ccc}.story-production-progress ol{display:flex;flex-wrap:wrap;gap:6px;padding:0;margin:8px 0 0;list-style:none}.story-production-progress li{font-size:11px;color:#999999;border:1px solid #424242;padding:4px 7px;border-radius:6px}.story-production-progress li.active{color:#f0f0f0;border-color:#999999}.story-production-progress li.done{color:#d4d4d4}.story-production-progress li.skipped{opacity:.35}
.story-cost{display:flex;flex-wrap:wrap;align-items:baseline;gap:3px 14px;font-size:12px;color:#c7c7c7}.story-cost strong{display:inline-flex;align-items:center;gap:6px;font-size:15px;color:#f5f5f5;font-variant-numeric:tabular-nums}.story-cost small{flex-basis:100%;font-size:12px;color:#aaa}
@media(max-width:720px){.story-production-backdrop{padding:10px}.story-production-panel{height:calc(100dvh - 20px);padding:18px}.story-production-fields{grid-template-columns:1fr}textarea{min-height:240px}footer{align-items:flex-start;flex-direction:column}h2{font-size:21px}.story-production-progress ol{max-height:60px;overflow:auto}}
</style>
