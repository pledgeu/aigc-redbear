<template>
  <div class="prompt-tools">
    <button
      v-if="app"
      type="button"
      class="dev-micro-btn"
      @click="open('history')"
    >
      最近提示词
    </button>
    <button
      v-if="video"
      type="button"
      class="dev-micro-btn"
      @click="open('camera')"
    >
      添加运镜
    </button>
    <dialog
      ref="dialog"
      aria-labelledby="prompt-tool-title"
      @close="close"
      @click.self="dialog?.close()"
    >
      <section>
        <header>
          <h2 id="prompt-tool-title">
            {{ panel === "camera" ? "添加运镜" : "最近提示词" }}
          </h2>
          <button
            type="button"
            class="dev-action sm"
            autofocus
            @click="dialog?.close()"
          >
            关闭
          </button>
        </header>
        <template v-if="panel === 'camera'">
          <p class="dev-caption">
            选择一项追加到提示词。可以继续编辑，实际效果取决于模型。
          </p>
          <div class="motions">
            <button
              type="button"
              v-for="[name, instruction] in motions"
              :key="name"
              :disabled="!canAppend(instruction)"
              @click="apply(append(instruction))"
            >
              <strong>{{ name }}</strong>
              <span>{{ instruction }}</span>
            </button>
          </div>
          <p
            v-if="motions.some(([, line]) => !canAppend(line))"
            class="dev-caption"
          >
            已添加或超出字数限制的选项无法再次添加。
          </p>
        </template>
        <template v-else-if="panel === 'history'">
          <p class="dev-caption">
            从当前应用最近 30
            条未归档请求中选择，替换当前文本。参数和素材保持不变。
          </p>
          <p v-if="loading" role="status">正在读取…</p>
          <p v-else-if="error" class="dev-error" role="alert">
            {{ error }}
            <button type="button" class="dev-action sm" @click="read">
              重试
            </button>
          </p>
          <p v-else-if="!items.length" class="dev-empty">
            暂无可复用的提示词。
          </p>
          <button
            class="history-prompt"
            v-for="item in items"
            :key="item"
            type="button"
            @click="apply(item)"
          >
            {{ item }}
          </button>
        </template>
      </section>
    </dialog>
  </div>
</template>
<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { api, humanError } from "./api";

const props = defineProps<{ app?: string; video: boolean; prompt: string }>();
const emit = defineEmits<{ apply: [value: string] }>();
const motions = [
  ["推进", "镜头缓慢向主体推进，逐渐突出细节。"],
  ["拉远", "镜头平稳后拉，逐渐展现周围环境。"],
  ["横移", "镜头由左向右匀速横移，保持主体清晰。"],
  ["跟拍", "镜头贴近主体移动，与主体保持相同速度。"],
  ["环绕", "镜头围绕主体水平环绕半圈，主体始终居中。"],
  ["升起", "镜头从低机位缓缓升起，视野逐渐开阔。"],
  ["俯冲", "镜头从高空向下俯冲，在接近主体时减速。"],
  ["固定机位", "保持机位和焦距不变，让画面中的主体自然运动。"],
] as const;
const append = (line: string) =>
  [props.prompt.trimEnd(), line].filter(Boolean).join("\n");
const canAppend = (line: string) =>
  !props.prompt.includes(line) && append(line).length <= 20000;
const dialog = ref<HTMLDialogElement>();
const panel = ref<"history" | "camera">();
const items = ref<string[]>([]);
const loading = ref(false);
const error = ref("");
let request: AbortController | undefined;

async function read() {
  if (!props.app) return;
  request?.abort();
  const current = (request = new AbortController());
  loading.value = true;
  error.value = "";
  try {
    const result = await api.history(
      props.app,
      { limit: 30, offset: 0, archived: false },
      current.signal,
    );
    if (!current.signal.aborted) {
      items.value = [
        ...new Set(
          result.items
            .filter((t) => !t.archived)
            .map((t) => t.prompt?.trim())
            .filter((p) => p && p.length <= 20000),
        ),
      ];
    }
  } catch (cause) {
    if (!current.signal.aborted) error.value = humanError(cause);
  } finally {
    if (current === request) loading.value = false;
  }
}
function open(value: typeof panel.value) {
  panel.value = value;
  dialog.value?.showModal();
  if (value === "history") void read();
}
function apply(value: string) {
  emit("apply", value);
  dialog.value?.close();
}
function close() {
  request?.abort();
  request = undefined;
  items.value = [];
  panel.value = undefined;
}
watch(
  () => props.app,
  () => {
    close();
    dialog.value?.close();
  },
);
onBeforeUnmount(close);
</script>
<style scoped>
.prompt-tools,
header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
header {
  justify-content: space-between;
}
dialog {
  width: min(560px, 94vw);
  max-height: 80dvh;
  padding: 0;
  border-radius: 12px;
  border: 1px solid var(--ws-line-strong);
  background: var(--ws-surface);
  color: var(--ws-ink);
}
dialog::backdrop {
  background: rgb(0 0 0 / 65%);
}
section {
  display: grid;
  gap: 12px;
  padding: 18px;
}
.motions {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 200px), 1fr));
  gap: 8px;
}
.history-prompt,
.motions button {
  border: 1px solid var(--ws-line);
  border-radius: 8px;
  padding: 12px;
  background: var(--ws-surface-subtle);
  text-align: left;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  font-size: 13px;
}
.motions span {
  display: block;
  color: var(--ws-muted);
  margin-top: 4px;
}
.history-prompt:hover,
.motions button:hover:enabled {
  border-color: var(--ws-lime);
}
</style>
