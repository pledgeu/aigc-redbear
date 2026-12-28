<template>
  <div class="dev-explore-top">
    <label class="dev-explore-search">
      <Search />
      <input
        v-model.trim="search"
        aria-label="筛选模型"
        placeholder="快速搜索模型，按名称、ID 或任务能力查找最适合您需求的模型…"
        type="search"
      />
      <button
        v-if="search"
        type="button"
        class="dev-clear-input"
        aria-label="清空搜索"
        @click="search = ''"
      >
        ×
      </button>
    </label>

    <div class="dev-chip-row" role="group" aria-label="按任务能力筛选">
      <button
        type="button"
        class="dev-filter-chip"
        :class="{ active: !taskFilter }"
        @click="taskFilter = ''"
      >
        全部任务
      </button>
      <button
        v-for="item in taskChips"
        :key="item.value"
        type="button"
        class="dev-filter-chip"
        :class="{ active: taskFilter === item.value }"
        @click="taskFilter = taskFilter === item.value ? '' : item.value"
      >
        {{ item.en }} · {{ item.zh }}
      </button>
    </div>
  </div>

  <div class="dev-explore-layout">
    <aside class="dev-explore-sidebar" aria-label="模型类别筛选">
      <h3>类别</h3>
      <div class="dev-category-list">
        <button
          type="button"
          class="dev-category-btn"
          :class="{ active: !modality }"
          @click="setModality('')"
        >
          <span class="dev-cat-arrow">▸</span>
          <span>全部</span>
          <small>{{ models.length }}</small>
        </button>
        <button
          v-for="cat in categories"
          :key="cat.key"
          type="button"
          class="dev-category-btn"
          :class="{ active: modality === cat.key }"
          @click="setModality(modality === cat.key ? '' : cat.key)"
        >
          <span class="dev-cat-arrow">▸</span>
          <span>{{ cat.label }}</span>
          <small>{{ cat.count }}</small>
        </button>
      </div>

      <label class="dev-sidebar-check">
        <input v-model="favoritesOnly" type="checkbox" />
        <span>仅看已收藏 ({{ preferences.favorites.length }})</span>
      </label>

      <button
        v-if="hasActiveFilters"
        type="button"
        class="dev-action sm dev-full-btn"
        @click="clearFilters"
      >
        重置筛选
      </button>
    </aside>

    <section class="dev-explore-main" aria-label="模型目录">
      <div class="dev-explore-toolbar">
        <span class="dev-explore-pill">
          {{
            modality
              ? mediaLabels[modality] + "模型"
              : favoritesOnly
                ? "已收藏模型"
                : "所有模型"
          }}
        </span>
        <span class="dev-explore-count">{{ filtered.length }} 个模型</span>
      </div>

      <p class="dev-panel-description">
        HiSpeed 专注图片、视频与音频模型接入。文本模型请前往
        <a href="https://openhirouter.com">OpenHiRouter ↗</a>。
      </p>
      <p v-if="catalog.loading.value" class="dev-empty">正在加载模型…</p>
      <p v-else-if="catalog.error.value" class="dev-alert" role="alert">
        {{ catalog.error.value }}
        <button type="button" @click="catalog.refresh">重试</button>
      </p>
      <ModelTiles v-else-if="filtered.length" :items="filtered" />
      <div v-else class="dev-empty-box">
        <p>
          {{
            hasActiveFilters
              ? "没有匹配当前筛选条件的模型。"
              : "当前账号暂无已发布的模型。"
          }}
        </p>
        <button
          v-if="hasActiveFilters"
          type="button"
          class="dev-action sm"
          @click="clearFilters"
        >
          清除筛选条件
        </button>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Search } from "@element-plus/icons-vue";
import { useWorkspace } from "./workspace";
import { mediaLabels, catalogCategory } from "./capabilities";
import { isTextModel } from "./model-access";
import ModelTiles from "./ModelTiles.vue";

const { catalog, models, preferences } = useWorkspace();
const route = useRoute();
const router = useRouter();

const search = ref("");
const modality = ref("");
const taskFilter = ref("");
const favoritesOnly = ref(false);

const taskChips = [
  { value: "text_to_video", en: "Text to Video", zh: "文生视频" },
  { value: "image_to_video", en: "Image to Video", zh: "图生视频" },
  { value: "text_to_image", en: "Text to Image", zh: "文生图" },
  { value: "image_to_image", en: "Image Editing", zh: "图生图" },
  { value: "text_to_audio", en: "Text to Audio", zh: "语音音频" },
  { value: "text_to_text", en: "Text & Data", zh: "文本模型" },
];

const categories = computed(() =>
  (["image", "video", "audio", "text"] as const).map((key) => ({
    key,
    label: mediaLabels[key] || key,
    count: models.value.filter((item) => catalogCategory(item) === key).length,
  })),
);

watch(
  () => [route.query.q, route.query.modality],
  () => {
    search.value = typeof route.query.q === "string" ? route.query.q : "";
    modality.value =
      typeof route.query.modality === "string" &&
      ["image", "audio", "video", "text"].includes(route.query.modality)
        ? route.query.modality
        : "";
  },
  { immediate: true },
);

function setModality(next: string) {
  modality.value = next;
  router.replace({
    query: { ...route.query, modality: next || undefined },
  });
}

const hasActiveFilters = computed(() =>
  Boolean(
    search.value || modality.value || taskFilter.value || favoritesOnly.value,
  ),
);

function clearFilters() {
  search.value = "";
  modality.value = "";
  taskFilter.value = "";
  favoritesOnly.value = false;
  router.replace({
    query: { ...route.query, q: undefined, modality: undefined },
  });
}

const filtered = computed(() =>
  models.value.filter(
    (model) =>
      (!modality.value || catalogCategory(model) === modality.value) &&
      (!taskFilter.value ||
        (model.task_type === taskFilter.value &&
          (taskFilter.value !== "text_to_text" || isTextModel(model)))) &&
      (!favoritesOnly.value ||
        preferences.value.favorites.includes(model.id)) &&
      (model.name + " " + model.id + " " + (model.description || ""))
        .toLowerCase()
        .includes(search.value.toLowerCase()),
  ),
);
</script>
