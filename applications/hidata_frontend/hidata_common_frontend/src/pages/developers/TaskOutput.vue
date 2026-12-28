<template>
  <div class="dev-task-result" :class="{ 'dev-task-result-primary': primary }">
    <div v-if="!primary" class="dev-result-status">
      <span class="dev-status" :data-state="task.status">{{
        statuses[task.status] || task.status
      }}</span>
      <code>{{ task.task_id }}</code>
    </div>
    <p v-if="task.error" class="dev-error">
      {{ task.error.message }} <code>{{ task.error.code }}</code>
    </p>
    <p v-if="task.reconciliation_required" class="dev-alert" role="status">
      <template v-if="task.reconciliation_manual_required">
        供应商提交结果无法确认，{{ points(task.quoted_points) }}
        积分继续冻结。请联系支持并提供当前任务 ID；核对前请勿重新提交同一请求。
      </template>
      <template v-else>
        供应商已受理，结果仍待核对。{{ points(task.quoted_points) }}
        积分继续冻结；确认完成后结算，确认失败后退款。请按当前任务查询进度。
      </template>
    </p>
    <div v-if="task.outputs?.length" class="dev-outputs">
      <figure v-for="out in task.outputs" :key="out.file_id">
        <div v-if="out.type === 'image'" class="dev-image-frame">
          <img
            :src="out.url"
            alt="生成的图片"
            :loading="primary ? 'eager' : 'lazy'"
            :fetchpriority="primary ? 'high' : 'auto'"
            class="dev-result-image"
            :class="{
              'is-loading': !loaded.has(out.file_id),
              'is-failed': failed.has(out.file_id),
            }"
            @load="loaded.add(out.file_id)"
            @click="loaded.has(out.file_id) && (enlarged = out.url)"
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
            图片暂时无法预览，可下载查看。
          </div>
        </div>
        <video
          v-else-if="out.type === 'video'"
          :src="out.url"
          controls
          playsinline
          preload="metadata"
          aria-label="生成的视频"
          @loadedmetadata="loaded.add(out.file_id)"
          @error="failed.add(out.file_id)"
        ></video>
        <audio
          v-else-if="out.type === 'audio' && !rawPcm(out.type)"
          :src="out.url"
          controls
          preload="metadata"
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
            <span v-if="failed.has(out.file_id)">文件预览加载失败。</span>
            <span v-else>{{ out.type.toUpperCase() }} 输出</span>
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
        </figcaption>
      </figure>
    </div>
    <div
      v-for="(text, index) in task.text_outputs || []"
      :key="index"
      class="dev-text-output"
    >
      <pre>{{ text.content }}</pre>
      <button
        type="button"
        class="dev-action sm"
        @click="downloadText(text.content)"
      >
        下载文本 / JSON
      </button>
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
      <span v-if="task.billing?.supplier_cost"
        >{{ task.billing.cost_source === "published_rule" ? "计费成本" : "供应商实扣" }} ¥{{ task.billing.supplier_cost }}</span
      >
      <span v-if="task.billing?.multiplier">售价倍率 {{ task.billing.multiplier }} 倍</span>
      <span>报价 {{ points(task.quoted_points) }} 积分</span>
      <span>{{
        isTerminal(task.status)
          ? "实扣 " + points(task.charged_points) + " 积分"
          : "待结算"
      }}</span>
      <span v-if="task.billing?.settled && task.billing.charged_amount != null"
        >实扣积分折合 ¥{{
          task.billing.charged_amount
        }}（按提交时积分单价）</span
      >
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

const props = withDefaults(
  defineProps<{ task: Generation; primary?: boolean }>(),
  { primary: false },
);
const emit = defineEmits<{
  "media-ready": [state: { taskId: string; ready: boolean; failed: boolean }];
}>();
const rawPcm = (type: string) =>
  type === "audio" &&
  (props.task.parameters?.output_format ||
    props.task.parameters?.response_format) === "pcm";
const failed = reactive(new Set<number | string>());
const loaded = reactive(new Set<number | string>());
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
function downloadText(content: string) {
  saveText(props.task.task_id, content);
}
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
    activeDownloads.delete(out.file_id);
    downloading.delete(out.file_id);
  }
}
function cancelDownloads() {
  activeDownloads.forEach((controller) => controller.abort());
  activeDownloads.clear();
}
onBeforeUnmount(cancelDownloads);

watch(
  () => props.task.task_id,
  () => {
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
