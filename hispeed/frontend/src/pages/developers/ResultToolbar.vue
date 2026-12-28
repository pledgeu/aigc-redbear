<template>
  <div class="dev-result-tools" role="group" aria-label="结果操作">
    <button
      type="button"
      class="dev-icon-button"
      title="刷新任务状态（不重新生成）"
      aria-label="刷新任务状态"
      :disabled="!task || refreshing"
      @click="$emit('refresh')"
    >
      <Refresh />
    </button>
    <button
      type="button"
      class="dev-icon-button"
      title="下载当前结果"
      aria-label="下载当前结果"
      :disabled="!available || downloading"
      @click="download"
    >
      <Download />
    </button>
    <a
      v-if="available && output"
      class="dev-icon-button"
      :href="output.url"
      target="_blank"
      rel="noopener noreferrer"
      title="打开原文件"
      aria-label="打开原文件"
      ><TopRight
    /></a>
    <button
      v-else
      class="dev-icon-button"
      type="button"
      disabled
      aria-label="打开原文件"
    >
      <TopRight />
    </button>
    <button
      type="button"
      class="dev-icon-button"
      title="全屏预览"
      aria-label="全屏预览"
      :disabled="
        !available || !output || !['image', 'video'].includes(output.type)
      "
      @click="openPreview"
    >
      <FullScreen />
    </button>
    <select
      v-if="task && task.outputs.length > 1"
      v-model="selected"
      aria-label="选择操作的结果"
    >
      <option
        v-for="(out, index) in task.outputs"
        :key="out.file_id"
        :value="index"
      >
        {{ frame ? (out === frame ? "尾帧" : "视频") : "结果 " + (index + 1) }}
      </option>
    </select>
    <span v-if="error" class="dev-error" role="alert">{{ error }}</span>
    <dialog
      ref="dialog"
      class="dev-result-fullscreen"
      @click.self="dialog?.close()"
      @close="previewOpen = false"
    >
      <button
        type="button"
        class="dev-action"
        autofocus
        @click="dialog?.close()"
      >
        关闭预览 ×
      </button>
      <img
        v-if="previewOpen && output?.type === 'image'"
        :src="output.url"
        alt="生成图片全屏预览"
      />
      <video
        v-else-if="previewOpen && output?.type === 'video'"
        :src="output.url"
        :poster="frame?.url"
        preload="metadata"
        aria-label="生成视频全屏预览"
        controls
        playsinline
      />
    </dialog>
  </div>
</template>
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import {
  Refresh,
  Download,
  TopRight,
  FullScreen,
} from "@element-plus/icons-vue";
import { type Generation } from "./api";
import { lastFrame } from "./output-preview";
import { downloadOutput, downloadResults } from "./downloads";
const props = defineProps<{
  task: Generation | null;
  ready: boolean;
  refreshing?: boolean;
  videoPlayer?: (url: string) => HTMLVideoElement | undefined;
}>();
defineEmits<{ refresh: [] }>();
const selected = ref(0),
  previewOpen = ref(false),
  downloading = ref(false),
  error = ref(""),
  dialog = ref<HTMLDialogElement | null>(null);
const output = computed(() => props.task?.outputs[selected.value]);
const frame = computed(() => props.task && lastFrame(props.task));
const available = computed(
  () =>
    props.ready &&
    props.task?.status === "succeeded" &&
    Boolean(output.value || props.task?.text_outputs?.length),
);
let controller: AbortController | null = null;
async function openPreview() {
  const out = output.value;
  if (out?.type === "video") {
    // Keep time, sound and buffering on the original player where supported.
    const player = props.videoPlayer?.(out.url);
    if (player?.requestFullscreen && !player.error) {
      try {
        await player.requestFullscreen();
        return;
      } catch {
        if (output.value?.url !== out.url) return;
      }
    }
    player?.pause();
  }
  previewOpen.value = true;
  dialog.value?.showModal();
}
function reset() {
  previewOpen.value = false;
  controller?.abort();
  controller = null;
  downloading.value = false;
  selected.value = 0;
  error.value = "";
  dialog.value?.close();
}
watch(() => props.task?.task_id, reset);
onBeforeUnmount(reset);
async function download() {
  const task = props.task,
    out = output.value;
  if (!task || !available.value || downloading.value) return;
  const request = new AbortController();
  controller = request;
  downloading.value = true;
  error.value = "";
  try {
    if (out) await downloadOutput(task.task_id, out, request.signal);
    else {
      const result = await downloadResults([task], request.signal, () => {});
      if (!request.signal.aborted) error.value = result.error;
    }
  } catch (e) {
    if (!request.signal.aborted)
      error.value = e instanceof Error ? e.message : "下载失败";
  } finally {
    if (controller === request) {
      downloading.value = false;
      controller = null;
    }
  }
}
</script>
