<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import type { CanvasNode } from "../../../entities/canvas/model/types";
import {
  assetLibraryApi,
  type LibraryAsset,
} from "../../../features/canvas/api/asset-library-api";
import {
  getNodeCanvasThumbnailUrl,
  getNodeOutputUrl,
} from "../../../features/canvas/model/media-presentation";
const props = defineProps<{
  nodes: CanvasNode[];
  canvasFirst: boolean;
  disabled: boolean;
}>();
export type PortraitSource = { name: string; url: string; nodeId?: string };
const emit = defineEmits<{ cancel: []; select: [source: PortraitSource] }>();
const tabs = ["当前画布", "生成历史", "我保存的", "我上传的"] as const;
const tab = ref<(typeof tabs)[number]>(
    props.canvasFirst ? "当前画布" : "生成历史",
  ),
  selected = ref("");
const assets = ref<LibraryAsset[]>([]),
  page = ref(0),
  total = ref(0),
  loading = ref(false),
  error = ref("");
let request: AbortController | undefined;
const entries = computed(() =>
  tab.value === "当前画布"
    ? props.nodes.map((n) => ({
        key: n.id,
        name: n.name || "未命名图片",
        thumb: getNodeCanvasThumbnailUrl(n),
        url: String(getNodeOutputUrl(n)),
        nodeId: n.id,
      }))
    : assets.value
        .filter((a) => a.kind === "image" && a.url)
        .map((a) => ({
          key: String(a.id),
          name: a.name || "未命名图片",
          thumb: a.thumbnail_url || a.url,
          url: a.url,
        })),
);
const current = computed(() =>
  entries.value.find((e) => e.key === selected.value),
);
async function load() {
  if (tab.value === "当前画布" || loading.value) return;
  const abort = new AbortController();
  request = abort;
  loading.value = true;
  error.value = "";
  try {
    const params = new URLSearchParams({
      kind: "image",
      page: String(page.value + 1),
      page_size: "48",
      sort: "newest",
    });
    if (tab.value === "我保存的") params.set("favorite", "true");
    else
      params.set("source", tab.value === "我上传的" ? "upload" : "generated");
    const result = await assetLibraryApi.list(params, abort.signal);
    if (!abort.signal.aborted) {
      assets.value.push(...result.records);
      total.value = result.total;
      page.value++;
    }
  } catch (e) {
    if (!abort.signal.aborted)
      error.value = e instanceof Error ? e.message : "资产加载失败，请重试";
  } finally {
    if (request === abort) loading.value = false;
  }
}
watch(
  tab,
  () => {
    request?.abort();
    loading.value = false;
    selected.value = "";
    assets.value = [];
    page.value = total.value = 0;
    error.value = "";
    void load();
  },
  { immediate: true },
);
onBeforeUnmount(() => request?.abort());
</script>
<template>
  <div class="role-picker">
    <header class="role-gallery__header">
      <h2>资产库</h2>
      <button
        class="role-close"
        aria-label="关闭资产库"
        @click="emit('cancel')"
      >
        ×
      </button>
    </header>
    <nav class="role-source-tabs" aria-label="图片来源">
      <button
        v-for="t in tabs"
        :key="t"
        :aria-pressed="tab === t"
        @click="tab = t"
      >
        {{ t }}
      </button>
    </nav>
    <div class="role-picker__body">
      <div v-if="entries.length" class="role-picker__grid">
        <button
          v-for="e in entries"
          :key="e.key"
          :aria-pressed="e.key === selected"
          @click="selected = e.key"
        >
          <img :src="e.thumb" alt="" loading="lazy" /><span>{{ e.name }}</span>
        </button>
      </div>
      <p v-if="error" role="alert">
        {{ error }} <button @click="load">重试</button>
      </p>
      <p v-else-if="loading" role="status">正在读取图片…</p>
      <p v-else-if="!entries.length">
        {{ tab === "当前画布" ? "当前画布暂无可用图片" : "暂无图片" }}
      </p>
      <button
        v-else-if="tab !== '当前画布' && assets.length < total"
        class="character-button"
        @click="load"
      >
        加载更多
      </button>
    </div>
    <footer class="role-gallery__footer">
      <button class="character-button" @click="emit('cancel')">取消</button
      ><button
        class="role-primary"
        :disabled="!current || disabled"
        @click="current && emit('select', current)"
      >
        确认选择
      </button>
    </footer>
  </div>
</template>
