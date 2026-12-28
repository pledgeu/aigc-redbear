<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import type { CanvasNode } from "../../../entities/canvas/model/types";
import { isModelVisible, modelDisplayName } from "../../../entities/generation-model/model/catalog";
import type { EnabledModel } from "../../../entities/generation-model/model/catalog";
import { getNodeOutputUrl } from "../../../features/canvas/model/media-presentation";
import {
  characterCategories,
  characterRegions,
  characterVoiceOptions,
  matchCharacterVoice,
  characterSheetModel,
  characterModelOptions,
  characterPortraitSelection,
  characterReferences,
  characterControls,
  characterPresets,
  cloneCharacter,
  faceGroups,
  featureOptions,
  hairOptions,
  makeupOptions,
  newCharacterDraft,
  outfitOptions,
  type CharacterCategory,
  type CharacterDraft,
  type CharacterPreset,
  type CharacterVersion,
} from "../../../features/canvas/model/character-studio";
import { useCharacterAdjustmentHistory } from "../../../features/canvas/model/character-adjustment-history";
import { characterVersions } from "../../../features/canvas/model/character-library";
import CharacterModelSelect from "./CharacterModelSelect.vue";
import CharacterGallery from "./CharacterGallery.vue";
import CharacterAssetPicker, {
  type PortraitSource,
} from "./CharacterAssetPicker.vue";
import CharacterStudioStart from "./CharacterStudioStart.vue";
import CharacterStudioPreview from "./CharacterStudioPreview.vue";
const props = defineProps<{
  visible: boolean;
  nodes: CanvasNode[];
  models: EnabledModel[];
  readonly: boolean;
  upload: (file: File) => Promise<{ url: string }>;
  readImage: (url: string) => Promise<Blob>;
  generate: (
    draft: CharacterDraft,
    audio?: boolean,
  ) => Promise<CharacterVersion>;
  save: (
    draft: CharacterDraft,
    result: CharacterVersion,
    add: boolean,
    sheetModel?: string,
  ) => Promise<string>;
  removeFromLibrary: (ids: string[]) => Promise<void>;
  quote: (draft: CharacterDraft, audio?: boolean) => number;
}>();
const emit = defineEmits<{ close: [] }>();
const preview = ref<InstanceType<typeof CharacterStudioPreview>>();
const dialog = ref<HTMLElement>(),
  uploadInput = ref<HTMLInputElement>(),
  referenceInput = ref<HTMLInputElement>();
const screen = ref<"library" | "create" | "edit">("library");
const canvasFirst = ref(false);
const choosingCanvasFormat = ref(false);
const pickingAsset = ref(false),
  referenceMenu = ref(false);
const category = ref<CharacterCategory>("face"),
  group = ref("皮肤"),
  styleTab = ref("造型"),
  outfitEra = ref("现代");
const draft = ref(newCharacterDraft()),
  versions = ref<CharacterVersion[]>([]),
  versionIndex = ref(-1),
  busy = ref(""),
  error = ref(""),
  notice = ref(""),
  compareHeld = ref(false),
  comparePinned = ref(false),
  audioUrl = ref("");
const availableControls = ref<string[]>([]);
const previewValues = computed(() => ({
  ...draft.value.values,
  freckles:
    draft.value.values.freckles ||
    (draft.value.selections.feature?.includes("雀斑") ? 55 : 0),
}));
const bodyPreview = computed(
  () =>
    category.value === "body" ||
    characterControls.some(
      (c) => c.group === "身材" && c.preview && draft.value.values[c.id],
    ),
);
const adjustmentHistory = useCharacterAdjustmentHistory(draft);
const compare = computed(() => compareHeld.value || comparePinned.value);
const originalSourceUrl = computed(
  () =>
    draft.value.originalSourceUrl || versions.value[0]?.url || sourceUrl.value,
);
let compareStarted = 0,
  suppressCompareClick = false;
function startCompare() {
  compareStarted = Date.now();
  compareHeld.value = true;
}
function endCompare() {
  suppressCompareClick = Date.now() - compareStarted > 180;
  compareHeld.value = false;
}
function toggleCompare() {
  if (!suppressCompareClick) comparePinned.value = !comparePinned.value;
  suppressCompareClick = false;
}
const voiceOptions = computed(() => characterVoiceOptions(audioModel.value));
function chooseVoice() {
  draft.value.voice.selectionMode = "manual";
  audioUrl.value = "";
  delete draft.value.voice.previewUrl;
}
function autoVoice() {
  draft.value.voice.selectionMode = "auto";
  matchCharacterVoice(draft.value, voiceOptions.value);
  audioUrl.value = "";
  delete draft.value.voice.previewUrl;
}
let opener: HTMLElement | null = null,
  requestRevision = 0;
const visibleImages = computed(() =>
  props.models.filter(model => model.model_type === "image" && isModelVisible(model)),
);
const imageOptions = computed(() =>
  characterModelOptions(visibleImages.value, characterReferences(draft.value).length > 0, draft.value.model || "").map(option => ({ ...option, label: modelDisplayName(props.models, option.model.code) })),
);
const portrait = computed(() =>
  characterPortraitSelection(imageOptions.value, draft.value.model || ""),
);
const imageModel = computed(() => portrait.value?.model);
const audioModels = computed(() =>
  props.models.filter((m) => m.model_type === "audio" && isModelVisible(m)),
);
const audioModel = computed(() =>
  audioModels.value.find((m) => m.code === draft.value.voice.model),
);
const audioSupports = (parameter: string) =>
  audioModel.value?.capabilities?.parameters?.includes(parameter) ?? true;
const clonedVoice = computed(
  () => audioModel.value?.capabilities?.speaker_type === "cloned",
);
const result = computed(() => versions.value[versionIndex.value]);
const sourceUrl = computed(() => result.value?.url || draft.value.sourceUrl);
watch(
  [
    voiceOptions,
    () => draft.value.gender,
    () => draft.value.description,
    () => draft.value.id,
  ],
  () => {
    if (!clonedVoice.value) {
      const previous = draft.value.voice.speaker;
      matchCharacterVoice(draft.value, voiceOptions.value);
      if (previous !== draft.value.voice.speaker) {
        audioUrl.value = "";
        delete draft.value.voice.previewUrl;
      }
    }
  },
  { immediate: true, flush: "sync" },
);
watch(
  () => [
    draft.value.id,
    draft.value.voice.model,
    draft.value.voice.speaker,
    draft.value.voice.text,
    draft.value.voice.speed,
    draft.value.voice.pitch,
    draft.value.voice.volume,
  ],
  (next, previous) => {
    if (
      next[0] === previous?.[0] &&
      next.some((value, index) => value !== previous[index])
    ) {
      audioUrl.value = "";
      delete draft.value.voice.previewUrl;
    }
  },
  { flush: "sync" },
);
const controls = computed(() =>
  characterControls.filter(
    (c) => c.group === (category.value === "body" ? "身材" : group.value),
  ),
);
const hasAdjustments = computed(
  () =>
    Object.values(draft.value.values).some(Boolean) ||
    Object.values(draft.value.selections).some((v) => v && v !== "保持原样") ||
    !!draft.value.detail.trim() ||
    !!draft.value.referenceUrl ||
    (!!result.value &&
      (["frame", "gender", "age", "description"] as const).some(
        (key) => result.value!.draft[key] !== draft.value[key],
      )),
);
const cost = computed(() =>
  (category.value === "voice" ? draft.value.voice.model : imageModel.value)
    ? props.quote(draft.value, category.value === "voice")
    : 0,
);
const localSaveAvailable = computed(() => {
  if (!sourceUrl.value || !hasAdjustments.value || !result.value) return false;
  return (
    Object.entries(draft.value.values).every(
      ([id, value]) => !value || availableControls.value.includes(id),
    ) &&
    !Object.values(draft.value.selections).some(
      (value) => value && value !== "保持原样",
    ) &&
    !draft.value.detail.trim() &&
    !draft.value.referenceUrl &&
    (["frame", "gender", "age", "description"] as const).every(
      (key) => draft.value[key] === result.value!.draft[key],
    )
  );
});
const importableImages = computed(() =>
  props.nodes.filter((node) => {
    const url = getNodeOutputUrl(node);
    return (
      node.type === "image" &&
      !node.data?.hiddenFromCanvas &&
      !!url &&
      !["running", "uploading", "failed"].includes(node.status) &&
      !/^(blob:|data:)/i.test(url)
    );
  }),
);
const locked = computed(() => !!busy.value || props.readonly);
watch(
  () => props.visible,
  async (visible) => {
    choosingCanvasFormat.value = false;
    if (visible) {
      screen.value = "library";
      pickingAsset.value = referenceMenu.value = false;
      error.value = notice.value = "";
      opener = document.activeElement as HTMLElement;
      await nextTick();
      dialog.value?.focus();
    } else {
      compareHeld.value = false;
      comparePinned.value = false;
      opener?.focus();
    }
  },
  { immediate: true },
);
watch([screen, pickingAsset], async () => {
  await nextTick();
  if (props.visible) dialog.value?.focus();
});
watch(
  [imageModel, () => draft.value.id, () => draft.value.model],
  () => {
    const model = imageModel.value;
    if (!model) return;
    draft.value.model = model.code;
    const sizes = model.capabilities?.resolutions;
    draft.value.imageResolution = sizes?.length && !sizes.includes("2k") ? sizes[0] : undefined;
  },
  { immediate: true, flush: "sync" },
);
watch(
  [audioModels, () => draft.value.id, () => draft.value.voice.model],
  ([models]) => {
    if (!models.some((m) => m.code === draft.value.voice.model))
      draft.value.voice.model =
        models.find((m) => m.capabilities?.speaker_type === "system")?.code ||
        models[0]?.code ||
        "";
  },
  { immediate: true, flush: "sync" },
);
function applyVoiceModel() {
  draft.value.voice.selectionMode = "auto";
  if (clonedVoice.value) draft.value.voice.speaker = "";
  else matchCharacterVoice(draft.value, voiceOptions.value);
  audioUrl.value = "";
  delete draft.value.voice.previewUrl;
}
function defaults() {
  draft.value.voice.model =
    audioModels.value.find((m) => m.capabilities?.speaker_type === "system")
      ?.code ||
    audioModels.value[0]?.code ||
    "";
}
function begin() {
  requestRevision++;
  draft.value = newCharacterDraft();
  uploadedTemplate = undefined;
  compareHeld.value = false;
  comparePinned.value = false;
  defaults();
  versions.value = [];
  versionIndex.value = -1;
  audioUrl.value = "";
  error.value = "";
  notice.value = "";
  screen.value = "edit";
  category.value = "face";
  group.value = "皮肤";
  adjustmentHistory.reset();
}
let uploadedTemplate: { image: string; url: string } | undefined;

function usePortrait(url: string) {
  draft.value.sourceUrl = draft.value.originalSourceUrl = url;
  versions.value = [{ nodeId: "", url, draft: cloneCharacter(draft.value) }];
  versionIndex.value = 0;
  adjustmentHistory.reset();
}
function openCreate() {
  begin();
  screen.value = "create";
}
function backToLibrary() {
  screen.value = "library";
  error.value = notice.value = "";
  referenceMenu.value = false;
}
function openAssets(fromCanvas = false) {
  canvasFirst.value = fromCanvas;
  referenceMenu.value = false;
  pickingAsset.value = true;
}
function importPortrait(source: PortraitSource) {
  if (locked.value) return;
  pickingAsset.value = false;
  if (screen.value === "library") begin();
  if (draft.value.name === "未命名角色" && source.name)
    draft.value.name = source.name;
  draft.value.sourceNodeId = source.nodeId || "";
  error.value = notice.value = "";
  usePortrait(source.url);
}
function editGalleryNode(node: CanvasNode, add: boolean) {
  openNode(node);
  if (add && screen.value === "edit" && !error.value) choosingCanvasFormat.value = true;
}
function editGalleryPreset(preset: CharacterPreset, add: boolean) {
  chooseTemplate(preset);
  if (add) choosingCanvasFormat.value = true;
}
function chooseTemplate(preset: CharacterPreset) {
  if (locked.value) return;
  begin();
  const { name, gender, age, region, description } = preset;
  Object.assign(draft.value, { name, gender, age, region, description });
  usePortrait(preset.image);
}
async function readStudioImage(url: string) {
  if (!characterPresets.some((preset) => preset.image === url))
    return props.readImage(url);
  const response = await fetch(url);
  if (!response.ok) throw new Error("角色模板读取失败，请重试");
  return response.blob();
}
// Preview bundled portraits locally. Persist an owned media URL for saved characters and generation references.
async function storeTemplateSource(snapshot: CharacterDraft) {
  const preset = characterPresets.find(
    (p) =>
      p.image === snapshot.originalSourceUrl || p.image === snapshot.sourceUrl,
  );
  if (!preset) return;
  if (uploadedTemplate?.image !== preset.image) {
    const blob = await readStudioImage(preset.image);
    const { url } = await props.upload(
      new File([blob], preset.name + ".jpg", { type: "image/jpeg" }),
    );
    uploadedTemplate = { image: preset.image, url };
  }
  if (snapshot.sourceUrl === preset.image)
    snapshot.sourceUrl = uploadedTemplate.url;
  if (snapshot.originalSourceUrl === preset.image)
    snapshot.originalSourceUrl = uploadedTemplate.url;
}
function openNode(node: CanvasNode) {
  if (locked.value) return;
  uploadedTemplate = undefined;
  if (["running", "uploading"].includes(node.status)) {
    error.value = "角色仍在处理中，完成后可继续编辑";
    return;
  }
  const outputUrl = getNodeOutputUrl(node);
  const url = outputUrl || node.data?.characterStudio?.draft?.sourceUrl || "";
  requestRevision++;
  draft.value = node.data?.characterStudio?.draft
    ? cloneCharacter(node.data.characterStudio.draft)
    : newCharacterDraft();
  draft.value.name = node.name.replace(/ · 角色造型$/, "");
  delete draft.value.adjustmentPreviewUrl;
  draft.value.originalSourceUrl ||= draft.value.sourceUrl || url;
  draft.value.sourceUrl = url;
  compareHeld.value = false;
  comparePinned.value = false;
  draft.value.sourceNodeId = node.id;
  if (outputUrl) {
    draft.value.values = {};
    draft.value.selections = {};
    draft.value.detail = "";
    draft.value.referenceUrl = "";
  }
  versions.value = characterVersions(props.nodes, draft.value.id);
  if (!versions.value.length && url)
    versions.value = [
      { nodeId: node.id, url, draft: cloneCharacter(draft.value) },
    ];
  if (
    draft.value.originalSourceUrl &&
    !versions.value.some((v) => v.url === draft.value.originalSourceUrl)
  ) {
    const original = cloneCharacter(draft.value);
    original.sourceUrl = original.originalSourceUrl!;
    original.sourceNodeId = "";
    original.values = {};
    original.selections = {};
    original.detail = original.referenceUrl = "";
    versions.value.unshift({
      nodeId: "",
      url: original.sourceUrl,
      draft: original,
    });
  }
  const selected = versions.value.findIndex((v) => v.nodeId === node.id);
  versionIndex.value = selected >= 0 ? selected : versions.value.length - 1;
  if (node.status !== "failed" && result.value)
    draft.value = cloneCharacter(result.value.draft);
  audioUrl.value = draft.value.voice.previewUrl || "";
  screen.value = "edit";
  category.value = "face";
  group.value = "皮肤";
  error.value =
    node.status === "failed" ? node.error || "上次生成失败，可调整后重试" : "";
  notice.value = "";
  adjustmentHistory.reset();
}
function changeCategory(id: CharacterCategory) {
  category.value = id;
  // Category navigation must preserve the user's explicit framing choice.
}
async function uploadFile(event: Event, reference = false) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0];
  input.value = "";
  if (!file || locked.value) return;
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
    error.value = "请选择 JPG、PNG 或 WebP 图片";
    return;
  }
  if (file.size > 20 * 1024 * 1024) {
    error.value = "请选择不超过 20 MB 的图片";
    return;
  }
  busy.value = "正在上传图片";
  error.value = "";
  try {
    const uploaded = await props.upload(file);
    if (reference) draft.value.referenceUrl = uploaded.url;
    else {
      // Replace the draft only after upload succeeds.
      if (
        screen.value === "library" ||
        (screen.value === "edit" && sourceUrl.value)
      )
        begin();
      draft.value.sourceNodeId = "";
      if (screen.value !== "create" || draft.value.name === "未命名角色")
        draft.value.name = file.name.replace(/\.[^.]+$/, "");
      draft.value.frame = "full";
      usePortrait(uploaded.url);
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : "上传失败，请重试";
  } finally {
    busy.value = "";
  }
}
async function run() {
  if (locked.value) return;
  const audio = category.value === "voice",
    token = ++requestRevision,
    snapshot = cloneCharacter(draft.value);
  delete snapshot.adjustmentPreviewUrl;
  if (!audio && !imageModel.value) {
    error.value = "当前没有可用的角色图像模型，请启用后重试";
    return;
  }
  busy.value = audio ? "正在生成角色试听" : "正在生成角色造型";
  error.value = "";
  notice.value = "";
  try {
    await storeTemplateSource(snapshot);
    if (!audio) {
      const blob = await preview.value?.captureAdjustments().catch(() => null);
      if (blob) {
        busy.value = "正在准备局部调整参考";
        const uploaded = await props.upload(
          new File([blob], "character-adjustments.png", { type: "image/png" }),
        );
        snapshot.adjustmentPreviewUrl = uploaded.url;
      }
      const maximum = imageModel.value?.capabilities?.max_reference_images;
      if (
        maximum !== undefined &&
        characterReferences(snapshot).length > maximum
      )
        throw new Error(
          `${portrait.value?.label} 最多支持 ${maximum} 张参考图，请减少参考图后重试`,
        );
      busy.value = `${portrait.value?.label} 正在生成角色造型`;
    }
    const generated = await props.generate(snapshot, audio);
    if (token !== requestRevision) return;
    if (audio) {
      audioUrl.value = generated.url;
      draft.value.voice.previewUrl = generated.url;
    } else {
      draft.value.originalSourceUrl ||= snapshot.sourceUrl;
      compareHeld.value = false;
      comparePinned.value = false;
      delete draft.value.adjustmentPreviewUrl;
      draft.value.sourceUrl = generated.url;
      draft.value.sourceNodeId = generated.nodeId;
      draft.value.values = {};
      draft.value.selections = {};
      draft.value.detail = "";
      draft.value.referenceUrl = "";
      // Keep later versions when branching from an earlier result.
      versions.value.push({ ...generated, draft: cloneCharacter(draft.value) });
      versionIndex.value = versions.value.length - 1;
      adjustmentHistory.reset();
      if (screen.value === "create") screen.value = "edit";
      notice.value = "生成完成，可继续调整或保存角色";
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : "生成失败，请重试";
  } finally {
    busy.value = "";
  }
}
function stepVersion(delta: number) {
  const index = versionIndex.value + delta,
    next = versions.value[index];
  if (!next || locked.value) return;
  versionIndex.value = index;
  draft.value = cloneCharacter(next.draft);
  adjustmentHistory.reset();
  notice.value = "";
  error.value = "";
}
async function saveCharacter(add: boolean, sheet = false) {
  if (locked.value || !result.value || hasAdjustments.value) return;
  choosingCanvasFormat.value = false;
  busy.value = sheet ? "正在提交角色多视图…" : "正在保存角色";
  error.value = "";
  try {
    const snapshot = cloneCharacter(draft.value);
    await storeTemplateSource(snapshot);
    const model = sheet ? characterSheetModel(visibleImages.value, true) : undefined;
    if (sheet && !model) throw new Error("当前没有可用的 Image2 图像编辑模型");
    const nodeId = await props.save(
      snapshot,
      {
        ...result.value,
        url:
          result.value.url === draft.value.sourceUrl
            ? snapshot.sourceUrl
            : result.value.url,
        draft: snapshot,
      },
      add,
      model?.code,
    );
    result.value.nodeId = nodeId;
    draft.value.sourceNodeId = nodeId;
    for (const version of versions.value)
      version.saved = version.nodeId === nodeId;
    notice.value = add ? "角色已保存并添加到画布" : "角色已保存到本画布角色库";
    if (add) emit("close");
  } catch (e) {
    error.value = e instanceof Error ? e.message : "保存失败，请重试";
  } finally {
    busy.value = "";
  }
}
async function saveLocal() {
  if (locked.value || !localSaveAvailable.value) return;
  busy.value = "正在免费保存基础调整";
  error.value = "";
  try {
    const blob = await preview.value?.captureAdjustments();
    if (!blob)
      throw new Error("当前基础调整预览不可用，请等待识别完成或使用 AI 生成");
    const uploaded = await props.upload(
      new File([blob], "character-local.png", { type: "image/png" }),
    );
    const next = cloneCharacter(draft.value);
    await storeTemplateSource(next);
    next.originalSourceUrl ||= next.sourceUrl;
    next.sourceUrl = uploaded.url;
    next.sourceNodeId = "";
    next.values = {};
    next.selections = {};
    delete next.adjustmentPreviewUrl;
    const version: CharacterVersion = {
      nodeId: "",
      url: uploaded.url,
      draft: next,
      saved: true,
    };
    version.nodeId = await props.save(next, version, false);
    next.sourceNodeId = version.nodeId;
    for (const item of versions.value) item.saved = false;
    versions.value.push(version);
    versionIndex.value = versions.value.length - 1;
    draft.value = cloneCharacter(next);
    adjustmentHistory.reset();
    notice.value = "基础调整已保存，未消耗生成积分";
  } catch (e) {
    error.value = e instanceof Error ? e.message : "保存失败，请重试";
  } finally {
    busy.value = "";
  }
}
function reset() {
  draft.value.values = {};
  draft.value.selections = {};
  draft.value.detail = "";
  draft.value.referenceUrl = "";
  if (result.value) {
    for (const key of ["frame", "gender", "age", "description"] as const)
      (draft.value as Record<string, unknown>)[key] = result.value.draft[key];
  }
}
function handleKeys(event: KeyboardEvent) {
  const target = event.target as HTMLElement;
  if (
    (event.ctrlKey || event.metaKey) &&
    event.key.toLowerCase() === "z" &&
    !target.closest("input,textarea,select,[contenteditable=true]") &&
    !locked.value
  ) {
    event.preventDefault();
    if (event.shiftKey) adjustmentHistory.redo();
    else adjustmentHistory.undo();
    return;
  }
  if (event.key === "Escape") {
    event.preventDefault();
    if (pickingAsset.value) pickingAsset.value = false;
    else if (referenceMenu.value) referenceMenu.value = false;
    else if (screen.value !== "library" && !busy.value) backToLibrary();
    else emit("close");
    return;
  }
  if (event.key === "Tab") {
    const focusable = Array.from(
      dialog.value?.querySelectorAll<HTMLElement>(
        'button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),audio[controls],[tabindex="0"]',
      ) || [],
    ).filter((el) => el.getClientRects().length);
    const first = focusable[0],
      last = focusable.at(-1);
    if (
      event.shiftKey &&
      (document.activeElement === first ||
        document.activeElement === dialog.value)
    ) {
      event.preventDefault();
      last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first?.focus();
    }
  }
}
</script>
<template>
  <div
    v-show="visible"
    class="character-studio-backdrop"
    @pointerdown.stop
    @mousedown.stop
    @click.stop
    @keydown.stop="handleKeys"
  >
    <section
      ref="dialog"
      class="character-studio"
      :class="{ 'is-library': screen === 'library' }"
      role="dialog"
      aria-modal="true"
      aria-label="角色造型室"
      tabindex="-1"
    >
      <CharacterAssetPicker
        :canvas-first="canvasFirst"
        v-if="pickingAsset"
        :nodes="importableImages"
        :disabled="locked"
        @cancel="pickingAsset = false"
        @select="importPortrait"
      />
      <CharacterGallery
        v-if="visible && screen === 'library'"
        v-show="!pickingAsset"
        :nodes="nodes"
        :disabled="locked"
        @close="emit('close')"
        @create="openCreate"
        @local="uploadInput?.click()"
        @assets="openAssets"
        :remove-from-library="removeFromLibrary"
        @node="editGalleryNode"
        @preset="editGalleryPreset"
      />
      <template v-if="!pickingAsset && screen !== 'library'">
        <header class="character-studio__header">
          <button
            type="button"
            aria-label="返回角色库"
            :disabled="!!busy"
            @click="backToLibrary"
          >
            ‹
          </button>
          <div v-if="screen === 'edit'">
            <span class="character-studio__eyebrow"
              >CHARACTER STUDIO</span
            >
            <h2>角色造型室</h2>
          </div>
          <button
            type="button"
            class="character-studio__close"
            aria-label="关闭角色造型室"
            @click="emit('close')"
          >
            ×
          </button>
        </header>
      </template>
      <main v-if="!pickingAsset && screen === 'create'" class="role-create">
        <h2>创建你的新角色</h2>
        <form @submit.prevent="run">
          <div class="role-create__reference">
            <button
              type="button"
              aria-label="选择参考图"
              :aria-expanded="referenceMenu"
              :disabled="locked"
              @click="referenceMenu = !referenceMenu"
            >
              <img v-if="sourceUrl" :src="sourceUrl" alt="当前参考图" /><span
                v-else
                >＋</span
              >
            </button>
            <div v-if="referenceMenu" class="role-menu__column">
              <button
                type="button"
                @click="
                  referenceMenu = false;
                  uploadInput?.click();
                "
              >
                从本地上传
              </button>
              <button type="button" @click="openAssets()">
                从我的资产选择
              </button>
              <button
                v-if="sourceUrl"
                type="button"
                @click="
                  draft.sourceUrl = '';
                  draft.originalSourceUrl = '';
                  draft.sourceNodeId = '';
                  versions = [];
                  versionIndex = -1;
                  referenceMenu = false;
                "
              >
                移除参考图
              </button>
            </div>
          </div>
          <textarea
            v-model="draft.description"
            :disabled="locked"
            aria-label="描述你的角色特征"
            placeholder="描述你的角色特征"
            maxlength="2000"
          ></textarea>
          <CharacterModelSelect :options="imageOptions" :selected="imageModel?.code" :disabled="locked" @select="draft.model = $event" />
          <button
            class="role-primary"
            type="submit"
            :disabled="locked || !draft.description.trim() || !imageModel"
          >
            生成角色<span v-if="cost"> · {{ cost }} 积分</span>
          </button>
        </form>
        <p v-if="busy" role="status">{{ busy }}</p>
        <p v-else-if="!imageModel" class="character-parameter-hint">
          当前没有可用的角色图像模型
        </p>
      </main>
      <template v-if="!pickingAsset && screen === 'edit'">
        <div
          class="character-studio__workspace"
          :class="{ 'is-empty': !sourceUrl }"
        >
          <aside class="character-studio__nav">
            <input
              v-model="draft.name"
              aria-label="角色名称"
              maxlength="80"
              :disabled="locked"
              class="character-studio__name"
            />
            <div class="character-studio__identity">
              <select
                v-model="draft.gender"
                aria-label="角色性别"
                :disabled="locked"
              >
                <option>女性</option>
                <option>男性</option>
                <option>不指定</option></select
              ><select
                v-model="draft.age"
                aria-label="角色年龄段"
                :disabled="locked"
              >
                <option>不指定</option>
                <option>青年</option>
                <option>中年</option>
                <option>老年</option>
                <option>儿童</option>
              </select>
              <select
                :value="draft.region || ''"
                aria-label="角色文化区域"
                :disabled="locked"
                @change="
                  draft.region = ($event.target as HTMLSelectElement).value
                "
              >
                <option value="">文化区域</option>
                <option v-for="r in characterRegions" :key="r">{{ r }}</option>
              </select>
            </div>
            <nav aria-label="角色编辑类别">
              <button
                v-for="item in characterCategories"
                :key="item.id"
                type="button"
                :class="{ active: category === item.id }"
                :disabled="!!busy"
                @click="changeCategory(item.id)"
              >
                <span>{{ item.icon }}</span
                >{{ item.label }}
              </button>
            </nav>
            <label class="character-field character-description"
              ><span>角色描述</span
              ><textarea
                v-model="draft.description"
                :disabled="locked"
                rows="4"
                maxlength="2000"
                placeholder="描述面貌、气质、时代与风格…"
              />
            </label>
            <button
              v-if="sourceUrl"
              type="button"
              class="character-text-button"
              :disabled="locked"
              @click="uploadInput?.click()"
            >
              ＋ 导入新角色图片
            </button>
          </aside>
          <main class="character-studio__preview">
            <CharacterStudioStart
              v-if="!sourceUrl"
              @canvas="openAssets(true)"
              :disabled="locked"
              @upload="uploadInput?.click()"
              @choose="chooseTemplate"
            />
            <CharacterStudioPreview
              v-else
              ref="preview"
              :url="sourceUrl"
              :original-url="originalSourceUrl"
              :values="previewValues"
              :compare="compare"
              :body-preview="bodyPreview"
              :frame="draft.frame"
              @available-controls="availableControls = $event"
              :read-image="readStudioImage"
            />
            <div v-if="busy" class="character-studio__progress" role="status">
              <i />{{ busy
              }}<small>任务提交后可关闭面板，稍后从角色库查看结果</small>
            </div>
            <div v-if="versions.length > 1" class="character-version-picker">
              <label
                >角色版本
                <select
                  :value="versionIndex"
                  :disabled="locked || hasAdjustments"
                  @change="
                    stepVersion(
                      Number(($event.target as HTMLSelectElement).value) -
                        versionIndex,
                    )
                  "
                >
                  <option
                    v-for="(version, index) in versions"
                    :key="index"
                    :value="index"
                  >
                    {{ `版本 ${index + 1}`
                    }}{{
                      version.saved
                        ? " · 定稿"
                        : index === 0
                          ? " · 初稿"
                          : " · 修改稿"
                    }}
                  </option>
                </select></label
              >
              <span v-if="hasAdjustments">重置或生成当前调整后可切换版本</span>
            </div>
            <div class="character-studio__preview-tools">
              <div>
                <button
                  type="button"
                  aria-label="撤销调整"
                  title="撤销调整（Ctrl / ⌘ Z）"
                  :disabled="locked || !adjustmentHistory.canUndo.value"
                  @click="adjustmentHistory.undo()"
                >
                  ↶</button
                ><button
                  type="button"
                  aria-label="重做调整"
                  title="重做调整（Ctrl / ⌘ Shift Z）"
                  :disabled="locked || !adjustmentHistory.canRedo.value"
                  @click="adjustmentHistory.redo()"
                >
                  ↷</button
                ><button
                  type="button"
                  :disabled="!sourceUrl || !!busy"
                  aria-label="按住对比原图"
                  title="按住查看原图，松开返回；也可单击切换"
                  :aria-pressed="compare"
                  @pointerdown.prevent="startCompare"
                  @pointerup="endCompare"
                  @click="toggleCompare"
                  @pointerleave="compareHeld = false"
                  @pointercancel="compareHeld = false"
                  @keydown.space.prevent="compareHeld = true"
                  @keydown.enter.prevent="compareHeld = true"
                  @keyup.space="compareHeld = false"
                  @keyup.enter="compareHeld = false"
                  @blur="compareHeld = false"
                >
                  {{ compare ? "原图 · 点击返回" : "按住对比" }}
                </button>
              </div>
              <div
                class="character-frame"
                title="半身可局部查看；原图缺少的全身部分将在确认生成后补全"
              >
                <button
                  type="button"
                  :class="{ active: draft.frame === 'half' }"
                  :aria-pressed="draft.frame === 'half'"
                  :disabled="locked"
                  @click="draft.frame = 'half'"
                >
                  半身</button
                ><button
                  type="button"
                  :class="{ active: draft.frame === 'full' }"
                  :aria-pressed="draft.frame === 'full'"
                  :disabled="locked"
                  @click="draft.frame = 'full'"
                >
                  全身
                </button>
              </div>
            </div>
          </main>
          <aside class="character-studio__parameters">
            <div
              v-if="category === 'face'"
              class="character-tabs character-tabs--face"
              role="tablist"
              aria-label="脸部区域"
            >
              <button
                v-for="name in faceGroups"
                :key="name"
                role="tab"
                type="button"
                :aria-selected="group === name"
                :class="{ active: group === name }"
                @click="group = name"
              >
                {{ name }}
              </button>
            </div>
            <div v-else class="character-studio__parameter-title">
              {{ characterCategories.find((c) => c.id === category)?.label
              }}<small>{{
                category === "voice"
                  ? "选择音色，生成角色试听"
                  : "确认生成后应用到角色"
              }}</small>
            </div>
            <div class="character-studio__scroll">
              <fieldset :disabled="locked">
                <template v-if="category === 'face' || category === 'body'">
                  <label
                    v-for="item in controls"
                    :key="item.id"
                    class="character-slider"
                    ><span
                      >{{ item.label
                      }}<small
                        v-if="!availableControls.includes(item.id)"
                        title="此参数当前需要 AI 生成后生效"
                        >AI</small
                      ><input
                        class="character-slider__number"
                        type="number"
                        :aria-label="`${item.label}数值`"
                        :value="draft.values[item.id] || 0"
                        :min="item.min"
                        max="100"
                        step="1"
                        @input="
                          draft.values[item.id] = Math.max(
                            item.min,
                            Math.min(
                              100,
                              Number(
                                ($event.target as HTMLInputElement).value,
                              ) || 0,
                            ),
                          )
                        "
                      />
                      <button
                        type="button"
                        class="character-slider__reset"
                        :aria-label="`重置${item.label}`"
                        :title="`重置${item.label}`"
                        :disabled="!draft.values[item.id]"
                        @click="draft.values[item.id] = 0"
                      >
                        ↺
                      </button></span
                    ><input
                      :value="draft.values[item.id] ?? 0"
                      type="range"
                      @input="
                        draft.values[item.id] = Number(
                          ($event.target as HTMLInputElement).value,
                        )
                      "
                      :min="item.min"
                      max="100"
                      step="1"
                      :aria-label="item.label"
                  /></label>
                  <p
                    v-if="category === 'face' && group === '皮肤'"
                    class="character-parameter-hint"
                  >
                    雀斑滑杆保留或强化特征；局部预览为分布示意，确认生成后形成最终肤质。
                  </p>
                  <label
                    v-if="category === 'face' && group === '皮肤'"
                    class="character-switch"
                    ><span>祛斑祛痘 <small>AI</small></span
                    ><input
                      type="checkbox"
                      :checked="!!draft.selections.blemish"
                      @change="
                        draft.selections.blemish = (
                          $event.target as HTMLInputElement
                        ).checked
                          ? '去除痘痘与色斑，保留自然皮肤纹理'
                          : ''
                      "
                  /></label>
                  <div
                    v-if="category === 'face' && group === '妆造'"
                    class="character-options"
                  >
                    <button
                      v-for="item in makeupOptions"
                      :key="item"
                      type="button"
                      :class="{ active: draft.selections.makeup === item }"
                      @click="draft.selections.makeup = item"
                    >
                      {{ item }}
                    </button>
                  </div>
                </template>
                <template v-else-if="category === 'features'">
                  <h3>纹身与面部特征</h3>
                  <div class="character-options">
                    <button
                      v-for="item in featureOptions"
                      :key="item"
                      type="button"
                      :class="{ active: draft.selections.feature === item }"
                      @click="draft.selections.feature = item"
                    >
                      {{ item }}
                    </button>
                  </div>
                  <label class="character-field"
                    ><span>位置与细节</span
                    ><textarea
                      v-model="draft.selections.featureDetail"
                      rows="5"
                      maxlength="1000"
                      placeholder="例如：左眼下方一颗小痣，右眉一道浅疤痕"
                    />
                  </label>
                </template>
                <template v-else-if="category === 'styling'">
                  <div class="character-tabs">
                    <button
                      v-for="name in ['造型', '服装', '自定义']"
                      :key="name"
                      type="button"
                      :class="{ active: styleTab === name }"
                      @click="styleTab = name"
                    >
                      {{ name }}
                    </button>
                  </div>
                  <template v-if="styleTab === '造型'"
                    ><h3>发型</h3>
                    <div class="character-options">
                      <button
                        v-for="item in hairOptions"
                        :key="item"
                        type="button"
                        :class="{ active: draft.selections.hair === item }"
                        @click="draft.selections.hair = item"
                      >
                        {{ item }}
                      </button>
                    </div>
                    <label class="character-color"
                      ><span>发色</span
                      ><input
                        type="color"
                        :value="draft.selections.hairColor || '#292524'"
                        aria-label="发色"
                        @input="
                          draft.selections.hairColor = (
                            $event.target as HTMLInputElement
                          ).value
                        "
                      /><button
                        type="button"
                        @click="delete draft.selections.hairColor"
                      >
                        保持原色
                      </button></label
                    >
                    <h3>妆容</h3>
                    <div class="character-options">
                      <button
                        v-for="item in makeupOptions"
                        :key="item"
                        type="button"
                        :class="{ active: draft.selections.makeup === item }"
                        @click="draft.selections.makeup = item"
                      >
                        {{ item }}
                      </button>
                    </div>
                    <label class="character-color"
                      ><span>唇色</span
                      ><input
                        type="color"
                        :value="draft.selections.lipstick || '#b55b63'"
                        aria-label="唇色"
                        @input="
                          draft.selections.lipstick = (
                            $event.target as HTMLInputElement
                          ).value
                        "
                      /><button
                        type="button"
                        @click="delete draft.selections.lipstick"
                      >
                        保持原色
                      </button></label
                    ></template
                  >
                  <template v-else-if="styleTab === '服装'"
                    ><label class="character-field"
                      ><span>服装风格</span
                      ><select v-model="outfitEra">
                        <option v-for="(_, era) in outfitOptions" :key="era">
                          {{ era }}
                        </option>
                      </select></label
                    >
                    <div class="character-options character-options--outfits">
                      <button
                        v-for="item in outfitOptions[outfitEra]"
                        :key="item"
                        type="button"
                        :class="{ active: draft.selections.outfit === item }"
                        @click="draft.selections.outfit = item"
                      >
                        <span>♧</span>{{ item }}
                      </button>
                    </div>
                    <button
                      class="character-text-button"
                      type="button"
                      @click="draft.selections.outfit = ''"
                    >
                      保持原服装
                    </button></template
                  >
                  <template v-else
                    ><label class="character-field"
                      ><span>描述你的造型</span
                      ><textarea
                        v-model="draft.detail"
                        rows="6"
                        maxlength="2000"
                        placeholder="例如：换成米白色西装，保留人物五官与发型"
                      /></label
                    ><button
                      class="character-button"
                      type="button"
                      @click="referenceInput?.click()"
                    >
                      ＋ 上传造型参考图
                    </button>
                    <div v-if="draft.referenceUrl" class="character-reference">
                      <img :src="draft.referenceUrl" alt="造型参考图" /><button
                        type="button"
                        aria-label="移除造型参考图"
                        @click="draft.referenceUrl = ''"
                      >
                        ×
                      </button>
                    </div></template
                  >
                </template>
                <template v-else-if="category === 'voice'">
                  <label class="character-field"
                    ><span>声音模型</span
                    ><select
                      v-model="draft.voice.model"
                      aria-label="声音模型"
                      @change="applyVoiceModel"
                    >
                      <option v-if="!audioModels.length" value="">
                        暂无可用音频模型
                      </option>
                      <option
                        v-for="model in audioModels"
                        :key="model.code"
                        :value="model.code"
                      >
                        {{ modelDisplayName(models, model.code) }}
                      </option>
                    </select></label
                  >
                  <label class="character-field"
                    ><span>{{
                      clonedVoice ? "已训练的音色 ID" : "系统音色"
                    }}</span
                    ><input
                      v-if="clonedVoice"
                      v-model="draft.voice.speaker"
                      placeholder="请输入已有的音色 ID"
                      @input="chooseVoice"
                    /><select
                      v-else
                      v-model="draft.voice.speaker"
                      aria-label="角色音色"
                      @change="chooseVoice"
                    >
                      <option v-if="!draft.voice.speaker" value="">
                        请选择匹配的音色
                      </option>
                      <option
                        v-for="voice in voiceOptions"
                        :key="voice.id"
                        :value="voice.id"
                      >
                        {{ voice.label }}
                      </option>
                    </select></label
                  >
                  <button
                    v-if="!clonedVoice"
                    type="button"
                    class="character-text-button"
                    @click="autoVoice"
                  >
                    按角色设定自动匹配音色
                  </button>
                  <p v-if="!clonedVoice">
                    {{
                      draft.voice.selectionMode === "manual"
                        ? "当前使用手动选择的音色"
                        : "根据角色性别或描述自动匹配；可手动更换"
                    }}
                  </p>
                  <label v-if="audioSupports('speed')" class="character-slider"
                    ><span
                      >语速<output>{{ draft.voice.speed }}×</output></span
                    ><input
                      v-model.number="draft.voice.speed"
                      type="range"
                      min="0.5"
                      max="2"
                      step="0.1"
                      aria-label="语速"
                  /></label>
                  <label v-if="audioSupports('pitch')" class="character-slider"
                    ><span
                      >音调<output>{{ draft.voice.pitch }}</output></span
                    ><input
                      v-model.number="draft.voice.pitch"
                      type="range"
                      min="-12"
                      max="12"
                      step="1"
                      aria-label="音调"
                  /></label>
                  <label class="character-field"
                    ><span>试听文本</span
                    ><textarea
                      v-model="draft.voice.text"
                      rows="4"
                      maxlength="500"
                    />
                  </label>
                  <audio
                    v-if="audioUrl"
                    :src="audioUrl"
                    controls
                    autoplay
                    @error="error = '试听音频加载失败，请重新生成试听'"
                    aria-label="角色音色试听"
                  />
                </template>
              </fieldset>
            </div>
            <div class="character-studio__generate">
              <p v-if="category !== 'voice'">
                基础精修、塑形预览免费；标注 AI 的项目及 AI 生成按下方积分计费。
              </p>
              <button
                v-if="category !== 'voice'"
                type="button"
                class="character-button"
                :disabled="locked || !localSaveAvailable"
                @click="saveLocal"
              >
                免费保存当前预览 · 0 积分
              </button>
              <CharacterModelSelect v-if="category !== 'voice'" :options="imageOptions" :selected="imageModel?.code" :disabled="locked" @select="draft.model = $event" />
              <p v-if="category !== 'voice' && !imageModel" role="status">
                当前没有可用的角色图像模型，请检查模型配置。
              </p>
              <p v-if="hasAdjustments && category !== 'voice'">
                {{
                  localSaveAvailable
                    ? "基础调整可免费保存，也可选择 AI 精修。"
                    : "含 AI 调整或构图变更，确认生成后保存。"
                }}
              </p>
              <div>
                <button
                  type="button"
                  class="character-button character-button--primary"
                  :disabled="
                    locked ||
                    !(category === 'voice'
                      ? draft.voice.model && draft.voice.speaker
                      : imageModel)
                  "
                  @click="run"
                >
                  ✦ {{ category === "voice" ? "生成试听" : "确认生成" }} ·
                  {{ cost }} 积分</button
                ><button
                  v-if="category !== 'voice'"
                  type="button"
                  class="character-reset"
                  title="重置未生成的调整"
                  aria-label="重置未生成的调整"
                  :disabled="locked || !hasAdjustments"
                  @click="reset"
                >
                  ↺
                </button>
              </div>
            </div>
          </aside>
        </div>
        <footer class="character-studio__footer">
          <span v-if="choosingCanvasFormat">多视图含头像、全身图、九宫格表情和转面板</span>
          <span v-else>同一角色保留历史版本，保存后标记为当前定稿</span>
          <div v-if="choosingCanvasFormat">
            <button class="character-button" @click="choosingCanvasFormat = false">取消</button>
            <button class="character-button" @click="saveCharacter(true)">仅添加角色 · 免费</button>
            <button class="character-button character-button--primary" @click="saveCharacter(true, true)">Image2 生成多视图 · 80 积分</button>
          </div>
          <div v-else>
            <button
              type="button"
              class="character-button"
              :disabled="locked || !result || hasAdjustments"
              @click="saveCharacter(false)"
            >
              保存角色</button
            ><button
              type="button"
              class="character-button character-button--primary"
              :disabled="locked || !result || hasAdjustments"
              @click="choosingCanvasFormat = true"
            >
              保存并添加到画布
            </button>
          </div>
        </footer>
      </template>
      <p
        v-if="busy && screen === 'library'"
        class="character-studio__message"
        role="status"
      >
        {{ busy }}
      </p>
      <div
        v-if="error || notice"
        class="character-studio__message"
        :class="{ 'is-error': !!error }"
        :role="error ? 'alert' : 'status'"
      >
        {{ error || notice
        }}<button
          type="button"
          aria-label="关闭提示"
          @click="
            error = '';
            notice = '';
          "
        >
          ×
        </button>
      </div>
      <input
        ref="uploadInput"
        hidden
        type="file"
        accept="image/jpeg,image/png,image/webp"
        @change="uploadFile($event)"
      /><input
        ref="referenceInput"
        hidden
        type="file"
        accept="image/jpeg,image/png,image/webp"
        @change="uploadFile($event, true)"
      />
    </section>
  </div>
</template>
<style src="./character-studio.css"></style>
<style src="./character-gallery.css"></style>
