<script setup lang="ts">
import { ref } from "vue";
import {
  createSubtitleMask,
  validateSubtitleRegion,
  type SubtitleRegion,
} from "@/features/canvas/lib/subtitle-mask";
defineProps<{ source: string; busy: boolean; error: string; mock: boolean }>();
const emit = defineEmits<{
  close: [];
  submit: [
    file: File,
    width: number,
    height: number,
    duration: number,
    region: SubtitleRegion,
  ];
}>();
const video = ref<HTMLVideoElement>();
const region = ref<SubtitleRegion>({ x: 0, y: 0, width: 0, height: 0 });
const start = ref<{ x: number; y: number }>();
const width = ref(0);
const height = ref(0);
const duration = ref(0);
const time = ref(0);
const localError = ref("");
function ready() {
  width.value = video.value?.videoWidth || 0;
  height.value = video.value?.videoHeight || 0;
  duration.value = video.value?.duration || 0;
  if (!duration.value || duration.value > 60)
    localError.value = "仅支持不超过60秒的视频";
}
function point(event: PointerEvent) {
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
  return {
    x: Math.max(
      0,
      Math.min(
        width.value,
        Math.round(((event.clientX - rect.left) / rect.width) * width.value),
      ),
    ),
    y: Math.max(
      0,
      Math.min(
        height.value,
        Math.round(((event.clientY - rect.top) / rect.height) * height.value),
      ),
    ),
  };
}
function down(event: PointerEvent) {
  if (!width.value) return;
  start.value = point(event);
  (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
  region.value = { ...start.value, width: 0, height: 0 };
}
function move(event: PointerEvent) {
  if (!start.value) return;
  const end = point(event);
  region.value = {
    x: Math.min(start.value.x, end.x),
    y: Math.min(start.value.y, end.y),
    width: Math.abs(end.x - start.value.x),
    height: Math.abs(end.y - start.value.y),
  };
}
async function submit() {
  try {
    localError.value = "";
    if (!duration.value || duration.value > 60)
      throw new Error("仅支持不超过60秒的视频");
    validateSubtitleRegion(width.value, height.value, region.value);
    emit(
      "submit",
      await createSubtitleMask(width.value, height.value, region.value),
      width.value,
      height.value,
      duration.value,
      { ...region.value },
    );
  } catch (error) {
    localError.value = (error as Error).message;
  }
}
</script>
<template>
  <div class="subtitle-backdrop" @pointerdown.stop @click.stop>
    <section
      role="dialog"
      aria-modal="true"
      aria-label="精准去字幕"
      class="subtitle-dialog"
    >
      <h2>精准去字幕{{ mock ? " · 本地演示" : "" }}</h2>
      <p>
        拖动框选整个视频中字幕出现的区域。白色区域修复，黑色区域保护；最多35%，原音轨保留。遮挡主体时请缩小选区。
      </p>
      <div
        class="subtitle-frame"
        @pointerdown="down"
        @pointermove="move"
        @pointerup="start = undefined"
        @pointercancel="start = undefined"
      >
        <video
          ref="video"
          :src="source"
          preload="metadata"
          muted
          playsinline
          @loadedmetadata="ready"
          @error="localError = '视频无法读取，请检查权限或重新上传'"
        />
        <div
          v-if="region.width && width"
          class="subtitle-selection"
          :style="{
            left: `${(region.x / width) * 100}%`,
            top: `${(region.y / height) * 100}%`,
            width: `${(region.width / width) * 100}%`,
            height: `${(region.height / height) * 100}%`,
          }"
        />
      </div>
      <label
        >预览位置
        <input
          v-model.number="time"
          type="range"
          min="0"
          :max="duration"
          step="0.1"
          @input="video && (video.currentTime = time)"
      /></label>
      <p>
        {{ width }} × {{ height }} · {{ duration.toFixed(1) }}秒 · 选区
        {{ region.width }} × {{ region.height }}
      </p>
      <p v-if="localError || error" role="alert">{{ localError || error }}</p>
      <footer>
        <button
          :disabled="busy"
          @click="region = { x: 0, y: 0, width: 0, height: 0 }"
        >
          清除选区</button
        ><button :disabled="busy" @click="emit('close')">取消</button
        ><button :disabled="busy || !width" @click="submit">
          {{ busy ? "上传蒙版中…" : "创建修复节点" }}
        </button>
      </footer>
      <small
        >创建节点不会提交付费任务。核对后使用节点生成按钮提交；演示模式不会修复视频或扣费。</small
      >
    </section>
  </div>
</template>
<style scoped>
.subtitle-backdrop {
  position: fixed;
  inset: 0;
  z-index: 2500;
  background: #000b;
  display: grid;
  place-items: center;
  padding: 20px;
}
.subtitle-dialog {
  width: min(760px, 100%);
  max-height: 95vh;
  overflow: auto;
  padding: 24px;
  border: 1px solid #4b5563;
  border-radius: 16px;
  color: #eee;
  background: #17191f;
}
.subtitle-frame {
  position: relative;
  width: 100%;
  touch-action: none;
  cursor: crosshair;
  line-height: 0;
}
video {
  width: 100%;
  pointer-events: none;
  display: block;
}
.subtitle-selection {
  position: absolute;
  border: 2px solid white;
  background: #fff7;
  box-sizing: border-box;
  pointer-events: none;
}
footer {
  display: flex;
  gap: 12px;
  justify-content: flex-end;
  margin: 16px 0;
}
button {
  padding: 8px 12px;
  border: 1px solid #777;
  border-radius: 8px;
  background: #303744;
  color: white;
  cursor: pointer;
}
button:disabled {
  opacity: 0.5;
  cursor: wait;
}
input {
  width: 70%;
}
[role="alert"] {
  color: #ffb4a5;
}
</style>
