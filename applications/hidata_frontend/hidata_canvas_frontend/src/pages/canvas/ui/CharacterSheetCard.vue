<script setup lang="ts">
defineProps<{
  name: string;
  url: string;
  voiceUrl?: string;
  status: string;
  error?: string;
}>();
defineEmits<{ preview: [] }>();
const panels = ["头像", "全身图", "表情", "转面板"];
</script>

<template>
  <section class="character-board" :aria-label="name + ' 多视图'">
    <template v-if="url && status === 'succeeded'">
      <figure v-for="(panel, i) in panels" :key="panel">
        <figcaption>{{ name }} · {{ panel }}</figcaption>
        <svg
          :viewBox="i === 3 ? '0 44 100 56' : (i * 100) / 3 + ' 0 33.333333 44'"
          @dblclick.stop="$emit('preview')"
          role="img"
          :aria-label="panel"
        >
          <image
            :href="url"
            width="100"
            height="100"
            preserveAspectRatio="none"
          />
        </svg>
      </figure>
      <label v-if="voiceUrl"
        >{{ name }} · 音色
        <audio
          controls
          :src="voiceUrl"
          preload="none"
          @pointerdown.stop
          @click.stop
        />
      </label>
    </template>
    <p v-else role="status">
      {{
        status === "failed"
          ? error || "多视图生成失败，可在角色库重试"
          : "Image2 正在生成角色多视图…"
      }}
    </p>
  </section>
</template>
<style scoped>
.character-board {
  box-sizing: border-box;
  width: 560px;
  min-height: 634px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  align-content: start;
  padding: 18px;
  border: 1px solid #414141;
  border-radius: 18px;
  background: #292929;
  color: #c6c6c6;
}
figure {
  margin: 0;
  min-width: 0;
}
figure:last-of-type,
label,
p {
  grid-column: 1/-1;
}
figcaption,
label {
  font-size: 13px;
  line-height: 24px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
svg {
  width: 100%;
  display: block;
  border-radius: 10px;
  overflow: hidden;
  background: white;
}
audio {
  display: block;
  width: 320px;
  max-width: 100%;
}
</style>
