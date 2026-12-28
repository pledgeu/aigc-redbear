<script setup lang="ts">
import { Picture, UploadFilled } from "@element-plus/icons-vue";
import {
  characterPresets,
  type CharacterPreset,
} from "../../../features/canvas/model/character-studio";

defineProps<{ disabled: boolean }>();
defineEmits<{
  upload: [];
  choose: [preset: CharacterPreset];
  canvas: [];
}>();
</script>

<template>
  <section class="character-start" aria-label="添加角色">
    <div class="character-start__content">
      <div class="character-start__upload">
        <div class="character-start__actions">
          <button
            type="button"
            class="character-start__upload-button"
            :disabled="disabled"
            @click="$emit('upload')"
          >
            <UploadFilled aria-hidden="true" />上传角色图片
          </button>
          <button
            type="button"
            class="character-button character-start__canvas-button"
            :disabled="disabled"
            @click="$emit('canvas')"
          >
            <Picture aria-hidden="true" />从画布添加
          </button>
        </div>
        <small>JPG、PNG、WebP · 最大 20 MB</small>
      </div>
      <h3>或从角色模板开始</h3>
      <div class="character-start__presets">
        <button
          v-for="preset in characterPresets"
          :key="preset.image"
          :disabled="disabled"
          type="button"
          :aria-label="'使用模板：' + preset.name"
          @click="$emit('choose', preset)"
        >
          <img :src="preset.thumbnail" alt="" />
          <span>{{ preset.name }}</span>
        </button>
      </div>
      <slot />
    </div>
  </section>
</template>
