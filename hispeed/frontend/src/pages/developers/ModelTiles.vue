<template>
  <div class="dev-model-grid" :class="{ 'is-compact': compact }">
    <article
      v-for="(model, idx) in items"
      :key="model.id"
      class="dev-card dev-catalog-card"
      :class="{ 'is-compact': compact }"
    >
      <ModelLink
        class="dev-catalog-thumb"
        :model="model"
        :data-modality="mediaCategory(model)"
        tabindex="-1"
        aria-hidden="true"
      >
        <img
          v-if="mediaCategory(model) !== 'audio'"
          :src="thumbFor(model, idx)"
          alt=""
          loading="lazy"
        />
        <div v-else class="dev-audio-visual">
          <span v-for="bar in 7" :key="bar"></span>
        </div>
        <span v-if="!compact" class="dev-thumb-badge">{{
          modelTask(model)
        }}</span>
      </ModelLink>

      <div class="dev-catalog-body">
        <template v-if="compact">
          <div class="dev-compact-head">
            <ModelLink class="dev-compact-title" :model="model">
              <strong>{{ modelPath(model) }}</strong>
              <small>{{ modelTask(model) }}</small>
            </ModelLink>
            <button
              type="button"
              class="dev-icon-button dev-favorite"
              :aria-label="
                (preferences.favorites.includes(model.id)
                  ? '取消收藏 '
                  : '收藏 ') + model.name
              "
              :aria-pressed="preferences.favorites.includes(model.id)"
              @click="toggleFavorite(model.id)"
            >
              <StarFilled
                v-if="preferences.favorites.includes(model.id)"
              /><Star v-else />
            </button>
          </div>
        </template>

        <template v-else>
          <div class="dev-catalog-meta">
            <span class="dev-catalog-type">
              <component :is="mediaIcon(mediaCategory(model))" />
              {{ modelTask(model) }}
            </span>
            <div class="dev-catalog-tools">
              <ModelLink class="dev-catalog-api-chip" :model="model" api>
                {{ isTextModel(model) ? "OpenHiRouter ↗" : "API" }}
              </ModelLink>
              <button
                type="button"
                class="dev-icon-button dev-favorite"
                :aria-label="
                  (preferences.favorites.includes(model.id)
                    ? '取消收藏 '
                    : '收藏 ') + model.name
                "
                :aria-pressed="preferences.favorites.includes(model.id)"
                @click="toggleFavorite(model.id)"
              >
                <StarFilled
                  v-if="preferences.favorites.includes(model.id)"
                /><Star v-else />
              </button>
            </div>
          </div>

          <ModelLink class="dev-catalog-mainlink" :model="model">
            <h2>{{ modelPath(model) }}</h2>
            <p>
              {{
                isTextModel(model)
                  ? "前往 OpenHiRouter 使用文本模型。"
                  : model.description ||
                    `支持通过网页在线试用或统一 REST API 调用 ${model.name}，无冷启动、按实际输入计费。`
              }}
            </p>
          </ModelLink>
        </template>
      </div>
    </article>
  </div>
</template>

<script setup lang="ts">
import { Star, StarFilled } from "@element-plus/icons-vue";
import type { Model } from "./api";
import ModelLink from "./ModelLink.vue";
import {
  isTextModel,
  modelPath,
  modelTask,
  mediaCategory,
} from "./model-access";
import { artwork } from "./artwork";
import { mediaIcon } from "./capabilities";
import { useWorkspace } from "./workspace";

defineProps<{ items: Model[]; compact?: boolean }>();
const { preferences, toggleFavorite } = useWorkspace();

function thumbFor(model: Model, fallbackIndex: number) {
  let hash = fallbackIndex;
  for (let i = 0; i < model.id.length; i++) {
    hash = (hash * 31 + model.id.charCodeAt(i)) >>> 0;
  }
  return artwork[hash % artwork.length]!.image;
}
</script>
