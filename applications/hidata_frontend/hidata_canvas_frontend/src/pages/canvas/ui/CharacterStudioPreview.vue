<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { drawCharacterView } from "../../../features/canvas/model/character-framing";
import { characterControls } from "../../../features/canvas/model/character-studio";
import type { createCharacterPreview } from "../../../features/canvas/model/character-preview";
import { characterCutout } from "./character-cutout";
const props = defineProps<{
  url: string;
  originalUrl: string;
  values: Record<string, number>;
  compare: boolean;
  bodyPreview: boolean;
  frame: "half" | "full";
  readImage: (url: string) => Promise<Blob>;
}>();
const emit = defineEmits<{ availableControls: [ids: string[]] }>();
const canvas = ref<HTMLCanvasElement>();
const view = ref<HTMLCanvasElement>();
let availableControls: string[] = [];
const originalUrl = ref("");
const originalError = ref("");
// Compare a fresh template or import at the same crop and zoom as the edit.
const compareCurrentSource = computed(
  () => props.compare && props.url === props.originalUrl,
);
const compareEarlierVersion = computed(
  () => props.compare && props.url !== props.originalUrl,
);
let originalRevision = 0;
watch(
  () => (props.originalUrl !== props.url ? props.originalUrl : ""),
  async (url) => {
    const token = ++originalRevision;
    if (originalUrl.value) URL.revokeObjectURL(originalUrl.value);
    originalUrl.value = "";
    originalError.value = "";
    if (!url) return;
    try {
      const blob = await characterCutout(await props.readImage(url), url);
      if (token === originalRevision)
        originalUrl.value = URL.createObjectURL(blob);
    } catch {
      if (token === originalRevision)
        originalError.value = "原图读取失败，请重新打开角色后重试";
    }
  },
  { immediate: true },
);
const previewUrl = ref(""),
  ready = ref(false),
  imageReady = ref(false),
  loading = ref(false),
  message = ref("");
let sourceImage: HTMLImageElement | undefined;
let revision = 0,
  objectUrl = "",
  renderer: ReturnType<typeof createCharacterPreview> | undefined;
watch(
  () => props.url,
  async (url) => {
    const token = ++revision;
    ready.value = false;
    imageReady.value = false;
    sourceImage = undefined;
    availableControls = [];
    emit("availableControls", []);
    message.value = "";
    loading.value = !!url;
    renderer?.dispose();
    renderer = undefined;
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = "";
    previewUrl.value = "";
    if (!url) return;
    try {
      const blob = await characterCutout(await props.readImage(url), url);
      if (token !== revision) return;
      objectUrl = URL.createObjectURL(blob);
      previewUrl.value = objectUrl;
      const image = new Image();
      image.src = objectUrl;
      await image.decode();
      if (token !== revision) return;
      sourceImage = image;
      await nextTick();
      if (token !== revision) return;
      imageReady.value = true;
      if (view.value) drawCharacterView(view.value, image, props.frame);
      // Probe once before MediaPipe to avoid displaying its raw CSP abort message.
      await WebAssembly.compile(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0]));
      message.value = props.bodyPreview
        ? "正在识别人物关节，准备身材预览…"
        : "正在识别五官，准备局部预览…";
      const {
        detectCharacterFace,
        detectCharacterBody,
        detectCharacterFaceFromBody,
        createCharacterPreview,
      } = await import("../../../features/canvas/model/character-preview");
      const [face, bodyResult] = await Promise.all([
        detectCharacterFace(image)
          .then((points) => ({ points, error: "" }))
          .catch((error) => ({ points: [], error: String(error) })),
        detectCharacterBody(image)
          .then((points) => ({ points, error: "" }))
          .catch((error) => ({ points: [], error: String(error) })),
      ]);
      if (token !== revision) return;
      let faceResult = face;
      if (!face.points.length && bodyResult.points.length)
        faceResult = await detectCharacterFaceFromBody(image, bodyResult.points)
          .then((points) => ({ points, error: "" }))
          .catch(() => face);
      const points = faceResult.points;
      if (!points.length && !bodyResult.points.length)
        throw new Error(bodyResult.error || faceResult.error);
      if (token !== revision) return;
      await nextTick();
      if (!canvas.value || token !== revision) return;
      renderer = createCharacterPreview(
        canvas.value,
        image,
        points,
        bodyResult.points,
      );
      const bodyControls = renderer.render(props.values);
      availableControls = [
        ...characterControls
          .filter((c) => c.preview && c.group !== "身材" && points.length)
          .map((c) => c.id),
        ...bodyControls,
      ];
      emit("availableControls", availableControls);
      ready.value = true;
      if (view.value)
        renderer.drawView(view.value, props.frame, compareCurrentSource.value);
      message.value =
        props.bodyPreview && !bodyControls.length
          ? "未检测到完整躯干；请导入单人全身照，或确认生成后查看身材效果"
          : "基础精修、塑形可免费保存；AI 项目需确认生成";
    } catch (error) {
      if (token === revision)
        message.value = imageReady.value
          ? "局部调整预览暂不可用，仍可切换构图并使用 AI 生成"
          : "图片读取失败，请重新打开角色或重新导入";
    } finally {
      if (token === revision) loading.value = false;
    }
  },
  { immediate: true },
);
watch(
  () => [props.values, props.frame, compareCurrentSource.value],
  () => {
    renderer?.render(props.values);
    if (view.value) {
      if (renderer)
        renderer.drawView(view.value, props.frame, compareCurrentSource.value);
      else if (sourceImage)
        drawCharacterView(view.value, sourceImage, props.frame);
    }
  },
  { deep: true },
);
async function captureAdjustments(): Promise<Blob | null> {
  if (!characterControls.some((item) => item.preview && props.values[item.id]))
    return null;
  // Optional reference only: slow/unavailable local detection must not block AI.
  if (loading.value) return null;
  if (
    !ready.value ||
    !canvas.value ||
    !renderer ||
    !availableControls.some((id) => props.values[id])
  )
    return null;
  // WebGL's drawing buffer may be cleared between frames. Render immediately before capture.
  renderer.render(props.values);
  return new Promise((resolve, reject) =>
    canvas.value!.toBlob(
      (blob) =>
        blob ? resolve(blob) : reject(new Error("无法读取调整预览，请重试")),
      "image/png",
    ),
  );
}
defineExpose({ captureAdjustments });
onBeforeUnmount(() => {
  revision++;
  originalRevision++;
  if (originalUrl.value) URL.revokeObjectURL(originalUrl.value);
  renderer?.dispose();
  if (objectUrl) URL.revokeObjectURL(objectUrl);
});
</script>
<template>
  <div class="character-preview">
    <img
      v-if="compareEarlierVersion && originalUrl"
      :src="originalUrl"
      alt="调整前原图"
      class="character-preview__comparison"
    />
    <span
      v-if="compareEarlierVersion && !originalUrl"
      class="character-preview__original"
      >{{ originalError || "正在读取原图…" }}</span
    >
    <p v-if="message" class="character-preview__notice" role="status">
      {{ message }}
    </p>
    <img
      v-if="previewUrl"
      :src="previewUrl"
      alt="角色原图"
      :class="{ 'is-hidden': imageReady || compareEarlierVersion }"
    />
    <canvas ref="canvas" :key="url" aria-hidden="true" class="is-hidden" />
    <canvas
      ref="view"
      :aria-label="compare ? '角色原图对比' : '角色局部调整预览'"
      :class="{ 'is-hidden': !imageReady || compareEarlierVersion }"
    />
    <div
      v-if="loading && !previewUrl"
      class="character-preview__empty"
      role="status"
    >
      正在读取角色图片…
    </div>
    <span v-if="url && !compare" class="character-preview__frame" role="status">
      {{ frame === "half" ? "半身构图预览" : "全身 · 完整适配原图" }}
      <small v-if="frame === 'full'">原图缺少的身体部分需 AI 生成补全</small>
    </span>
    <span v-if="compare && url" class="character-preview__original">原图</span>
  </div>
</template>
