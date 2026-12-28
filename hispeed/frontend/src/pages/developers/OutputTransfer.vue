<template>
  <button type="button" class="dev-action sm" @click="prepare">转发</button>
  <dialog
    ref="dialog"
    class="transfer"
    aria-label="转发结果"
    @click.self="dialog?.close()"
    @close="reset"
  >
    <header>
      <h3>转发结果</h3>
      <button
        type="button"
        class="dev-icon-button"
        aria-label="关闭转发"
        autofocus
        @click="dialog?.close()"
      >
        ×
      </button>
    </header>
    <p v-if="preparing" role="status">正在读取原文件…</p>
    <template v-else-if="payload">
      <p v-if="file" :title="file.name">
        {{ file.name.split(".").pop()?.toUpperCase() }} ·
        {{ (file.size / 1024 / 1024).toFixed(2) }} MiB
      </p>
      <p>仅转发{{ file ? "文件" : "文本" }}内容，不附带任务链接或账号信息。</p>
      <p v-if="!canShare">当前浏览器不支持直接转发此内容，可下载后发送。</p>
      <div class="transfer-actions">
        <button
          v-if="canShare"
          type="button"
          class="dev-action primary"
          :disabled="busy"
          @click="send"
        >
          系统分享
        </button>
        <button
          v-if="canCopy"
          type="button"
          class="dev-action"
          :disabled="busy"
          @click="copy"
        >
          {{ file ? "复制图片" : "复制文本" }}
        </button>
        <button type="button" class="dev-action" :disabled="busy" @click="save">
          {{ file ? "下载原文件" : "下载文本" }}
        </button>
      </div>
    </template>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error" class="dev-error" role="alert">{{ error }}</p>
    <button
      v-if="!payload && error"
      type="button"
      class="dev-action"
      @click="prepare"
    >
      重试
    </button>
  </dialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from "vue";
import type { Generation } from "./api";
import { downloadText, outputFile, saveBlob } from "./downloads";

const props = defineProps<{
  taskId: string;
  output?: Generation["outputs"][number];
  text?: string;
  index?: number;
}>();
const dialog = ref<HTMLDialogElement | null>(null),
  preparing = ref(false),
  busy = ref(false),
  notice = ref(""),
  error = ref(""),
  file = shallowRef<File>();
let request: AbortController | undefined;

// The OS share sheet needs a fresh user gesture. Prepare a private copy
// before enabling that button, then pass only file bytes or the result text.
const payload = computed<ShareData | undefined>(() => {
  if (file.value) {
    const extension = file.value.name.split(".").pop();
    return {
      files: [
        new File([file.value], `HiSpeed.${extension}`, {
          type: file.value.type,
        }),
      ],
    };
  }
  if (props.text !== undefined) return { text: props.text };
});
const canShare = computed(() => {
  if (!payload.value || typeof navigator.share !== "function") return false;
  try {
    return navigator.canShare?.(payload.value) ?? !file.value;
  } catch {
    return false;
  }
});
const canCopy = computed(() =>
  file.value
    ? props.output?.type === "image" &&
      !!navigator.clipboard?.write &&
      typeof ClipboardItem !== "undefined"
    : !!navigator.clipboard?.writeText,
);

function reset() {
  request?.abort();
  request = undefined;
  file.value = undefined;
  preparing.value = busy.value = false;
  notice.value = error.value = "";
}
watch([() => props.taskId, () => props.output?.url, () => props.text], () => {
  reset();
  dialog.value?.close();
});
onBeforeUnmount(reset);

async function prepare() {
  reset();
  if (!dialog.value?.open) dialog.value?.showModal();
  const controller = (request = new AbortController());
  if (!props.output) return;
  preparing.value = true;
  try {
    const result = await outputFile(
      props.taskId,
      props.output,
      controller.signal,
    );
    if (!controller.signal.aborted) file.value = result;
  } catch {
    if (!controller.signal.aborted)
      error.value = "无法读取原文件，请刷新任务后重试。";
  } finally {
    if (!controller.signal.aborted) preparing.value = false;
  }
}

async function send() {
  if (busy.value || !payload.value || !canShare.value || !request) return;
  const { signal } = request;
  busy.value = true;
  notice.value = error.value = "";
  try {
    await navigator.share(payload.value);
  } catch (cause) {
    if (signal.aborted) return;
    if (cause instanceof DOMException && cause.name === "AbortError")
      notice.value = "已取消分享。";
    else error.value = "系统分享不可用，请下载后发送。";
  } finally {
    if (!signal.aborted) busy.value = false;
  }
}

async function pngImage(source: File) {
  if (source.type === "image/png") return source;
  const image = await createImageBitmap(source);
  try {
    const canvas = document.createElement("canvas");
    canvas.width = image.width;
    canvas.height = image.height;
    const context = canvas.getContext("2d");
    if (!context) throw new Error();
    context.drawImage(image, 0, 0);
    return await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob((blob) => (blob ? resolve(blob) : reject()), "image/png"),
    );
  } finally {
    image.close();
  }
}

async function copy() {
  if (busy.value || !canCopy.value || !request) return;
  const { signal } = request;
  busy.value = true;
  notice.value = error.value = "";
  try {
    if (file.value)
      await navigator.clipboard.write([
        new ClipboardItem({ "image/png": pngImage(file.value) }),
      ]);
    else if (props.text !== undefined)
      await navigator.clipboard.writeText(props.text);
    if (!signal.aborted) notice.value = "已复制到剪贴板。";
  } catch {
    if (!signal.aborted)
      error.value = "复制失败，请检查剪贴板权限或下载后发送。";
  } finally {
    if (!signal.aborted) busy.value = false;
  }
}

function save() {
  if (file.value) saveBlob(file.value, file.value.name);
  else if (props.text !== undefined)
    downloadText(props.taskId, props.text, props.index);
}
</script>

<style scoped>
.transfer {
  width: min(420px, 92vw);
  max-width: 92vw;
  max-height: 90dvh;
  overflow: auto;
  padding: 18px;
  border: 1px solid var(--ws-line-strong);
  border-radius: 10px;
  background: var(--ws-surface);
  color: var(--ws-ink);
  font-size: 14px;
  text-align: left;
  box-shadow: var(--ws-shadow-pop);
}
.transfer::backdrop {
  background: #000a;
}
.transfer header,
.transfer-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.transfer h3 {
  margin: 0;
  font-size: 16px;
}
.transfer p {
  margin-block: 12px;
  overflow-wrap: anywhere;
}
.transfer p:not(.dev-error) {
  color: var(--ws-muted);
}
.transfer-actions {
  justify-content: flex-start;
}
</style>
