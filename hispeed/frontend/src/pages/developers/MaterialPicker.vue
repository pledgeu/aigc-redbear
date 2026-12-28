<template>
  <dialog
    ref="dialog"
    class="dev-material-picker"
    aria-labelledby="material-picker-title"
    @cancel.prevent="emit('close')"
    @click.self="emit('close')"
  >
    <section>
      <header>
        <h2 id="material-picker-title">
          {{ legacy ? "从历史生成结果选择" : "从素材库选择" }}{{ mediaTypes[type] }}
        </h2>
        <button type="button" class="dev-action sm" @click="emit('close')">
          关闭
        </button>
      </header>
      <p class="dev-caption">
        {{
          legacy
            ? "当前版本仅支持复用本应用的历史生成结果。"
            : "仅显示当前应用上传或生成的素材。"
        }}
        {{ hint }}
      </p>
      <p v-if="loading" role="status" class="dev-empty">正在读取素材…</p>
      <p v-else-if="error" class="dev-error" role="alert">
        {{ error }}
        <button type="button" class="dev-link" @click="revision++">重试</button>
      </p>
      <p v-else-if="!items.length" class="dev-empty">
        {{
          legacy
            ? "本页暂无可选结果。"
            : "暂无可用" + mediaTypes[type] + "，可以先上传本地文件。"
        }}
      </p>
      <div v-else class="library-grid">
        <article
          v-for="item in items"
          :key="item.file_id"
          :class="{ chosen: rank(item) > 0 }"
        >
          <button
            v-if="type === 'image'"
            type="button"
            class="image-choice"
            :aria-label="'切换图片选择 ' + item.name"
            :aria-pressed="rank(item) > 0"
            :disabled="!!disabledReason(item)"
            @click="toggle(item)"
          >
            <img :src="item.url" :alt="item.name" loading="lazy" />
          </button>
          <video
            v-else-if="type === 'video'"
            :src="item.url"
            :aria-label="item.name"
            playsinline
            controls
            preload="metadata"
          />
          <audio
            v-else
            :src="item.url"
            :aria-label="item.name"
            controls
            preload="none"
          />
          <strong :title="item.name">{{ item.name }}</strong>
          <small>
            {{ item.source === "upload" ? "上传" : "生成" }} · #{{
              item.file_id
            }}
            {{ item.size_bytes ? " · " + sizeLabel(item.size_bytes) : "" }}
          </small>
          <button
            type="button"
            class="dev-action sm"
            :aria-label="label(item) + ' ' + item.name"
            :aria-pressed="rank(item) > 0"
            :disabled="!!disabledReason(item)"
            @click="toggle(item)"
          >
            {{ label(item) }}
          </button>
        </article>
      </div>
      <footer>
        <div v-if="total > limit || page" class="pages">
          <button
            type="button"
            class="dev-action sm"
            :disabled="loading || page === 0"
            @click="page--"
          >
            上一页
          </button>
          <span
            >{{ page + 1 }} / {{ Math.max(1, Math.ceil(total / limit)) }}</span
          >
          <button
            type="button"
            class="dev-action sm"
            :disabled="loading || (page + 1) * limit >= total"
            @click="page++"
          >
            下一页
          </button>
        </div>
        <button
          type="button"
          class="dev-action primary"
          :disabled="!selected.length || loading"
          @click="emit('pick', selected)"
        >
          添加所选（{{ selected.length }} / {{ slots.length }}）
        </button>
      </footer>
    </section>
  </dialog>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, ApiError, humanError, type InputFile } from "./api";
import { hiDataApi } from "./hidata-compat";
import {
  historyFiles,
  mediaTypes,
  sizeLabel,
  validFileId,
  type FileRole,
  type PickerItem,
} from "./file-inputs";

const props = defineProps<{
  app: string;
  type: string;
  slots: FileRole[];
  files: InputFile[];
  hint: string;
}>();
const emit = defineEmits<{ close: []; pick: [items: PickerItem[]] }>();

const dialog = ref<HTMLDialogElement>();
onMounted(() => dialog.value?.showModal());
onBeforeUnmount(() => dialog.value?.close());

const limit = 12;
const total = ref(0);
const page = ref(0);
const revision = ref(0);
const legacy = ref(hiDataApi);
const loading = ref(false);
const error = ref("");
const items = ref<PickerItem[]>([]);
const selected = ref<PickerItem[]>([]);

function rank(item: PickerItem) {
  return (
    selected.value.findIndex((entry) => entry.file_id === item.file_id) + 1
  );
}
function disabledReason(item: PickerItem) {
  if (rank(item)) return "";
  if (props.files.some((file) => file.file_id === item.file_id))
    return "已添加";
  const next = props.slots[selected.value.length];
  if (!next) return "已选满";
  if (next.max_bytes && item.size_bytes && item.size_bytes > next.max_bytes)
    return "超过大小限制";
  return "";
}
function label(item: PickerItem) {
  return disabledReason(item) || (rank(item) ? "已选 · " + rank(item) : "选择");
}
function toggle(item: PickerItem) {
  const index = rank(item);
  if (index) selected.value.splice(index - 1, 1);
  else if (!disabledReason(item)) selected.value.push(item);
}

watch([() => props.app, () => props.type], () => {
  selected.value = [];
  legacy.value = hiDataApi;
  total.value = 0;
  page.value = 0;
});
watch(
  [() => props.app, () => props.type, page, revision],
  async ([app, type, index], _, clean) => {
    const controller = new AbortController();
    const signal = controller.signal;
    clean(() => controller.abort());
    loading.value = true;
    items.value = [];
    error.value = "";
    const filter = { limit, offset: limit * index };
    try {
      if (!legacy.value) {
        try {
          const response = await api.files(app, { ...filter, type }, signal);
          if (signal.aborted) return;
          items.value = response.items
            .filter((file) => file.type === type && validFileId(file.file_id))
            .map((file) => ({
              ...file,
              name:
                file.source === "generation"
                  ? "生成结果 #" + file.file_id
                  : file.name,
              url: api.fileUrl(app, file.file_id),
            }));
          total.value = response.total;
          return;
        } catch (reason) {
          if (signal.aborted) return;
          if (
            !(reason instanceof ApiError) ||
            ![404, 405].includes(reason.status)
          )
            throw reason;
          legacy.value = true;
        }
      }
      const response = await api.history(
        app,
        { ...filter, archived: false, status: "succeeded" },
        signal,
      );
      if (signal.aborted) return;
      items.value = historyFiles(app, response.items, type);
      total.value = response.total;
    } catch (reason) {
      if (!signal.aborted) error.value = humanError(reason);
    } finally {
      if (!signal.aborted) loading.value = false;
    }
  },
  { immediate: true },
);
</script>

<style scoped>
.dev-material-picker {
  width: min(860px, calc(100vw - 24px));
  max-width: none;
  max-height: 88dvh;
  padding: 0;
  color: var(--ws-ink);
  background: var(--ws-surface);
  border: 1px solid var(--ws-line-strong);
  border-radius: 12px;
  box-shadow: var(--ws-shadow-pop);
  overscroll-behavior: contain;
}
.dev-material-picker::backdrop {
  background: rgba(0, 0, 0, 0.65);
}
section {
  padding-inline: clamp(12px, 3vw, 22px);
}
header,
footer,
.pages {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
}
header,
footer {
  position: sticky;
  z-index: 1;
  background: var(--ws-surface);
  padding-block: 14px;
}
header {
  top: 0;
}
footer {
  bottom: 0;
}
footer > .primary {
  margin-left: auto;
}
.image-choice {
  padding: 0;
  border: 0;
  background: none;
}
.pages {
  font-size: 12px;
  color: var(--ws-muted);
}
.library-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 158px), 1fr));
  gap: 10px;
  padding-block: 12px;
}
article {
  min-width: 0;
  padding: 8px;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 6px;
  border: 1px solid var(--ws-line-strong);
  border-radius: 8px;
}
article.chosen {
  border-color: var(--ws-primary-hover);
  background: var(--ws-primary-soft);
}
img,
video,
audio {
  display: block;
  width: 100%;
  min-width: 0;
  border-radius: 4px;
}
img,
video {
  object-fit: contain;
  height: 132px;
  background: var(--ws-input-bg);
}
strong,
small {
  text-overflow: ellipsis;
  overflow: hidden;
  white-space: nowrap;
}
strong {
  font-size: 13px;
}
small {
  color: var(--ws-muted);
}
@media (max-width: 390px) {
  .library-grid:has(.image-choice) {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px;
  }
  .image-choice img {
    height: 90px;
  }
  article {
    padding: 6px;
  }
}
</style>
