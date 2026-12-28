<template>
  <fieldset class="dev-file-inputs">
    <legend>输入素材</legend>
    <p class="dev-caption">
      {{ rules.min_files ? "至少 " + rules.min_files + " 个，" : "可选，" }}最多
      {{ rules.max_files }} 个参考素材。
    </p>
    <ul v-if="groups.length" class="dev-caption" aria-label="必填素材组合">
      <li v-for="group in groups" :key="group.labels">
        {{ group.satisfied ? "✓ 已满足" : "至少提供一项" }}：{{ group.labels }}
      </li>
    </ul>
    <p v-if="files.length && problems.length" class="dev-error" role="alert">
      {{ problems[0] }}
    </p>
    <ul v-if="files.length" class="dev-uploaded-list">
      <li v-for="(file, index) in files" :key="file.file_id">
        <span>
          <strong>{{ fileRoleLabel(rules, file.role) }}</strong> ·
          {{ names[file.file_id] || "文件 #" + file.file_id }}
        </span>
        <button
          type="button"
          class="dev-link danger"
          :disabled="busy"
          @click="
            emit(
              'update:files',
              files.filter((_, i) => i !== index),
            )
          "
        >
          移除
        </button>
      </li>
    </ul>
    <template v-if="files.length < rules.max_files">
      <label>
        <span class="dev-field-key">role <small>素材用途</small></span>
        <select v-model="role" :disabled="busy || !availableRoles.length">
          <option v-for="r in availableRoles" :key="r.role" :value="r.role">
            {{ r.label || roleLabels[r.role] || r.role
            }}{{ r.required ? "（必需）" : "" }}
          </option>
        </select>
      </label>
      <label class="dev-upload-dropzone">
        <span>{{
          busy ? "正在上传素材…" : "点击选择本地图片 / 音频 / 视频文件上传"
        }}</span>
        <input
          type="file"
          :accept="accept"
          :disabled="!app || busy || !role"
          @change="upload"
        />
      </label>
    </template>
    <p v-if="error" class="dev-error" role="alert">{{ error }}</p>
  </fieldset>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { api, humanError, type FileRules, type InputFile } from "./api";
import { roleLabels } from "./capabilities";
import {
  fileInputProblems,
  fileRoleLabel,
  requiredFileGroups,
} from "./file-inputs";

const props = defineProps<{
  app: string;
  rules: FileRules;
  files: InputFile[];
}>();
const emit = defineEmits<{
  "update:files": [files: InputFile[]];
  busy: [busy: boolean];
}>();

const names = ref<Record<number, string>>({});
const groups = computed(() => requiredFileGroups(props.rules, props.files));
const problems = computed(() => fileInputProblems(props.rules, props.files));
const role = ref("");
const error = ref("");
const busy = ref(false);
let current: AbortController | null = null;

const availableRoles = computed(() =>
  props.rules.roles.filter(
    (r) =>
      props.files.filter((f) => f.role === r.role).length < r.max_count &&
      !(
        r.role === "reference_image" &&
        props.files.some((f) => ["first_frame", "last_frame"].includes(f.role))
      ) &&
      !(
        ["first_frame", "last_frame"].includes(r.role) &&
        props.files.some((f) => f.role === "reference_image")
      ) &&
      (r.role !== "last_frame" ||
        props.files.some((f) => f.role === "first_frame")),
  ),
);

watch(
  availableRoles,
  (roles) => {
    if (!roles.some((r) => r.role === role.value))
      role.value = roles[0]?.role || "";
  },
  { immediate: true },
);

const accept = computed(() => {
  const type = availableRoles.value.find((r) => r.role === role.value)?.type;
  const accepted: Record<string, string> = {
    image: "image/png,image/jpeg,image/webp,image/gif",
    audio: "audio/mpeg,audio/wav,audio/x-wav,audio/ogg,audio/mp4",
    video: "video/mp4,video/webm,video/quicktime",
  };
  return accepted[type || ""];
});

onBeforeUnmount(() => {
  current?.abort();
});

async function upload(event: Event) {
  const field = event.target as HTMLInputElement;
  const file = field.files?.[0];
  const chosenRole = role.value;
  const app = props.app;
  field.value = "";
  if (!file || !app || !chosenRole || busy.value) return;
  const maximum = props.rules.roles.find(
    (r) => r.role === chosenRole,
  )?.max_bytes;
  if (maximum && file.size > maximum) {
    error.value = `该素材不得超过 ${Math.floor(maximum / 1024 / 1024)} MiB`;
    return;
  }
  if (
    file.type &&
    accept.value &&
    !accept.value.split(",").includes(file.type)
  ) {
    error.value = "文件类型与素材用途不匹配，请重新选择。";
    return;
  }
  current = new AbortController();
  const controller = current;
  error.value = "";
  busy.value = true;
  emit("busy", true);
  try {
    const result = await api.upload(app, file, controller.signal);
    if (controller.signal.aborted || app !== props.app) return;
    names.value[result.file_id] = result.name;
    emit("update:files", [
      ...props.files,
      { file_id: result.file_id, role: chosenRole },
    ]);
  } catch (e) {
    if (!controller.signal.aborted) error.value = humanError(e);
  } finally {
    if (!controller.signal.aborted) {
      busy.value = false;
      emit("busy", false);
    }
  }
}
</script>
