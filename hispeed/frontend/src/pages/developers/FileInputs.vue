<template>
  <fieldset class="dev-file-inputs">
    <legend>输入素材 · {{ files.length }} / {{ capacity }}</legend>
    <ul v-if="groups.length" class="dev-caption" aria-label="必填素材组合">
      <li v-for="group in groups" :key="group.labels">
        {{ group.satisfied ? "✓ 已满足" : "至少提供一项" }}：{{ group.labels }}
      </li>
    </ul>
    <p v-if="problems.length && !busy" class="dev-error" role="alert">
      {{ problems[0] }}
    </p>
    <InputMaterials
      :app="app"
      :files="files"
      :rules="rules"
      :mode="mode"
      :previews="previews"
      removable
      :busy="busy"
      @remove="remove"
    />
    <button
      v-if="canSwap"
      type="button"
      class="dev-action sm"
      :disabled="busy"
      @click="swapFrames"
    >
      交换首尾帧
    </button>
    <template v-if="selectedRole">
      <label v-if="availableRoles.length > 1">
        <span class="dev-field-key">素材用途</span>
        <select v-model="role" :disabled="busy">
          <option v-for="r in availableRoles" :key="r.role" :value="r.role">
            {{ fileRoleLabel(rules, r.role) }}{{ r.required ? "（必需）" : "" }}
          </option>
        </select>
      </label>
      <p class="dev-caption">
        {{ hint
        }}{{
          selectedRole.max_bytes
            ? " 单个文件上限 " + sizeLabel(selectedRole.max_bytes) + "。"
            : ""
        }}
      </p>
      <div v-if="busy" class="dev-upload-progress" role="status">
        <span v-if="total">正在上传素材 · {{ finished }} / {{ total }}</span>
        <span v-else>正在检查素材…</span>
        <button type="button" class="dev-action sm" @click="cancelUpload">
          {{ total ? "取消上传" : "取消" }}
        </button>
      </div>
      <template v-else>
        <label
          class="dev-upload-dropzone"
          @dragover.prevent
          @drop.prevent="upload($event.dataTransfer?.files)"
        >
          <span
            >点击或拖入本地{{ mediaTypes[selectedRole.type]
            }}{{ slots.length > 1 ? "（可多选）" : "" }}</span
          >
          <input
            type="file"
            :accept="acceptedTypes[selectedRole.type]"
            :multiple="slots.length > 1"
            :disabled="!app"
            @change="chooseFiles"
          />
        </label>
        <button
          type="button"
          class="dev-action"
          :disabled="!app"
          @click="choosing = true"
        >
          {{ hiDataApi ? "从历史生成结果选择" : "从素材库选择" }}
        </button>
        <details v-if="!hiDataApi">
          <summary>使用素材 ID 或本应用链接</summary>
          <div class="dev-material-reference">
            <input
              type="text"
              aria-label="素材 ID 或本应用链接"
              maxlength="1024"
              autocomplete="off"
              spellcheck="false"
              placeholder="如 asset://123"
              :value="reference"
              @input="reference = ($event.target as HTMLInputElement).value"
              @keydown.enter.prevent="importReference"
            />
            <button
              type="button"
              class="dev-action sm"
              :disabled="!app || !reference.trim()"
              @click="importReference"
            >
              添加素材
            </button>
          </div>
        </details>
        <MaterialPicker
          v-if="choosing"
          :app="app"
          :type="selectedRole.type"
          :files="files"
          :slots="slots"
          :hint="hint"
          @pick="pick"
          @close="choosing = false"
        />
      </template>
    </template>
    <p v-if="error" class="dev-error" role="alert">{{ error }}</p>
  </fieldset>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import {
  api,
  humanError,
  type InputFile,
  type UploadedFile,
} from "./api";
import InputMaterials from "./InputMaterials.vue";
import MaterialPicker from "./MaterialPicker.vue";
import { hiDataApi } from "./hidata-compat";
import {
  acceptedTypes,
  fileInputProblems,
  fileRoleLabel,
  frameCount,
  imageInputs,
  materialId,
  mediaTypes,
  requiredFileGroups,
  sizeLabel,
  uploadSlots,
  validFileId,
  type FilePreview,
  type PickerRules,
  type PickerItem,
} from "./file-inputs";

const props = defineProps<{
  app: string;
  rules: PickerRules;
  files: InputFile[];
  mode?: unknown;
  autoVideoModes?: unknown[];
}>();
const emit = defineEmits<{
  "update:files": [files: InputFile[]];
  busy: [busy: boolean];
}>();

const groups = computed(() => requiredFileGroups(props.rules, props.files));
const problems = computed(() =>
  fileInputProblems(props.rules, props.files, props.mode),
);
const role = ref("");
const reference = ref("");
const error = ref("");
const busy = ref(false);
const choosing = ref(false);
const total = ref(0);
const finished = ref(0);
const previews = ref<Record<number, FilePreview>>({});
let current: AbortController | null = null;
const images = computed(() => imageInputs(props.rules, props.files));
// The current preview may be a first frame. While the form is automatically
// selecting a mode, keep the slots for a possible tail frame or other references.
const slotMode = computed(() => {
  const modes = props.autoVideoModes;
  if (modes?.includes("reference")) return "reference";
  if (modes?.includes("first-last")) return "first-last";
  if (modes?.some((mode) => frameCount(mode) === 1)) return "first-frame";
  return props.mode;
});
const capacity = computed(() => {
  if (props.rules.firstFrameReferences) return props.rules.max_files;
  const frames = frameCount(slotMode.value);
  return frames && props.rules.roles.every((role) => role.type === "image")
    ? Math.min(frames, props.rules.max_files)
    : props.rules.max_files;
});
const canSwap = computed(
  () =>
    images.value.length === 2 &&
    (props.mode === "first-last" ||
      (images.value.some((file) => file.role === "first_frame") &&
        images.value.some((file) => file.role === "last_frame"))),
);

const availableRoles = computed(() =>
  props.rules.roles.filter(
    (r) => uploadSlots(props.rules, props.files, r, slotMode.value).length,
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
const selectedRole = computed(() =>
  availableRoles.value.find((r) => r.role === role.value),
);
const slots = computed(() =>
  selectedRole.value
    ? uploadSlots(props.rules, props.files, selectedRole.value, slotMode.value)
    : [],
);
const hint = computed(() => {
  if (selectedRole.value?.type === "image") {
    if (slotMode.value === "first-frame" && props.rules.firstFrameReferences)
      return "第一张作为首帧，后续图片按顺序作为参考图。";
    if (slotMode.value === "keyframes")
      return "按时间顺序选择 2 到 10 张图片，第一张是首帧，最后一张是尾帧。";
    const frames = frameCount(slotMode.value);
    if (slotMode.value === "reference" && frameCount(props.mode)) {
      if (
        images.value.length === 1 &&
        props.autoVideoModes?.includes("first-last")
      )
        return slots.value.length > 1
          ? "再加一张作为尾帧，更多图片将切换到参考素材生成。"
          : "请选择尾帧图片。";
      return "继续添加图片将切换到参考素材生成。";
    }
    if (
      slots.value[1]?.role === "last_frame" ||
      (frames === 2 && !images.value.length && slots.value.length > 1)
    )
      return "按顺序选择首帧和尾帧，也可逐张添加。";
    if (
      role.value === "last_frame" ||
      (frames === 2 && images.value.length && role.value !== "first_frame")
    )
      return "请选择尾帧图片。";
    if (role.value === "first_frame" || frames) return "请选择首帧图片。";
  }
  return (
    fileRoleLabel(props.rules, role.value) +
    "还可添加 " +
    slots.value.length +
    " 个。"
  );
});

function swapFrames() {
  if (!canSwap.value || busy.value) return;
  const [first, last] = images.value;
  if (!first || !last) return;
  emit(
    "update:files",
    props.files.map((file) =>
      file === first
        ? { ...file, file_id: last.file_id }
        : file === last
          ? { ...file, file_id: first.file_id }
          : file,
    ),
  );
}

function remove(id: number) {
  error.value = "";
  emit(
    "update:files",
    props.files.filter((file) => file.file_id !== id),
  );
}

function clearPreviews(keep: number[] = []) {
  for (const [key, preview] of Object.entries(previews.value)) {
    if (keep.includes(Number(key))) continue;
    if (preview.url.startsWith("blob:")) URL.revokeObjectURL(preview.url);
    delete previews.value[Number(key)];
  }
}

function begin(count: number) {
  current = new AbortController();
  error.value = "";
  finished.value = 0;
  total.value = count;
  busy.value = true;
  emit("busy", true);
  return current;
}

function finish(controller: AbortController | null) {
  if (!controller || current !== controller) return;
  current = null;
  busy.value = false;
  emit("busy", false);
}

function cancelUpload() {
  current?.abort();
  finish(current);
}

watch(
  () => props.files.map((f) => f.file_id),
  (ids) => clearPreviews(ids),
);
watch([() => props.app, () => props.mode], ([app], [previousApp]) => {
  const interrupted = busy.value;
  cancelUpload();
  choosing.value = false;
  reference.value = "";
  if (app !== previousApp) {
    clearPreviews();
    error.value = "";
  } else if (interrupted) {
    error.value = "已切换生成方式，素材添加已取消。";
  }
});
onBeforeUnmount(() => {
  current?.abort();
  clearPreviews();
});

function add(items: Omit<PickerItem, "source">[]) {
  const files = [...props.files];
  for (const [index, item] of items.entries()) {
    const slot = slots.value[index];
    if (
      !slot ||
      !validFileId(item.file_id) ||
      item.type !== slot.type ||
      (slot.max_bytes && item.size_bytes && item.size_bytes > slot.max_bytes) ||
      files.some((f) => f.file_id === item.file_id)
    ) {
      error.value = "素材类型、大小或数量不匹配，请检查是否重复添加。";
      for (const entry of items)
        if (entry.url.startsWith("blob:")) URL.revokeObjectURL(entry.url);
      return;
    }
    const file = { file_id: item.file_id, role: slot.role };
    const last = files.findIndex((f) => f.role === "last_frame");
    if (file.role === "first_frame" && last !== -1) files.splice(last, 0, file);
    else files.push(file);
  }
  for (const item of items) previews.value[item.file_id] = item;
  emit("update:files", files);
}

function pick(items: PickerItem[]) {
  choosing.value = false;
  error.value = "";
  add(items);
}

async function importReference() {
  const app = props.app;
  if (hiDataApi || !app || !selectedRole.value || busy.value) return;
  const id = materialId(reference.value, app, window.location.origin);
  if (!id) {
    error.value = "请输入素材 ID、asset://ID 或当前应用的 HiSpeed 素材链接。";
    return;
  }
  const controller = begin(0);
  try {
    const file = await api.file(app, id, controller.signal);
    if (controller.signal.aborted || app !== props.app) return;
    if (file.file_id !== id) throw new Error("素材编号不匹配，请重新选择。");
    add([{ ...file, url: api.fileUrl(app, id) }]);
    if (!error.value) reference.value = "";
  } catch (reason) {
    if (!controller.signal.aborted)
      error.value = humanError(reason) + " 请尝试从素材库选择或重新上传。";
  } finally {
    finish(controller);
  }
}

function chooseFiles(event: Event) {
  const field = event.target as HTMLInputElement;
  const pending = upload(field.files);
  field.value = "";
  return pending;
}

async function upload(list?: FileList | null) {
  const files = Array.from(list || []);
  const app = props.app;
  const roles = slots.value;
  if (!files.length || !app || !roles.length || busy.value) return;
  if (files.length > roles.length) {
    error.value = "本次最多可添加 " + roles.length + " 个素材。";
    return;
  }
  for (const [index, file] of files.entries()) {
    const slot = roles[index]!;
    if (slot.max_bytes && file.size > slot.max_bytes) {
      error.value =
        file.name + " 超出单个文件上限 " + sizeLabel(slot.max_bytes) + "。";
      return;
    }
    if (
      !file.size ||
      (file.type && !acceptedTypes[slot.type]?.split(",").includes(file.type))
    ) {
      error.value = file.name + " 为空或类型与素材用途不匹配，请重新选择。";
      return;
    }
  }

  const controller = begin(files.length);

  // Preserve selection order. A partial batch could turn references into
  // frames or silently promote a tail frame, so apply the batch atomically.
  const results: UploadedFile[] = [];
  const failures: string[] = [];
  let next = 0;
  async function worker() {
    while (!controller.signal.aborted && next < files.length) {
      const index = next++;
      const file = files[index]!;
      try {
        results[index] = await api.upload(app, file, controller.signal);
      } catch (reason) {
        failures.push(file.name + " · " + humanError(reason));
      } finally {
        if (!controller.signal.aborted) finished.value++;
      }
    }
  }
  try {
    await Promise.all(
      Array.from({ length: Math.min(3, files.length) }, worker),
    );
    if (controller.signal.aborted || props.app !== app) return;
    if (failures.length) {
      error.value =
        failures[0] +
        (failures.length > 1 ? "，共 " + failures.length + " 个失败。" : "");
      if (files.length > 1) {
        if (
          !results[0] &&
          !images.value.length &&
          files.length === 2 &&
          (roles[1]?.role === "last_frame" ||
            props.mode === "first-last" ||
            (roles[0]?.type === "image" &&
              props.autoVideoModes?.includes("first-last")))
        )
          error.value += " 首帧未上传成功。";
        error.value += " 本次选择的素材均未添加，请重新选择。";
        if (!hiDataApi && results.some(Boolean))
          error.value += "已上传的素材可在素材库中复用。";
      }
      return;
    }
    add(
      results.map((result, index) => ({
        ...result,
        url: URL.createObjectURL(files[index]!),
      })),
    );
  } finally {
    finish(controller);
  }
}
</script>

<style scoped>
.dev-file-inputs {
  grid-template-columns: minmax(0, 1fr);
  overflow-wrap: anywhere;
}
.dev-file-inputs > * {
  min-width: 0;
}
.dev-file-inputs ul {
  margin: 0;
  padding-left: 18px;
}
.dev-upload-dropzone:focus-within {
  outline: 2px solid var(--ws-primary);
  outline-offset: 2px;
}
.dev-upload-dropzone input[type="file"] {
  height: 100%;
}
.dev-material-reference {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  margin-top: 8px;
}
.dev-material-reference input {
  min-width: 0;
}
.dev-upload-progress {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: space-between;
}
</style>
