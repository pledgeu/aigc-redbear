<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { readTrimSource } from "../../../features/canvas/api/media-trim-source";
import {
  inspectTrimMedia,
  trimMedia,
  validateTrimRange,
  type TrimMediaKind,
  type TrimMediaResult,
} from "../../../features/canvas/model/media-trim";

const props = defineProps<{
  url: string;
  kind: TrimMediaKind;
  title: string;
}>();
const emit = defineEmits<{ close: []; complete: [result: TrimMediaResult] }>();
const player = ref<HTMLMediaElement>();
const dialog = ref<HTMLElement>();
const duration = ref(0),
  start = ref(0),
  end = ref(0),
  progress = ref(0);
const previewUrl = ref(""),
  phase = ref<"loading" | "ready" | "encoding">("loading"),
  error = ref("");
const previewing = ref(false);
let blob: Blob | undefined;
let request = new AbortController();
let disposed = false;
const previousFocus = document.activeElement as HTMLElement | null;
const valid = computed(() => {
  try {
    validateTrimRange(start.value, end.value, duration.value);
    return true;
  } catch {
    return false;
  }
});
const label = computed(() => (props.kind === "video" ? "视频" : "音频"));
const selectionDuration = computed(() =>
  Math.max(0, end.value - start.value)
    .toFixed(3)
    .replace(/0+$/, "")
    .replace(/\.$/, ""),
);
const stopPreview = () => {
  player.value?.pause();
  previewing.value = false;
};
function close() {
  request.abort();
  stopPreview();
  emit("close");
}
function trapFocus(event: KeyboardEvent) {
  if (event.key === "Escape") {
    event.preventDefault();
    close();
    return;
  }
  if (event.key !== "Tab") return;
  const elements = [
    ...(dialog.value?.querySelectorAll<HTMLElement>(
      "button:not(:disabled), input:not(:disabled), video[controls], audio[controls]",
    ) || []),
  ];
  const first = elements[0],
    last = elements.at(-1);
  if (
    event.shiftKey &&
    (document.activeElement === first ||
      document.activeElement === dialog.value)
  ) {
    event.preventDefault();
    last?.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first?.focus();
  }
}
async function load() {
  request.abort();
  request = new AbortController();
  const signal = request.signal;
  phase.value = "loading";
  error.value = "";
  const timeout = window.setTimeout(
    () => request.abort(new Error("素材读取超时，请重试")),
    120_000,
  );
  try {
    const source = await readTrimSource(props.url, signal);
    const seconds = await inspectTrimMedia(source, props.kind);
    signal.throwIfAborted();
    blob = source;
    duration.value = seconds;
    end.value = seconds;
    start.value = 0;
    if (previewUrl.value) URL.revokeObjectURL(previewUrl.value);
    previewUrl.value = URL.createObjectURL(source);
  } catch (cause) {
    if (!disposed)
      error.value =
        cause instanceof Error ? cause.message : "素材读取失败，请重试";
  } finally {
    window.clearTimeout(timeout);
    if (!disposed) phase.value = "ready";
  }
}
function preview() {
  if (!player.value || !valid.value) return;
  player.value.currentTime = start.value;
  previewing.value = true;
  void player.value.play().catch(() => {
    error.value = "浏览器无法播放此素材的预览";
    previewing.value = false;
  });
}
function timeupdate() {
  if (
    previewing.value &&
    player.value &&
    player.value.currentTime >= end.value
  ) {
    stopPreview();
    player.value.currentTime = end.value;
  }
}
async function submit() {
  if (!blob || !valid.value || phase.value !== "ready") return;
  stopPreview();
  phase.value = "encoding";
  progress.value = 0;
  error.value = "";
  request = new AbortController();
  try {
    const result = await trimMedia(blob, {
      kind: props.kind,
      start: start.value,
      end: end.value,
      name: props.title,
      signal: request.signal,
      progress: (value) => {
        progress.value = Math.round(value * 100);
      },
    });
    if (!disposed && !request.signal.aborted) emit("complete", result);
  } catch (cause) {
    if (!disposed && !request.signal.aborted)
      error.value = cause instanceof Error ? cause.message : "裁切失败，请重试";
  } finally {
    if (!disposed) phase.value = "ready";
  }
}
onMounted(() => {
  dialog.value?.focus();
  void load();
});
onBeforeUnmount(() => {
  disposed = true;
  request.abort();
  stopPreview();
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value);
  blob = undefined;
  previousFocus?.focus();
});
</script>

<template>
  <Teleport to="body">
    <div
      class="media-trim-backdrop"
      @pointerdown.stop
      @click.stop
      @wheel.stop
      @keydown.stop="trapFocus"
    >
      <section
        ref="dialog"
        class="media-trim-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="media-trim-title"
        tabindex="-1"
      >
        <header>
          <div>
            <h2 id="media-trim-title">裁切{{ label }}</h2>
            <p>{{ title }}</p>
          </div>
          <button type="button" aria-label="关闭裁切" @click="close">×</button>
        </header>
        <div class="media-trim-preview">
          <video
            v-if="previewUrl && kind === 'video'"
            ref="player"
            :src="previewUrl"
            controls
            playsinline
            @timeupdate="timeupdate"
          />
          <audio
            v-else-if="previewUrl"
            ref="player"
            :src="previewUrl"
            controls
            @timeupdate="timeupdate"
          />
          <p v-else>
            {{ phase === "loading" ? "正在读取素材…" : "素材暂时无法预览" }}
          </p>
        </div>
        <p class="media-trim-hint">
          选择要保留的时间段，裁切后生成新节点，原素材保留。
        </p>
        <fieldset :disabled="phase !== 'ready' || !blob">
          <div class="media-trim-times">
            <label
              >开始时间（秒）<input
                v-model.number="start"
                type="number"
                min="0"
                :max="duration"
                step="0.01"
                @input="stopPreview"
            /></label>
            <label
              >结束时间（秒）<input
                v-model.number="end"
                type="number"
                min="0"
                :max="duration"
                step="0.01"
                @input="stopPreview"
            /></label>
          </div>
          <label class="media-trim-range"
            >起点<input
              v-model.number="start"
              aria-label="裁切起点"
              type="range"
              min="0"
              :max="duration"
              step="0.01"
              @input="stopPreview"
          /></label>
          <label class="media-trim-range"
            >终点<input
              v-model.number="end"
              aria-label="裁切终点"
              type="range"
              min="0"
              :max="duration"
              step="0.01"
              @input="stopPreview"
          /></label>
          <div class="media-trim-summary">
            <span
              >原始 {{ duration.toFixed(3).replace(/\.?0+$/, "") }} 秒 · 保留
              <strong>{{ selectionDuration }} 秒</strong></span
            ><button type="button" :disabled="!valid" @click="preview">
              预览选段
            </button>
          </div>
        </fieldset>
        <p v-if="blob && !valid" role="alert" class="media-trim-error">
          请设置有效范围：0 ≤ 开始时间 &lt; 结束时间 ≤ 原始时长。
        </p>
        <p v-if="error" role="alert" class="media-trim-error">
          {{ error }}
          <button v-if="!blob" type="button" @click="load">重新读取</button>
        </p>
        <div v-if="phase === 'encoding'" role="status">
          <progress :value="progress" max="100" /> 正在裁切 {{ progress }}%
        </div>
        <footer>
          <span>支持小数秒，例如 16 秒裁至 14.5 秒</span
          ><button type="button" @click="close">
            {{ phase === "encoding" ? "取消裁切" : "取消" }}</button
          ><button
            type="button"
            class="primary"
            :disabled="!blob || !valid || phase !== 'ready'"
            @click="submit"
          >
            裁切并返回画布
          </button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.media-trim-backdrop {
  position: fixed;
  inset: 0;
  z-index: 3200;
  display: grid;
  place-items: center;
  padding: 20px;
  background: #080d19b3;
}
.media-trim-dialog {
  width: min(640px, 100%);
  max-height: 90dvh;
  overflow: auto;
  padding: 24px;
  border: 1px solid #dce3ef;
  border-radius: 20px;
  background: #fff;
  color: #253047;
  box-shadow: 0 24px 100px #0005;
  font:
    14px/1.5 system-ui,
    sans-serif;
}
header,
footer,
.media-trim-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
h2 {
  margin: 0;
  font-size: 20px;
}
header p {
  margin: 4px 0 16px;
  color: #67738a;
  overflow-wrap: anywhere;
}
button {
  border: 1px solid #dce3ef;
  border-radius: 8px;
  padding: 8px 12px;
  background: #f7f9fc;
  color: inherit;
  cursor: pointer;
  white-space: nowrap;
}
button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.media-trim-preview {
  display: grid;
  place-items: center;
  min-height: 100px;
  border-radius: 12px;
  overflow: hidden;
  background: #101725;
  color: #fff;
}
video {
  width: 100%;
  max-height: 300px;
}
audio {
  width: 90%;
  margin: 30px 0;
}
.media-trim-hint,
footer span {
  color: #67738a;
  font-size: 12px;
}
fieldset {
  border: 0;
  padding: 0;
  margin: 20px 0;
  min-width: 0;
}
.media-trim-times {
  display: flex;
  gap: 20px;
  margin-bottom: 16px;
}
.media-trim-times label {
  flex: 1;
  min-width: 0;
}
input[type="number"] {
  display: block;
  box-sizing: border-box;
  width: 100%;
  margin-top: 6px;
  padding: 10px;
  border: 1px solid #dce3ef;
  border-radius: 8px;
  font: inherit;
}
.media-trim-range {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 10px 0;
}
input[type="range"] {
  flex: 1;
  accent-color: #6261ee;
  min-width: 0;
}
.media-trim-summary {
  margin-top: 18px;
}
.media-trim-summary strong {
  color: #5451ce;
}
.media-trim-error {
  color: #ba3232;
}
progress {
  width: 65%;
  accent-color: #6261ee;
}
footer {
  flex-wrap: wrap;
  border-top: 1px solid #edf0f5;
  padding-top: 18px;
}
footer span {
  flex: 1;
}
.primary {
  color: #fff;
  background: #6261ee;
  border-color: #6261ee;
}
@media (max-width: 480px) {
  .media-trim-dialog {
    padding: 16px;
  }
  footer span {
    flex-basis: 100%;
  }
}
</style>
