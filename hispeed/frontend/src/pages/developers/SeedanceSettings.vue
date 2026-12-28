<template>
  <div class="sd-settings" role="group" aria-label="视频规格">
    <p v-if="reuse" class="sd-note">
      时长、比例和音频沿用样片。请选择正式成片的分辨率。
    </p>
    <template v-else>
      <div class="sd-heading">
        <strong>时长</strong>
        <span v-if="editing" class="sd-note">跟随原视频</span>
        <div v-else class="sd-track sd-mode" role="group" aria-label="时长模式">
          <button
            type="button"
            :aria-pressed="!automatic"
            @click="set('duration', manual)"
          >
            手动
          </button>
          <button
            type="button"
            :aria-pressed="automatic"
            @click="set('duration', -1)"
          >
            自动
          </button>
        </div>
      </div>
      <p v-if="automatic && !editing" class="sd-note">
        模型决定时长，按 30 秒预留积分，完成后按实际用量结算。
      </p>
      <div v-else-if="!editing" class="sd-duration">
        <input
          type="range"
          min="4"
          max="30"
          step="1"
          :value="manual"
          aria-label="时长滑块"
          :aria-valuetext="manual + ' 秒'"
          @input="changeDuration"
        />
        <div class="sd-step">
          <button
            type="button"
            aria-label="减少一秒"
            :disabled="manual <= 4"
            @click="set('duration', manual - 1)"
          >
            −
          </button>
          <input
            type="number"
            aria-label="视频时长（秒）"
            min="4"
            max="30"
            step="1"
            :value="values.duration"
            required
            @input="changeDuration"
          />
          <span>秒</span>
          <button
            type="button"
            aria-label="增加一秒"
            :disabled="manual >= 30"
            @click="set('duration', manual + 1)"
          >
            +
          </button>
        </div>
      </div>
      <div class="sd-heading">
        <strong>宽高比</strong>
        <span v-if="followsSource" class="sd-note">跟随首帧或原视频</span>
        <button
          v-else
          class="sd-adapt"
          type="button"
          :aria-pressed="values.ratio === 'adaptive'"
          @click="set('ratio', 'adaptive')"
        >
          自适应
        </button>
      </div>
      <div
        v-if="!followsSource"
        class="sd-track sd-ratios"
        role="group"
        aria-label="宽高比"
      >
        <button
          v-for="[w, h] in ratios"
          :key="w + ':' + h"
          type="button"
          :aria-pressed="values.ratio === w + ':' + h"
          @click="set('ratio', w + ':' + h)"
        >
          <span aria-hidden="true"
            ><i
              :style="{
                width: Math.min(23, (20 * w) / h) + 'px',
                aspectRatio: w + '/' + h,
              }"
          /></span>
          {{ w }}:{{ h }}
        </button>
      </div>
    </template>
    <div class="sd-heading">
      <strong>分辨率</strong>
      <span v-if="values.draft" class="sd-note">样片仅支持 480p</span>
    </div>
    <div class="sd-track" role="group" aria-label="分辨率">
      <button
        v-for="size in sizes"
        :key="size"
        type="button"
        :disabled="
          reuse
            ? !['1080p', '4k'].includes(size)
            : !!values.draft && size !== '480p'
        "
        :aria-pressed="values.resolution === size"
        @click="set('resolution', size)"
      >
        {{ size === "4k" ? "4K" : size }}
      </button>
    </div>
    <div class="sd-bottom">
      <div v-for="[key, label] in switches" :key="key" class="sd-switch">
        <strong>{{ label }}</strong>
        <div class="sd-track" role="group" :aria-label="label">
          <button
            v-for="on in [true, false]"
            :key="String(on)"
            type="button"
            :aria-pressed="values[key] === on"
            @click="set(key, on)"
          >
            {{ on ? "开启" : "关闭" }}
          </button>
        </div>
      </div>
      <div class="sd-switch">
        <strong>格式</strong>
        <div class="sd-track" role="group" aria-label="输出格式">
          <button
            v-for="format in ['mp4', 'mov']"
            :key="format"
            type="button"
            :aria-pressed="values.output_format === format"
            @click="set('output_format', format)"
          >
            {{ format.toUpperCase() }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";

const props = defineProps<{
  values: Record<string, unknown>;
  followsSource: boolean;
}>();
const emit = defineEmits<{
  change: [name: string, value: number | boolean | string];
}>();
const set = (name: string, value: number | boolean | string) =>
  emit("change", name, value);
const ratios = [
  [16, 9],
  [9, 16],
  [1, 1],
  [4, 3],
  [3, 4],
  [21, 9],
] as const;
const sizes = ["480p", "720p", "1080p", "4k"];
const reuse = computed(() => Boolean(props.values.draft_task_id));
const editing = computed(
  () => props.values.omni_reference_task_type === "edit",
);
const automatic = computed(() => props.values.duration === -1);
const switches = computed(() => {
  const items: [string, string][] = [["return_last_frame", "返回尾帧"]];
  if (!reuse.value) items.unshift(["generate_audio", "音频"]);
  return items;
});
const manual = ref(5);
watch(
  () => props.values.duration,
  (value) => {
    if (typeof value === "number" && value >= 4 && value <= 30)
      manual.value = value;
  },
  { immediate: true },
);
function changeDuration(event: Event) {
  const field = event.target as HTMLInputElement;
  set("duration", field.value === "" ? "" : field.valueAsNumber);
}
</script>

<style scoped>
.sd-settings {
  display: grid;
  gap: 9px;
  container-type: inline-size;
}
.sd-heading,
.sd-duration,
.sd-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.sd-heading:not(:first-child),
.sd-bottom {
  margin-top: 5px;
}
.sd-heading {
  min-height: 24px;
}
strong {
  font-size: 13px;
  font-weight: 600;
}
.sd-track,
.sd-step {
  display: flex;
  align-items: stretch;
  background: var(--ws-control-bg);
  padding: 3px;
  border-radius: 10px;
  gap: 2px;
}
button {
  flex: 1;
  min-width: 0;
  padding: 0 4px;
  background: transparent;
  color: var(--ws-muted);
  border: 1px solid transparent;
  border-radius: 7px;
  min-height: 32px;
  font-size: 12px;
  font-weight: 550;
}
button:hover:not(:disabled) {
  background: var(--ws-control-hover);
  color: var(--ws-ink);
}
button[aria-pressed="true"] {
  background: #414146;
  border-color: var(--ws-line);
  color: white;
  box-shadow: var(--ws-shadow-xs);
}
.sd-adapt {
  flex: none;
  padding: 0 10px;
  min-height: 26px;
  border-color: var(--ws-line-strong);
}
.sd-mode {
  min-width: 134px;
}
.sd-mode button {
  min-height: 26px;
}
.sd-note {
  font-size: 12px;
  color: var(--ws-muted);
}
.sd-duration input[type="range"] {
  min-width: 0;
  flex: 1;
  accent-color: var(--ws-lime);
  padding: 0;
  border: none;
  background: transparent;
  cursor: pointer;
}
.sd-step {
  align-items: center;
  flex: none;
  gap: 0;
}
.sd-step span {
  font-size: 12px;
  color: var(--ws-muted);
}
.sd-step button {
  min-width: 30px;
  font-size: 17px;
}
.sd-step input[type="number"] {
  appearance: textfield;
  background: transparent;
  font-size: 15px;
  padding: 0;
  text-align: center;
  width: 30px;
  height: 30px;
  border: none;
  font-variant-numeric: tabular-nums;
}
.sd-step input::-webkit-inner-spin-button,
.sd-step input::-webkit-outer-spin-button {
  appearance: none;
  margin: 0;
}
.sd-ratios button {
  display: grid;
  justify-items: center;
  padding: 7px 0 5px;
  gap: 4px;
  font-size: 11px;
}
.sd-ratios span {
  height: 22px;
  display: grid;
  place-items: center;
}
.sd-ratios i {
  border: 1.5px solid currentColor;
  border-radius: 3px;
}
.sd-ratios button[aria-pressed="true"] i {
  border-color: var(--ws-lime);
}
.sd-switch {
  flex: 1;
  display: grid;
  min-width: 0;
  gap: 8px;
}
.sd-bottom {
  gap: 8px;
}
@container (max-width: 330px) {
  .sd-bottom {
    flex-wrap: wrap;
  }
  .sd-switch {
    flex-basis: 42%;
  }
  .sd-ratios button {
    font-size: 10px;
  }
}
</style>
