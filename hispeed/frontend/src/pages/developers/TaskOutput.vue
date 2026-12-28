<template>
  <div class="dev-task-result" :class="{ 'dev-task-result-primary': primary }">
    <div v-if="!primary" class="dev-result-status">
      <span class="dev-status" :data-state="task.status">{{
        statuses[task.status] || task.status
      }}</span>
      <code :title="task.task_id">{{ task.task_id }}</code>
    </div>
    <p v-if="task.error" class="dev-error">
      {{ task.error.message }} <code>{{ task.error.code }}</code>
    </p>
    <p v-if="task.reconciliation_required" class="dev-alert" role="status">
      <template v-if="task.reconciliation_manual_required">
        任务提交结果需要核对，{{ points(task.quoted_points) }}
        积分继续冻结。请联系支持并提供当前任务 ID；核对前请勿重新提交同一请求。
      </template>
      <template v-else>
        任务已受理，结果仍待核对。{{ points(task.quoted_points) }}
        积分继续冻结；确认完成后结算，确认失败后退款。请按当前任务查询进度。
      </template>
    </p>
    <details
      v-if="app && task.input_files?.length"
      :key="task.task_id"
      class="dev-schema-details"
      @toggle="showInputs = ($event.target as HTMLDetailsElement).open"
    >
      <summary>输入素材（{{ task.input_files.length }}）</summary>
      <InputMaterials v-if="showInputs" :app="app" :files="task.input_files" />
    </details>
    <div
      v-if="task.outputs?.length"
      class="dev-outputs"
      :class="{
        'with-video': task.outputs.some((out) => out.type === 'video'),
      }"
      :style="{ '--video-aspect': videoAspect(task) }"
    >
      <figure
        v-for="out in task.outputs"
        :key="task.task_id + ':' + out.file_id"
      >
        <div v-if="out.type === 'image'" class="dev-image-frame">
          <img
            :key="previewVersion.get(out.file_id)"
            :src="out.url"
            :alt="out === frame ? '视频尾帧' : '生成的图片'"
            :loading="primary ? 'eager' : 'lazy'"
            :fetchpriority="primary ? 'high' : 'auto'"
            class="dev-result-image"
            :class="{
              'is-loading': !loaded.has(out.file_id),
              'is-failed': failed.has(out.file_id),
            }"
            @load="loaded.add(out.file_id)"
            @click="loaded.has(out.file_id) && (enlarged = out.url)"
            role="button"
            :tabindex="loaded.has(out.file_id) ? 0 : -1"
            @keydown.enter.prevent="enlarged = out.url"
            @keydown.space.prevent="enlarged = out.url"
            @error="failed.add(out.file_id)"
          />
          <div
            v-if="!loaded.has(out.file_id) && !failed.has(out.file_id)"
            class="dev-image-loading"
            role="status"
          >
            <span class="dev-generation-spinner" aria-hidden="true"></span>
            <span>正在加载结果…</span>
          </div>
          <div
            v-else-if="failed.has(out.file_id)"
            class="dev-image-loading"
            role="alert"
          >
            图片暂时无法预览
            <button
              type="button"
              class="dev-action sm"
              @click="retry(out.file_id)"
            >
              重试
            </button>
          </div>
        </div>
        <OutputVideo
          v-else-if="out.type === 'video'"
          :key="'video-' + previewVersion.get(out.file_id)"
          :src="out.url"
          :poster="frame && !failed.has(frame.file_id) ? frame.url : undefined"
          :lazy="lazy"
          :failed="failed.has(out.file_id)"
          @ready="loaded.add(out.file_id)"
          @error="failed.add(out.file_id)"
          @retry="retry(out.file_id)"
        />
        <audio
          v-else-if="out.type === 'audio' && !rawPcm(out.type)"
          :key="'audio-' + previewVersion.get(out.file_id)"
          :src="out.url"
          controls
          :preload="primary ? 'metadata' : 'none'"
          aria-label="生成的音频"
          @loadedmetadata="loaded.add(out.file_id)"
          @error="failed.add(out.file_id)"
        ></audio>
        <figcaption>
          <template v-if="rawPcm(out.type)">
            <span>原始 PCM 音频，请下载后使用。</span>
            <a
              :href="out.url"
              :download="task.task_id + '-' + out.file_id + '.pcm'"
              >下载 PCM 文件</a
            >
          </template>
          <span
            v-else-if="
              primary && !loaded.has(out.file_id) && !failed.has(out.file_id)
            "
            >正在加载预览…</span
          >
          <template v-else>
            <span v-if="out.type === 'audio' && failed.has(out.file_id)"
              >文件预览加载失败。</span
            >
            <span v-else class="output-kind">{{
              out === frame ? "尾帧" : mediaLabels[out.type] || "文件"
            }}</span>
            <a :href="out.url" target="_blank" rel="noopener noreferrer"
              >打开原文件 ↗</a
            >
            <button
              type="button"
              class="dev-action sm"
              :disabled="downloading.has(out.file_id)"
              @click="download(out)"
            >
              {{ downloading.has(out.file_id) ? "正在下载…" : "下载文件" }}
            </button>
          </template>
          <OutputTransfer
            v-if="task.status === 'succeeded'"
            :task-id="task.task_id"
            :output="out"
          />
        </figcaption>
      </figure>
    </div>
    <div
      v-for="(text, index) in task.text_outputs || []"
      :key="index"
      class="dev-text-output"
    >
      <pre>{{ text.content }}</pre>
      <div class="dev-actions compact">
        <button
          type="button"
          class="dev-action sm"
          @click="saveText(task.task_id, text.content, index)"
        >
          下载文本 / JSON
        </button>
        <OutputTransfer
          v-if="task.status === 'succeeded'"
          :task-id="task.task_id"
          :text="text.content"
          :index="index"
        />
      </div>
    </div>
    <p v-if="downloadError" class="dev-error" role="alert">
      {{ downloadError }}
    </p>
    <dialog
      ref="imageDialog"
      class="dev-image-dialog"
      @click="enlarged = ''"
      @cancel="enlarged = ''"
    >
      <button type="button" aria-label="关闭图片预览" @click="enlarged = ''">
        关闭 ×
      </button>
      <img v-if="enlarged" :src="enlarged" alt="生成图片大图" />
    </dialog>
    <div
      v-if="!task.outputs?.length && !isTerminal(task.status)"
      class="dev-generation-pending"
      role="status"
    >
      <span
        v-if="!task.reconciliation_manual_required"
        class="dev-generation-spinner"
        aria-hidden="true"
      ></span>
      <strong>{{
        task.reconciliation_required
          ? "结果待核对"
          : statuses[task.status] || "生成中"
      }}</strong>
      <span>{{
        task.reconciliation_manual_required
          ? "请联系支持核对当前任务"
          : task.status === "queued"
            ? "任务已受理，等待开始处理。"
            : "模型正在处理，结果将在这里显示。"
      }}</span>
    </div>
    <p
      v-else-if="
        !task.outputs?.length &&
        !task.text_outputs?.length &&
        task.status === 'succeeded'
      "
      class="dev-empty"
    >
      此任务未返回可预览的文件。
    </p>
    <div class="dev-result-meta">
      <span>报价 {{ points(task.quoted_points) }} 积分</span>
      <span>{{
        isTerminal(task.status)
          ? "实扣 " + points(task.charged_points) + " 积分"
          : "待结算"
      }}</span>
      <span v-if="task.billing?.settled && task.billing.capped_at_quote"
        >已按提交报价封顶</span
      >
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch, onBeforeUnmount } from "vue";
import { downloadOutput, downloadText as saveText } from "./downloads";
import { isTerminal, points, statuses, type Generation } from "./api";
import InputMaterials from "./InputMaterials.vue";
import OutputTransfer from "./OutputTransfer.vue";
import OutputVideo from "./OutputVideo.vue";
import { lastFrame, videoAspect } from "./output-preview";

const props = withDefaults(
  defineProps<{
    task: Generation;
    primary?: boolean;
    app?: string;
    lazy?: boolean;
  }>(),
  { primary: false },
);
const emit = defineEmits<{
  "media-ready": [state: { taskId: string; ready: boolean; failed: boolean }];
}>();
const rawPcm = (type: string) =>
  type === "audio" &&
  (props.task.parameters?.output_format ||
    props.task.parameters?.response_format) === "pcm";
const mediaLabels: Record<string, string> = {
  image: "图片",
  audio: "音频",
  video: "视频",
};
const showInputs = ref(false);
const frame = computed(() => lastFrame(props.task));
const failed = reactive(new Set<number | string>());
const loaded = reactive(new Set<number | string>());
const previewVersion = reactive(new Map<number | string, number>());
function retry(id: number | string) {
  failed.delete(id);
  loaded.delete(id);
  previewVersion.set(id, (previewVersion.get(id) ?? 0) + 1);
}
watch(
  () => props.task,
  (current, prior) => {
    // Re-reading a completed task returns the same URLs. Recreate only failed
    // media, preserving playback and downloads for its other outputs.
    if (
      !props.primary ||
      current.task_id !== prior.task_id ||
      current.status !== "succeeded"
    )
      return;
    for (const id of failed) retry(id);
  },
);
const mediaPending = computed(() =>
  props.task.outputs.some(
    (out) =>
      ["image", "video", "audio"].includes(out.type) &&
      !rawPcm(out.type) &&
      !loaded.has(out.file_id) &&
      !failed.has(out.file_id),
  ),
);
watch(
  [() => props.task.task_id, mediaPending, () => failed.size],
  () => {
    emit("media-ready", {
      taskId: props.task.task_id,
      ready: !mediaPending.value,
      failed: failed.size > 0,
    });
  },
  { immediate: true, flush: "post" },
);
const downloading = reactive(new Set<number | string>());
const downloadError = ref(""),
  enlarged = ref(""),
  imageDialog = ref<HTMLDialogElement | null>(null);
watch(enlarged, (value) => {
  if (value) imageDialog.value?.showModal();
  else imageDialog.value?.close();
});
const activeDownloads = new Map<number | string, AbortController>();
async function download(out: Generation["outputs"][number]) {
  const taskId = props.task.task_id,
    controller = new AbortController();
  activeDownloads.set(out.file_id, controller);
  downloading.add(out.file_id);
  downloadError.value = "";
  try {
    await downloadOutput(taskId, out, controller.signal);
  } catch (error) {
    if (!controller.signal.aborted)
      downloadError.value = error instanceof Error ? error.message : "下载失败";
  } finally {
    if (activeDownloads.get(out.file_id) === controller) {
      activeDownloads.delete(out.file_id);
      downloading.delete(out.file_id);
    }
  }
}
function cancelDownloads() {
  activeDownloads.forEach((controller) => controller.abort());
  activeDownloads.clear();
  downloading.clear();
}
onBeforeUnmount(cancelDownloads);

watch(
  [() => props.task.task_id, () => props.app],
  () => {
    showInputs.value = false;
    previewVersion.clear();
    failed.clear();
    loaded.clear();
    cancelDownloads();
    enlarged.value = "";
    downloadError.value = "";
  },
  { flush: "sync" },
);
</script>

<style scoped>
.dev-outputs figure {
  container-type: inline-size;
}
.dev-outputs figcaption {
  flex-wrap: wrap;
  justify-content: flex-end;
}
.dev-outputs figcaption > span {
  margin-right: auto;
}
@container (max-width: 280px) {
  .dev-outputs figcaption {
    justify-content: space-between;
    padding-inline: 8px;
  }
  .output-kind {
    display: none;
  }
}
.dev-result-status code,
.dev-outputs figure,
.dev-text-output {
  min-width: 0;
  overflow-wrap: anywhere;
}
.dev-result-status code {
  user-select: all;
  white-space: normal;
}
.dev-outputs figcaption a {
  color: #93baff;
}
.dev-result-image {
  cursor: zoom-in;
}
.dev-image-dialog {
  background: #111;
  border: 1px solid #444;
  color: white;
  padding: 16px;
  max-width: 94vw;
  max-height: 94vh;
}
.dev-image-dialog::backdrop {
  background: #000c;
}
.dev-image-dialog > button {
  background: #25252a;
  color: #fafafa;
  border: 1px solid #555;
  border-radius: 6px;
  padding: 8px 12px;
  margin-bottom: 12px;
  cursor: pointer;
}
.dev-image-dialog img {
  display: block;
  max-width: 88vw;
  max-height: 80vh;
  object-fit: contain;
}
.dev-text-output pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 440px;
  overflow: auto;
}
</style>
