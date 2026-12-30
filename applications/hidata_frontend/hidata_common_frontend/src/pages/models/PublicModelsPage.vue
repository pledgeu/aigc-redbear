<template>
  <div class="catalog" :data-theme="workspaceTheme">
    <nav aria-label="页面导航">
      <RouterLink to="/"><ArrowLeft />返回首页</RouterLink>
      <a class="canvas" :href="workspaceUrl('/canvas')">进入画布<ArrowRight /></a>
    </nav>
    <main>
      <header>
        <div>
          <h1>模型目录</h1>
          <p>当前仅供浏览，暂未开放生成。</p>
        </div>
        <label class="search">
          <Search />
          <input v-model="query" type="search" placeholder="搜索模型名称或编码" aria-label="搜索模型名称或编码" />
        </label>
      </header>

      <div v-if="loading" class="state" role="status">正在加载模型目录…</div>
      <div v-else-if="failed" class="state" role="alert">
        模型目录暂时无法加载。<button @click="load">重新加载</button>
      </div>
      <div v-else-if="!models.length" class="state" role="status">暂无公开模型</div>
      <template v-else>
        <div class="filters" role="group" aria-label="筛选模型类型">
          <button v-for="tab in tabs" :key="tab.key" :aria-pressed="selected === tab.key" @click="selected = tab.key">
            {{ tab.label }}<small>{{ tab.count }}</small>
          </button>
        </div>
        <template v-if="hasVideo && !mockEnabled">
          <p v-if="pricesLoading" role="status">正在加载视频价格…</p>
          <p v-else-if="pricesFailed" class="notice" role="alert">
            视频价格暂时无法加载。<button @click="loadPrices">重试</button>
          </p>
          <VideoPriceComparison v-else-if="groups.length && prices" :groups="groups" :point-value="prices.point_value_cny" />
        </template>
        <h2 v-if="groups.length && cards.length" class="more">其他模型</h2>
        <ul v-if="cards.length" aria-label="模型列表">
          <li v-for="model in cards" :key="model.code" :class="category(model.model_type).key">
            <div class="kind">
              <component :is="category(model.model_type).icon" aria-hidden="true" />
              {{ category(model.model_type).label }}
              <span v-if="model.model_type === 'video' && prices">· 暂未公布价格</span>
            </div>
            <h2 translate="no">{{ crbDisplayText(model.name) }}</h2>
            <code translate="no">{{ crbDisplayText(model.code) }}</code>
          </li>
        </ul>
        <div v-if="!visible.length" class="state" role="status">
          没有符合条件的模型。<button @click="query = ''; selected = ''">清除筛选</button>
        </div>
      </template>
    </main>
  </div>
</template>

<script setup lang="ts">
import { crbDisplayText } from '@hidata/frontend-sdk/model-display'
import { computed, onMounted, ref } from 'vue'
import { ArrowLeft, ArrowRight, ChatDotRound, Grid, Headset, Picture, Search, VideoCamera } from '@element-plus/icons-vue'
import { workspaceTheme } from '@/shared/lib/workspace-theme'
import { mockEnabled } from '@/shared/config/runtime'
import { workspaceUrl } from '@/shared/lib/workspace-navigation'
import { fetchPublicModels, searchModels, type PublicModel } from './public-models'
import VideoPriceComparison from './VideoPriceComparison.vue'
import { fetchVideoPrices, groupVideoPrices, type VideoPrices } from './video-prices'

const categories = [
  { key: 'video', label: '视频', icon: VideoCamera },
  { key: 'image', label: '图像', icon: Picture },
  { key: 'text', label: '文本', icon: ChatDotRound },
  { key: 'audio', label: '音频', icon: Headset },
]
const other = { key: 'other', label: '其他', icon: Grid }
const category = (type: string) => categories.find(item => item.key === type) ?? other
const models = ref<PublicModel[]>([])
const query = ref('')
const selected = ref('')
const loading = ref(true)
const failed = ref(false)
const prices = ref<VideoPrices | null>(null)
const pricesLoading = ref(false)
const pricesFailed = ref(false)
const matches = computed(() => searchModels(models.value, query.value))
const visible = computed(() => selected.value
  ? matches.value.filter(model => category(model.model_type).key === selected.value)
  : matches.value)
const hasVideo = computed(() => visible.value.some(model => model.model_type === 'video'))
const groups = computed(() => groupVideoPrices(visible.value, prices.value?.items ?? []))
const cards = computed(() => {
  const priced = new Set(groups.value.map(group => group.model.code))
  return visible.value.filter(model => !priced.has(model.code))
})
const tabs = computed(() => [
  { key: '', label: '全部', count: matches.value.length },
  ...[...categories, other]
    .filter(item => models.value.some(model => category(model.model_type) === item))
    .map(item => ({ ...item, count: matches.value.filter(model => category(model.model_type) === item).length })),
])

async function loadPrices() {
  pricesLoading.value = true
  pricesFailed.value = false
  try {
    prices.value = await fetchVideoPrices()
  } catch {
    pricesFailed.value = true
  } finally {
    pricesLoading.value = false
  }
}

async function load() {
  loading.value = true
  failed.value = false
  try {
    models.value = mockEnabled ? [
      { code: 'redbearhub-happywan', name: 'HappyWan', model_type: 'video' },
      { code: 'redbearhub-kling-image-4.0', name: '可灵 4.0', model_type: 'image' },
      { code: 'redbearhub-qwen3.6-flash', name: 'Qwen 3.6 Flash', model_type: 'text' },
    ] : await fetchPublicModels()
    if (!mockEnabled && models.value.some(model => model.model_type === 'video')) void loadPrices()
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<style scoped>
:global(body) { margin: 0; }
.catalog {
  --page: #090909; --text: #f3f3f3; --muted: #a0a0a4; --line: #ffffff20; --panel: #ffffff08;
  min-height: 100dvh; color-scheme: dark; color: var(--text);
  background: radial-gradient(ellipse 68% 390px at 60% 0, #9674ff16, transparent), var(--page);
  font: 14px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}
.catalog[data-theme="light"] {
  --page: #f7f7f7; --text: #242424; --muted: #65656b; --line: #0000001c; --panel: #fff;
  color-scheme: light;
}
.catalog * { box-sizing: border-box; }
nav, main { width: min(1180px, 90%); margin: auto; }
nav, header, .filters, a, .search, .kind, button { display: flex; align-items: center; gap: 9px; }
nav, header { justify-content: space-between; }
nav { padding: 22px 0; }
a, button { color: inherit; text-decoration: none; transition: opacity .15s; }
a:hover, button:hover { opacity: .76; }
.canvas { padding: 9px 17px; border-radius: 22px; background: var(--text); color: var(--page); font-weight: 600; }
svg { width: 17px; height: 17px; flex-shrink: 0; }
main { padding: clamp(24px, 5vw, 70px) 0 80px; }
header { gap: 22px; align-items: end; flex-wrap: wrap; }
h1, h2, p, ul { margin: 0; }
h1 { font-size: clamp(32px, 4vw, 46px); line-height: 1.24; letter-spacing: -.03em; }
p { color: var(--muted); margin-top: 12px; }
.search { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 0 15px; width: min(340px, 100%); color: var(--muted); }
.search:focus-within { outline: 2px solid #bba0ff; }
input { flex: 1; min-width: 0; padding: 12px 0; background: none; border: 0; outline: 0; font: inherit; color: var(--text); }
input::placeholder { color: var(--muted); }
.filters { margin: 34px 0 22px; flex-wrap: wrap; }
button { border: 0; padding: 8px 15px; background: transparent; font: inherit; color: var(--muted); cursor: pointer; border-radius: 20px; }
button[aria-pressed="true"] { background: var(--text); color: var(--page); }
small { font-variant-numeric: tabular-nums; opacity: .85; }
ul { list-style: none; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 270px), 1fr)); gap: 16px; }
li { background: var(--panel); border: 1px solid var(--line); padding: 22px; border-radius: 18px; overflow-wrap: anywhere; }
.video { --accent: #b795ff; }
.image { --accent: #51d7ba; }
.audio { --accent: #ffac68; }
.text { --accent: #76afff; }
.kind { color: var(--muted); font-size: 13px; }
.kind svg { color: color-mix(in srgb, var(--accent, var(--text)) 70%, var(--text)); }
h2 { font-size: 17px; font-weight: 600; margin: 16px 0 5px; }
code { font-size: 12px; color: var(--muted); user-select: all; }
.state { text-align: center; padding: 90px 0; color: var(--muted); }
.more { margin: 32px 0 16px; font-size: 21px; }
.notice, p[role="status"] { margin-bottom: 14px; }
.state button, .notice button { display: inline; color: var(--text); text-decoration: underline; }
@media (max-width: 680px) {
  .search { width: 100%; }
  input { font-size: 16px; }
  .filters { margin: 22px 0 16px; gap: 4px; }
  button { padding: 7px 10px; gap: 5px; }
  li { padding: 17px; }
  h2 { margin-top: 10px; }
}
</style>
