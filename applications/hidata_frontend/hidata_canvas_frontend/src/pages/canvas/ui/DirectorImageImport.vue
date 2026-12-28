<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import type { DirectorScene } from "../../../features/canvas/model/director-studio";
const props = defineProps<{
  open: boolean;
  apply: (scene: DirectorScene, replace: boolean) => void;
  references: { name: string; url: string }[];
  upload: (file: File) => Promise<{ url: string }>;
  readImage: (url: string) => Promise<Blob>;
}>();
const emit = defineEmits<{
  close: [];
  busy: [value: boolean];
}>();
const input = ref<HTMLInputElement>(),
  panel = ref<HTMLElement>();
const file = ref<File>(),
  sourceUrl = ref(""),
  preview = ref("");
const tab = ref<"upload" | "history">("upload"),
  replace = ref(false);
const loading = ref(false);
const working = ref(false),
  error = ref(""),
  status = ref("");
const history = ref<{ name: string; url: string }[]>([]);
const references = computed(() => [
  ...new Map(
    [...history.value, ...props.references].map((item) => [item.url, item]),
  ).values(),
]);
let returnFocus: HTMLElement | undefined;
let disposed = false,
  revision = 0;
function trapFocus(event: KeyboardEvent) {
  const targets = Array.from(
    panel.value?.querySelectorAll<HTMLElement>(
      'button:not(:disabled), input:not(:disabled):not([hidden]), [tabindex="0"]',
    ) || [],
  ).filter((item) => item.getClientRects().length);
  const first = targets[0],
    last = targets.at(-1);
  if (
    event.shiftKey &&
    (document.activeElement === first || document.activeElement === panel.value)
  ) {
    event.preventDefault();
    last?.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first?.focus();
  }
}
function releasePreview() {
  if (preview.value.startsWith("blob:")) URL.revokeObjectURL(preview.value);
}
function chooseFile(value?: File) {
  if (!value || working.value) return;
  error.value = "";
  if (
    !["image/jpeg", "image/png", "image/webp"].includes(value.type) ||
    value.size > 20 * 1024 * 1024
  ) {
    error.value = "请选择 20 MB 以内的 JPG、PNG 或 WebP 图片";
    return;
  }
  revision++;
  releasePreview();
  file.value = value;
  sourceUrl.value = "";
  preview.value = URL.createObjectURL(value);
}
async function chooseReference(url: string) {
  if (working.value) return;
  const current = ++revision;
  loading.value = true;
  error.value = "";
  try {
    const blob = await props.readImage(url);
    if (disposed || current !== revision) return;
    releasePreview();
    file.value = undefined;
    sourceUrl.value = url;
    preview.value = URL.createObjectURL(blob);
  } catch {
    if (current === revision) error.value = "参考图加载失败，请重新选择";
  } finally {
    if (current === revision) loading.value = false;
  }
}
async function generate() {
  if (!preview.value || working.value || loading.value) return;
  working.value = true;
  emit("busy", true);
  error.value = "";
  const shouldReplace = replace.value;
  status.value = "正在识别人物与手脚位置…";
  try {
    const image = new Image();
    image.src = preview.value;
    await image.decode();
    if (image.naturalWidth * image.naturalHeight > 40_000_000)
      throw new Error("图片尺寸过大，请缩小到 4000 万像素以内后重试");
    const { importDirectorImage } =
      await import("../../../features/canvas/model/director-image-import");
    await nextTick();
    const scene = await importDirectorImage(image);
    if (disposed) return;
    status.value = "正在保存参考图片…";
    const url = file.value
      ? (await props.upload(file.value)).url
      : sourceUrl.value;
    if (disposed) return;
    scene.objects.forEach((item) => {
      item.referenceUrl = url;
    });
    history.value.unshift({ name: file.value?.name || "识图参考", url });
    history.value = history.value.slice(0, 20);
    props.apply(scene, shouldReplace);
    status.value = `已导入 ${scene.objects.length} 位角色，可在姿势面板继续调整`;
    emit("close");
  } catch (reason) {
    if (!disposed)
      error.value =
        reason instanceof Error ? reason.message : "识图失败，请重试";
  } finally {
    working.value = false;
    emit("busy", false);
  }
}
watch(
  () => props.open,
  async (open) => {
    if (open) {
      returnFocus = document.activeElement as HTMLElement;
      await nextTick();
      panel.value?.focus();
    } else {
      await nextTick();
      if (returnFocus?.isConnected && !returnFocus.matches(":disabled"))
        returnFocus.focus();
      else panel.value?.closest("dialog")?.focus();
    }
  },
);
onBeforeUnmount(() => {
  disposed = true;
  revision++;
  releasePreview();
});
</script>

<template>
  <div
    v-show="open"
    class="director-import-overlay"
    @pointerdown.stop
    @keydown.stop
    @keydown.tab="trapFocus"
    @keydown.esc.prevent="emit('close')"
  >
    <section
      ref="panel"
      class="director-import-dialog"
      role="dialog"
      aria-modal="true"
      aria-labelledby="director-import-title"
      tabindex="-1"
    >
      <header>
        <h3 id="director-import-title">AI 识图导入</h3>
        <button aria-label="关闭识图导入" @click="emit('close')">✕</button>
      </header>
      <div class="director-import-tabs">
        <button :aria-pressed="tab === 'upload'" @click="tab = 'upload'">
          本地上传</button
        ><button :aria-pressed="tab === 'history'" @click="tab = 'history'">
          历史 / 画布参考
        </button>
      </div>
      <fieldset :disabled="working">
        <template v-if="tab === 'upload'">
          <input
            ref="input"
            type="file"
            accept="image/jpeg,image/png,image/webp"
            hidden
            @change="
              chooseFile(($event.target as HTMLInputElement).files?.[0]);
              ($event.target as HTMLInputElement).value = '';
            "
          />
          <button
            class="director-import-drop"
            @click="input?.click()"
            @dragover.prevent
            @drop.prevent="chooseFile($event.dataTransfer?.files[0])"
          >
            <img v-if="preview" :src="preview" alt="待识别的站位参考" />
            <span>{{
              preview ? "点击或拖入图片替换" : "点击上传图片，或拖拽图片至此处"
            }}</span>
            <small>JPG / PNG / WebP · 最大 20 MB</small>
          </button>
        </template>
        <div v-else class="director-import-history">
          <p v-if="!references.length" class="director-muted">
            暂无参考图片，先上传一张图片。
          </p>
          <button
            v-for="item in references"
            :key="item.url"
            :aria-pressed="sourceUrl === item.url"
            @click="chooseReference(item.url)"
          >
            {{ item.name }}
          </button>
          <img v-if="preview" :src="preview" alt="已选择的参考图" />
        </div>
        <p class="director-muted">
          识别最多 8
          位全身人物的站位与手脚姿态，生成可编辑素模。单张图片的深度为估计值，暂不还原建筑、家具或人物外观。
        </p>
        <div class="director-import-modes">
          <label
            ><input
              v-model="replace"
              type="radio"
              :value="false"
            />插入当前导演台<small>保留现有布景、角色与机位</small></label
          >
          <label
            ><input
              v-model="replace"
              type="radio"
              :value="true"
            />替换当前导演台<small
              >替换布景、角色、机位和动画，可撤销</small
            ></label
          >
        </div>
      </fieldset>
      <p v-if="error" class="director-import-error" role="alert">{{ error }}</p>
      <p v-if="status" role="status">{{ status }}</p>
      <footer>
        <small>关闭此窗口后仍会继续；完成后导入当前片场。</small
        ><button :disabled="working || loading || !preview" @click="generate">
          {{ working ? "正在生成…" : "生成站位参考" }}
        </button>
      </footer>
    </section>
  </div>
</template>
