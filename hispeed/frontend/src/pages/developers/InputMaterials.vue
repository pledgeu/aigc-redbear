<template>
  <div
    v-if="files.length"
    class="dev-input-materials"
    aria-label="输入素材预览"
  >
    <figure
      v-for="({ file, preview, label }, index) in entries"
      :key="file.file_id"
    >
      <template v-if="preview">
        <img
          v-if="preview.type === 'image'"
          :src="preview.url"
          :alt="'输入图片：' + preview.name"
          class="dev-input-thumbnail"
          loading="lazy"
          @error="failed.add(file.file_id)"
        />
        <video
          v-else-if="preview.type === 'video'"
          :src="preview.url"
          controls
          playsinline
          preload="metadata"
          aria-label="输入视频"
          @error="failed.add(file.file_id)"
        />
        <audio
          v-else-if="preview.type === 'audio'"
          :src="preview.url"
          controls
          preload="metadata"
          aria-label="输入音频"
          @error="failed.add(file.file_id)"
        />
      </template>
      <figcaption>
        <strong>{{ index + 1 }}. {{ label }}</strong>
        <span class="name" :title="preview?.name">{{
          preview?.name || "文件 #" + file.file_id
        }}</span>
        <span v-if="failed.has(file.file_id)" class="dev-error" role="alert"
          >当前无法预览，请刷新或重新选择素材。</span
        >
        <span v-else-if="!preview && !hiDataApi">正在读取素材…</span>
        <button
          v-if="removable"
          type="button"
          class="dev-link danger"
          :disabled="busy"
          @click="emit('remove', file.file_id)"
        >
          移除
        </button>
      </figcaption>
    </figure>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, watch } from "vue";
import { api, type FileRules, type InputFile } from "./api";
import { hiDataApi } from "./hidata-compat";
import {
  fileRoleLabel,
  imageInputs,
  frameCount,
  type FilePreview,
} from "./file-inputs";

const props = defineProps<{
  app: string;
  files: InputFile[];
  rules?: FileRules;
  removable?: boolean;
  busy?: boolean;
  mode?: unknown;
  previews?: Record<number, FilePreview>;
}>();
const emit = defineEmits<{ remove: [fileId: number] }>();
const records = reactive<Record<number, FilePreview>>({});
const failed = reactive(new Set<number>());
const entries = computed(() => {
  const frames =
    props.rules && (frameCount(props.mode) || props.mode === "keyframes")
      ? imageInputs(props.rules, props.files)
      : [];
  return props.files.map((file) => {
    const position = frames.indexOf(file);
    let label = fileRoleLabel(props.rules, file.role);
    if (position >= 0 && !["first_frame", "last_frame"].includes(file.role)) {
      if (position === 0) label = "首帧";
      else if (props.mode === "keyframes")
        label = position === frames.length - 1 ? "尾帧" : "中间帧";
      else if (props.mode === "first-last") label = "尾帧";
    }
    return {
      file,
      preview: props.previews?.[file.file_id] ?? records[file.file_id],
      label,
    };
  });
});
watch(
  [() => props.app, () => props.files.map((file) => file.file_id).join(",")],
  async ([app], [previousApp], clean) => {
    const controller = new AbortController();
    clean(() => controller.abort());
    for (const id of Object.keys(records).map(Number)) {
      if (
        app !== previousApp ||
        !props.files.some((file) => file.file_id === id)
      )
        delete records[id];
    }
    failed.clear();
    if (!props.app || hiDataApi) return;
    await Promise.all(
      props.files.map(async (file) => {
        if (props.previews?.[file.file_id] || records[file.file_id]) return;
        try {
          const record = await api.file(
            props.app,
            file.file_id,
            controller.signal,
          );
          if (!controller.signal.aborted)
            records[file.file_id] = {
              name: record.name,
              type: record.type,
              url: api.fileUrl(app, file.file_id),
            };
        } catch {
          if (!controller.signal.aborted) failed.add(file.file_id);
        }
      }),
    );
  },
  { immediate: true },
);
</script>

<style scoped>
.dev-input-materials {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 138px), 1fr));
  gap: 8px;
}
figure {
  min-width: 0;
  margin: 0;
  padding: 10px;
  border: 1px solid var(--ws-line-strong);
  border-radius: 8px;
}
img,
video {
  width: 100%;
  height: 124px;
  display: block;
  background: var(--ws-input-bg);
  margin-bottom: 8px;
  object-fit: contain;
  border-radius: 4px;
}
audio {
  min-width: 0;
  width: 100%;
}
figcaption {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  overflow-wrap: anywhere;
  font-size: 12px;
}
figcaption > * {
  max-width: 100%;
}
.name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (max-width: 390px) {
  .dev-input-materials:not(:has(video, audio)) {
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 100px), 1fr));
  }
  figure {
    padding: 6px;
  }
  img {
    height: 96px;
  }
}
</style>
