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
        :data-modality="model.modality"
        tabindex="-1"
        aria-hidden="true"
      >
        <img
          v-if="model.modality !== 'audio'"
          :src="thumbFor(model, idx)"
          alt=""
          loading="lazy"
        />
        <div v-else class="dev-audio-visual">
          <span v-for="bar in 7" :key="bar"></span>
        </div>
        <span v-if="!compact" class="dev-thumb-badge">{{
          taskLabels[model.task_type] || mediaLabels[model.modality] || "AI"
        }}</span>
      </ModelLink>

      <div class="dev-catalog-body">
        <template v-if="compact">
          <div class="dev-compact-head">
            <ModelLink class="dev-compact-title" :model="model">
              <strong>{{ model.name }}</strong>
              <small>{{
                slugTaskLabels[model.task_type] || model.task_type
              }}</small>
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
              <component :is="mediaIcon(model.modality)" />
              {{ englishTaskLabels[model.task_type] || model.task_type }}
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
            <h2>
              <span class="dev-vendor-prefix">{{
                isTextModel(model) ? "OpenHiRouter / " : "hispeed / "
              }}</span
              >{{ model.name }}
            </h2>
            <code v-if="model.id !== model.name">{{ model.id }}</code>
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
import { isTextModel } from "./model-access";
import { artwork } from "./artwork";
import { mediaIcon, mediaLabels, taskLabels } from "./capabilities";
import { useWorkspace } from "./workspace";

defineProps<{ items: Model[]; compact?: boolean }>();
const { preferences, toggleFavorite } = useWorkspace();

const englishTaskLabels: Record<string, string> = {
  text_to_image: "Text to Image",
  image_to_image: "Image Editing",
  text_to_audio: "Text to Audio",
  text_to_video: "Text to Video",
  image_to_video: "Image to Video",
};

const slugTaskLabels: Record<string, string> = {
  text_to_image: "text-to-image",
  image_to_image: "image-to-image",
  text_to_audio: "text-to-audio",
  text_to_video: "text-to-video",
  image_to_video: "image-to-video",
};

function thumbFor(model: Model, fallbackIndex: number) {
  let hash = fallbackIndex;
  for (let i = 0; i < model.id.length; i++) {
    hash = (hash * 31 + model.id.charCodeAt(i)) >>> 0;
  }
  return artwork[hash % artwork.length]!.image;
}
</script>
