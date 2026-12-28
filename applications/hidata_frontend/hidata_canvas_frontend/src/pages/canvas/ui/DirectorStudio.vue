<script setup lang="ts">
import { localize } from "@hidata/frontend-sdk/localization";
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";
import {
  createDirectorRenderer,
  type DirectorRenderer,
} from "../../../features/canvas/model/director-renderer";
import {
  cloneDirector,
  newDirectorScene,
  directorAspect,
  directorActorCount,
  directorBodies,
  directorRatios,
  type DirectorBody,
  directorImageUrl,
  directorModelUrl,
  directorKinds,
  newDirectorObject,
  readDirectorScene,
  type DirectorCamera,
  type DirectorObjectKind,
  type DirectorScene,
  type Vec3,
} from "../../../features/canvas/model/director-studio";

import {
  Aim,
  ArrowDown,
  Box,
  Camera,
  Close,
  Coin,
  Collection,
  CopyDocument,
  Delete,
  Document,
  Expand,
  Film,
  Fold,
  FolderOpened,
  FullScreen,
  Hide,
  Lock,
  Magnet,
  OfficeBuilding,
  Picture,
  Rank,
  RefreshLeft,
  RefreshRight,
  Search,
  SetUp,
  Switch,
  Unlock,
  Upload,
  User,
  VideoCamera,
  View,
} from "@element-plus/icons-vue";

import { directorCameraPresets } from "../../../features/canvas/model/director-camera-presets";
import DirectorImageImport from "./DirectorImageImport.vue";
import DirectorIKControls from "./DirectorIKControls.vue";
import type { DirectorEffector } from "../../../features/canvas/model/director-ik";
import DirectorTimeline from "./DirectorTimeline.vue";
import {
  sampleDirectorAnimation,
  setDirectorKey,
  type DirectorAnimation,
} from "../../../features/canvas/model/director-animation";
import DirectorPoseEditor from "./DirectorPoseEditor.vue";
import {
  copyDirectorPose,
  type DirectorPoseValue,
  type DirectorJoint,
} from "../../../features/canvas/model/director-pose";

import {
  directorSelection,
  groupDirectorObjects,
  duplicateDirectorObjects,
} from "../../../features/canvas/model/director-selection";
import {
  loadDirectorModel,
  disposeDirectorObject,
  directorModelLimit,
} from "../../../features/canvas/model/director-model";

const libraryTabs = [
  { id: "scene", label: "场景", icon: Collection },
  { id: "assets", label: "资产", icon: Box },
  { id: "shots", label: "机位", icon: VideoCamera },
  { id: "files", label: "片场文件", icon: FolderOpened },
] as const;
const kindIcons = {
  actor: User,
  crowd: CopyDocument,
  model: Upload,
  box: Box,
  cylinder: Coin,
  sphere: Aim,
  wall: OfficeBuilding,
};
const transformTools = [
  { id: "translate", label: "移动", key: "V", icon: Rank },
  { id: "rotate", label: "旋转", key: "R", icon: RefreshRight },
  { id: "scale", label: "缩放", key: "S", icon: FullScreen },
] as const;

const props = defineProps<{
  initial?: unknown;
  references: { name: string; url: string }[];
  upload: (file: File) => Promise<{ url: string }>;
  readImage: (url: string) => Promise<Blob>;
  readModel: (url: string) => Promise<Blob>;
  save: (scene: DirectorScene) => void;
  publish: (
    file: File,
    scene: DirectorScene,
    prepareGeneration: boolean,
  ) => Promise<void>;
}>();
const emit = defineEmits<{ close: []; character: [] }>();
const scene = ref(readDirectorScene(props.initial));
const dialog = ref<HTMLDialogElement>(),
  host = ref<HTMLDivElement>(),
  monitor = ref<HTMLDivElement>(),
  importInput = ref<HTMLInputElement>(),
  panoramaInput = ref<HTMLInputElement>(),
  modelInput = ref<HTMLInputElement>();
const modelStatus = ref("");
const library = ref<(typeof libraryTabs)[number]["id"]>("scene");
const libraryCollapsed = ref(window.matchMedia("(max-width: 800px)").matches);
const mobileInspector = ref(false);
const compass = ref<HTMLCanvasElement>();
function openLibrary(tab: typeof library.value) {
  libraryCollapsed.value = library.value === tab && !libraryCollapsed.value;
  library.value = tab;
  mobileInspector.value = false;
}
const actorPicker = ref(false),
  imageImportOpen = ref(false);
let viewportObserver: ResizeObserver | undefined;
const inspectorTab = ref<"object" | "pose" | "camera" | "environment">(
  "object",
);
const trayOpen = ref(false),
  monitorOpen = ref(false),
  showCameraGuide = ref(false);
const saveError = ref("");
function toggleTray(timeline: boolean) {
  stopPlayback();
  trayOpen.value = timelineTab.value === timeline ? !trayOpen.value : true;
  timelineTab.value = timeline;
}
const selectedJoint = ref<DirectorJoint | "">("");
watch(inspectorTab, (tab) => engine?.poseControls(tab === "pose"));
const ikEffector = ref<DirectorEffector | "">(""),
  ikPoint = ref<Vec3>([0, 0, 0]);
const timelineTab = ref(false),
  timelineTime = ref(0),
  timelinePreview = ref(false),
  timelinePlaying = ref(false),
  recording = ref(false);
let recordAbort: AbortController | undefined;
const previewCamera = computed(() =>
  timelinePreview.value || recording.value
    ? sampleDirectorAnimation(scene.value, timelineTime.value).camera
    : scene.value.camera,
);
const snap = ref(false),
  assetStatus = ref(""),
  thumbnails = ref<Record<string, string>>({});
const objectQuery = ref("");
const filteredObjects = computed(() =>
  scene.value.objects.filter((item) =>
    `${item.name} ${directorKinds.find((kind) => kind.id === item.kind)?.label}`
      .toLocaleLowerCase()
      .includes(objectQuery.value.trim().toLocaleLowerCase()),
  ),
);
const selectedIds = ref<string[]>(
  scene.value.objects[0] ? [scene.value.objects[0].id] : [],
);
const selectedMembers = computed(() =>
  scene.value.objects.filter((item) => selectedIds.value.includes(item.id)),
);
const selected = computed(() =>
  selectedMembers.value.length === 1 ? selectedMembers.value[0] : undefined,
);
const selectionLocked = computed(() =>
  selectedMembers.value.some((item) => item.locked),
);
const activeGroup = computed(() => {
  const groupId = selectedMembers.value[0]?.groupId;
  return groupId &&
    selectedMembers.value.every((item) => item.groupId === groupId)
    ? scene.value.groups.find((group) => group.id === groupId)
    : undefined;
});
function selectObject(id: string, additive = false, isolate = false) {
  selectedIds.value = directorSelection(
    scene.value,
    selectedIds.value,
    id,
    additive,
    isolate,
  );
}
function groupSelected() {
  try {
    groupDirectorObjects(scene.value, selectedIds.value);
    checkpoint();
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "编组失败";
  }
}
function ungroupSelected() {
  if (selectionLocked.value) return;
  const groups = new Set(
    selectedMembers.value.map((item) => item.groupId).filter(Boolean),
  );
  if (
    scene.value.objects.some((item) => groups.has(item.groupId) && item.locked)
  ) {
    error.value = "请先解锁组内对象再解组";
    return;
  }
  scene.value.objects.forEach((item) => {
    if (groups.has(item.groupId)) item.groupId = "";
  });
  checkpoint();
}
const mode = ref<"translate" | "rotate" | "scale">("translate"),
  view = ref<"stage" | "camera">("stage"),
  guides = ref(true);
const activeShot = ref(""),
  busy = ref(false),
  error = ref(""),
  notice = ref(""),
  ready = ref(false),
  playing = ref(false),
  progress = ref(0);
const undoStack = ref<string[]>([JSON.stringify(scene.value)]),
  historyIndex = ref(0);
const duration = computed(() =>
  scene.value.shots.slice(0, -1).reduce((sum, shot) => sum + shot.duration, 0),
);
let engine: DirectorRenderer | undefined,
  persistTimer: ReturnType<typeof setTimeout> | undefined,
  animation = 0,
  disposed = false;
function persist() {
  clearTimeout(persistTimer);
  try {
    props.save(cloneDirector(scene.value));
    saveError.value = "";
    return true;
  } catch (reason) {
    saveError.value =
      reason instanceof Error ? reason.message : "片场保存失败，请重试";
    return false;
  }
}
function checkpoint() {
  if (directorActorCount(scene.value.objects) > 144) {
    scene.value = readDirectorScene(
      JSON.parse(undoStack.value[historyIndex.value]!),
    );
    error.value = "片场最多容纳 144 位角色（含群众），本次修改未应用";
    return;
  }
  scene.value = readDirectorScene(scene.value);
  const snapshot = JSON.stringify(scene.value);
  if (snapshot === undoStack.value[historyIndex.value]) return;
  undoStack.value = [
    ...undoStack.value.slice(0, historyIndex.value + 1),
    snapshot,
  ].slice(-40);
  historyIndex.value = undoStack.value.length - 1;
}
function restoreHistory(direction: number) {
  stopPlayback();
  checkpoint();
  historyIndex.value = Math.max(
    0,
    Math.min(undoStack.value.length - 1, historyIndex.value + direction),
  );
  scene.value = readDirectorScene(
    JSON.parse(undoStack.value[historyIndex.value]!),
  );
  selectedIds.value = selectedIds.value.filter((id) =>
    scene.value.objects.some((item) => item.id === id),
  );
}
watch(
  scene,
  () => {
    engine?.sync(readDirectorScene(scene.value));
    if (ikEffector.value) {
      const point = engine?.ik(ikEffector.value);
      if (point) ikPoint.value = point;
    }
    clearTimeout(persistTimer);
    persistTimer = setTimeout(persist, 300);
  },
  { deep: true },
);
watch(snap, (value) => engine?.snap(value));
let thumbnailTimer: ReturnType<typeof setTimeout> | undefined,
  thumbnailRevision = 0;
function releaseThumbnails() {
  Object.values(thumbnails.value).forEach((url) => URL.revokeObjectURL(url));
  thumbnails.value = {};
}
function scheduleThumbnails() {
  if (busy.value || timelinePreview.value) return;
  const revision = ++thumbnailRevision;
  clearTimeout(thumbnailTimer);
  releaseThumbnails();
  thumbnailTimer = setTimeout(async () => {
    if (!engine || disposed || busy.value || timelinePreview.value) return;
    for (const shot of cloneDirector(scene.value.shots)) {
      if (
        revision !== thumbnailRevision ||
        disposed ||
        busy.value ||
        timelinePreview.value
      )
        return;
      try {
        const blob = await engine.capture(shot.camera, 320);
        if (
          revision !== thumbnailRevision ||
          disposed ||
          busy.value ||
          timelinePreview.value
        )
          return;
        thumbnails.value[shot.id] = URL.createObjectURL(blob);
      } catch {
        return;
      }
    }
  }, 500);
}
watch(
  () =>
    JSON.stringify([
      scene.value.objects,
      scene.value.ratio,
      scene.value.autoAspect,
      scene.value.lighting,
      scene.value.background,
      scene.value.panorama,
      scene.value.groundVisible,
      scene.value.shots.map((shot) => [shot.id, shot.camera]),
    ]),
  scheduleThumbnails,
);
watch(
  selectedIds,
  (ids) => {
    ikEffector.value = "";
    selectedJoint.value = "";
    engine?.ik("");
    engine?.select(ids);
  },
  { deep: true },
);
watch(mode, (value) => {
  ikEffector.value = "";
  engine?.mode(value);
});
watch(view, (value) => engine?.view(value === "camera"));
const importReferences = computed(() => [
  ...props.references,
  ...scene.value.objects
    .filter((item) => item.referenceUrl)
    .map((item) => ({ name: item.name, url: item.referenceUrl })),
]);
function importImageScene(imported: DirectorScene, replace: boolean) {
  const objects = replace
    ? imported.objects
    : [...scene.value.objects, ...imported.objects];
  if (objects.length > 80 || directorActorCount(objects) > 144) {
    throw new Error(
      "导入后超出片场容量（80 个对象 / 144 位角色），请清理对象后重试",
    );
  }
  if (replace)
    scene.value = {
      ...newDirectorScene(),
      ...imported,
      title: scene.value.title,
    };
  else {
    const existing = scene.value.objects.filter((item) => item.visible);
    if (existing.length) {
      const right = Math.max(
        ...existing.map(
          (item) =>
            item.position[0] +
            item.scale *
              item.dimensions[0] *
              (item.kind === "crowd"
                ? (item.crowd.columns * item.crowd.spacing) / 2
                : 0.5),
        ),
      );
      const left = Math.min(
        ...imported.objects.map((item) => item.position[0] - item.scale * 0.5),
      );
      const offset = right - left + 0.8;
      if (
        imported.objects.some(
          (item) => Math.abs(item.position[0] + offset) > 100,
        )
      )
        throw new Error("片场右侧空间不足，请移动现有对象或选择替换片场后重试");
      imported.objects.forEach((item) => {
        item.position[0] += offset;
      });
    }
    scene.value.objects.push(...imported.objects);
  }
  selectedIds.value = imported.objects.map((item) => item.id);
  checkpoint();
  view.value = "stage";
  inspectorTab.value = "pose";
  nextTick(() => engine?.frameAll());
  notice.value = `已导入 ${imported.objects.length} 位角色的站位参考，可继续调整；支持撤销。`;
}
function add(kind: DirectorObjectKind, body?: DirectorBody) {
  if (kind === "actor" && !body) {
    actorPicker.value = !actorPicker.value;
    return;
  }
  if (kind === "model") {
    modelInput.value?.click();
    return;
  }
  if (scene.value.objects.length >= 80) {
    error.value = "每个片场最多放置 80 个物体";
    return;
  }
  const item = newDirectorObject(kind, scene.value.objects.length);
  if (body) {
    item.body = body;
    item.name = `${directorBodies.find((entry) => entry.id === body)!.label} ${scene.value.objects.length + 1}`;
    actorPicker.value = false;
  }
  if (directorActorCount([...scene.value.objects, item]) > 144) {
    error.value = "片场最多容纳 144 位角色（含群众）";
    return;
  }
  scene.value.objects.push(item);
  selectedIds.value = [item.id];
  checkpoint();
}
function duplicate() {
  if (!selectedMembers.value.length) return;
  if (
    directorActorCount([...scene.value.objects, ...selectedMembers.value]) >
      144 ||
    [...scene.value.objects, ...selectedMembers.value].filter(
      (item) => item.kind === "model",
    ).length > 8
  ) {
    error.value = "片场最多容纳 144 位角色、8 个导入模型";
    return;
  }
  try {
    selectedIds.value = duplicateDirectorObjects(
      scene.value,
      selectedIds.value,
    );
    checkpoint();
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "复制失败";
  }
}
function remove() {
  if (selectionLocked.value) return;
  scene.value.objects = scene.value.objects.filter(
    (item) => !selectedIds.value.includes(item.id),
  );
  selectedIds.value = [];
  checkpoint();
}
async function importModel(event: Event) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0];
  input.value = "";
  if (!file || busy.value) return;
  if (
    scene.value.objects.length >= 80 ||
    scene.value.objects.filter((item) => item.kind === "model").length >= 8
  ) {
    error.value = "片场最多放置 80 个对象、8 个导入模型";
    return;
  }
  busy.value = true;
  error.value = "";
  notice.value = "正在校验模型…";
  try {
    if (!/\.glb$/i.test(file.name) || file.size > directorModelLimit)
      throw new Error("请选择 20 MB 以内的 GLB 文件");
    const buffer = await file.arrayBuffer(),
      model = await loadDirectorModel(buffer);
    disposeDirectorObject(model);
    if (disposed) return;
    notice.value = "正在保存模型…";
    const uploaded = await props.upload(
      new File([buffer], file.name, { type: "model/gltf-binary" }),
    );
    if (disposed) return;
    const url = directorModelUrl(uploaded.url);
    if (!url) throw new Error("模型未返回可保存的用户文件地址");
    const item = newDirectorObject("model", scene.value.objects.length);
    item.name = file.name.replace(/\.glb$/i, "").slice(0, 100);
    item.modelUrl = url;
    scene.value.objects.push(item);
    selectedIds.value = [item.id];
    checkpoint();
    notice.value = "模型已导入并保存；默认最大边长为 2，可调整整体比例。";
  } catch (reason) {
    if (!disposed) {
      error.value = reason instanceof Error ? reason.message : "模型导入失败";
      notice.value = "";
    }
  } finally {
    busy.value = false;
  }
}
function applyPose(value: DirectorPoseValue) {
  if (!selected.value || selected.value.locked || playing.value || busy.value)
    return;
  Object.assign(selected.value, copyDirectorPose(value));
}
function savePose(name: string) {
  if (!selected.value || scene.value.posePresets.length >= 16) return;
  scene.value.posePresets.push({
    id: crypto.randomUUID(),
    name,
    ...copyDirectorPose(selected.value),
  });
  checkpoint();
  notice.value = `已保存姿势「${name}」，可应用给其他角色。`;
}
function deletePose(id: string) {
  scene.value.posePresets = scene.value.posePresets.filter(
    (preset) => preset.id !== id,
  );
  checkpoint();
}
function groundSelected() {
  if (!selected.value || selected.value.locked || !engine) return;
  selected.value.position[1] -= engine.groundOffset(selected.value.id);
  checkpoint();
}
function preset(id: string, save = false) {
  stopPlayback();
  const preset = directorCameraPresets.find((item) => item.id === id);
  if (!preset) return;
  const item = selected.value;
  const target: Vec3 = (item
    ? engine?.focusTarget(item.id, preset.head)
    : engine?.selectionTarget()) || [0, 1, 0];
  const scale =
    (item?.scale || 1) *
    (item?.dimensions[1] || 1) *
    (directorBodies.find((body) => body.id === item?.body)?.proportions[1] ||
      1);
  // Front/side/back remain relative to the selected actor after it turns.
  const angle = ((item?.rotation || 0) * Math.PI) / 180;
  const [x, y, z] = preset.offset;
  const offset: Vec3 = [
    x * Math.cos(angle) + z * Math.sin(angle),
    y,
    z * Math.cos(angle) - x * Math.sin(angle),
  ];
  scene.value.camera = {
    position: offset.map((n, i) => target[i]! + n * scale) as Vec3,
    target,
    lens: preset.lens,
    ...(preset.roll ? { roll: preset.roll } : {}),
  };
  inspectorTab.value = "camera";
  monitorOpen.value = true;
  if (save) saveShot(preset.label);
  else checkpoint();
}
function addCurrentShot() {
  if (view.value === "stage") useView();
  saveShot();
  inspectorTab.value = "camera";
}
function useView() {
  if (engine) {
    scene.value.camera = engine.editorCamera();
    checkpoint();
  }
}
function saveShot(name?: string | Event) {
  if (scene.value.shots.length >= 24) {
    error.value = "每个片场最多保存 24 个镜头";
    return;
  }
  const shot = {
    id: crypto.randomUUID(),
    name:
      typeof name === "string"
        ? name
        : `机位 ${String(scene.value.shots.length + 1).padStart(2, "0")}`,
    camera: cloneDirector(scene.value.camera),
    duration: 3,
  };
  scene.value.shots.push(shot);
  activeShot.value = shot.id;
  checkpoint();
}
function openShot(id: string) {
  stopPlayback();
  const shot = scene.value.shots.find((item) => item.id === id);
  if (shot) {
    activeShot.value = id;
    scene.value.camera = cloneDirector(shot.camera);
    checkpoint();
  }
}
function updateShot() {
  const shot = scene.value.shots.find((item) => item.id === activeShot.value);
  if (shot) {
    shot.camera = cloneDirector(scene.value.camera);
    checkpoint();
  }
}
function moveShot(index: number, offset: number) {
  const to = index + offset;
  if (to < 0 || to >= scene.value.shots.length) return;
  const [shot] = scene.value.shots.splice(index, 1);
  scene.value.shots.splice(to, 0, shot!);
  checkpoint();
}
function deleteShot(id: string) {
  scene.value.shots = scene.value.shots.filter((item) => item.id !== id);
  if (activeShot.value === id) activeShot.value = "";
  checkpoint();
}
function stopPlayback() {
  const restore = timelinePreview.value;
  timelinePlaying.value = false;
  timelinePreview.value = false;
  playing.value = false;
  cancelAnimationFrame(animation);
  if (restore) engine?.sync(scene.value);
  engine?.setCamera(scene.value.camera);
}
function play() {
  if (playing.value) {
    stopPlayback();
    return;
  }
  if (scene.value.shots.length < 2 || !engine) return;
  stopPlayback();
  playing.value = true;
  progress.value = 0;
  const started = performance.now(),
    shots = cloneDirector(scene.value.shots);
  const total = duration.value;
  const tick = (now: number) => {
    if (!playing.value || disposed) return;
    let seconds = Math.min(total, (now - started) / 1000);
    progress.value = (seconds / total) * 100;
    let index = 0;
    while (index < shots.length - 2 && seconds > shots[index]!.duration) {
      seconds -= shots[index]!.duration;
      index++;
    }
    const from = shots[index]!,
      to = shots[index + 1]!,
      t = Math.min(1, seconds / from.duration),
      smooth = t * t * (3 - 2 * t);
    const mix = (a: number, b: number) => a + (b - a) * smooth;
    const camera: DirectorCamera = {
      position: from.camera.position.map((n, i) =>
        mix(n, to.camera.position[i]!),
      ) as Vec3,
      target: from.camera.target.map((n, i) =>
        mix(n, to.camera.target[i]!),
      ) as Vec3,
      lens: mix(from.camera.lens, to.camera.lens),
      roll: mix(from.camera.roll || 0, to.camera.roll || 0),
    };
    engine?.setCamera(camera);
    if (progress.value < 100) animation = requestAnimationFrame(tick);
    else {
      playing.value = false;
      engine?.setCamera(scene.value.camera);
    }
  };
  animation = requestAnimationFrame(tick);
}
function seekTimeline(time: number) {
  if (busy.value || !engine) return;
  playing.value = false;
  timelinePlaying.value = false;
  cancelAnimationFrame(animation);
  timelineTime.value = Math.max(
    0,
    Math.min(scene.value.animation.duration, time),
  );
  timelinePreview.value = true;
  engine.applyFrame(sampleDirectorAnimation(scene.value, timelineTime.value));
}
function playTimeline() {
  if (busy.value || !engine) return;
  if (timelinePlaying.value) {
    seekTimeline(timelineTime.value);
    return;
  }
  stopPlayback();
  const snapshot = cloneDirector(scene.value);
  const startAt =
    timelineTime.value >= snapshot.animation.duration ? 0 : timelineTime.value;
  const start = performance.now();
  playing.value = timelinePlaying.value = timelinePreview.value = true;
  const tick = (now: number) => {
    if (!timelinePlaying.value || disposed) return;
    timelineTime.value = Math.min(
      snapshot.animation.duration,
      startAt + (now - start) / 1000,
    );
    engine?.applyFrame(sampleDirectorAnimation(snapshot, timelineTime.value));
    if (timelineTime.value < snapshot.animation.duration)
      animation = requestAnimationFrame(tick);
    else {
      playing.value = false;
      timelinePlaying.value = false;
    }
  };
  animation = requestAnimationFrame(tick);
}
async function chooseIK(value: DirectorEffector | "") {
  mode.value = "translate";
  view.value = "stage";
  await nextTick();
  ikEffector.value = value;
  const point = engine?.ik(value);
  if (point) ikPoint.value = point;
}
function moveIK(point: Vec3) {
  try {
    engine?.moveIK(point);
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "IK 调整失败";
  }
}
function editTimelineFrame() {
  const frame = sampleDirectorAnimation(scene.value, timelineTime.value);
  stopPlayback();
  scene.value.camera = frame.camera;
  for (const update of frame.objects) {
    const item = scene.value.objects.find((item) => item.id === update.id);
    if (!item || item.locked) continue;
    item.position = update.value.position;
    [item.rotationX, item.rotation, item.rotationZ] = update.value.rotation;
    item.scale = update.value.scale;
    if (update.value.pose)
      Object.assign(item, copyDirectorPose(update.value.pose));
  }
  checkpoint();
}
function changeAnimation(value: DirectorAnimation) {
  stopPlayback();
  scene.value.animation = value;
  timelineTime.value = Math.min(timelineTime.value, value.duration);
  checkpoint();
}
function writeAnimationKey(targets: string[]) {
  if (timelinePreview.value || busy.value) return;
  const snapshot = cloneDirector(scene.value);
  try {
    for (const target of targets)
      setDirectorKey(snapshot, target, timelineTime.value);
    scene.value.animation = snapshot.animation;
    checkpoint();
    notice.value = `已在 ${timelineTime.value.toFixed(2)} 秒写入 ${targets.length} 条轨道`;
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "关键帧保存失败";
  }
}
async function recordAnimation(
  destination: "download" | "canvas",
  format: "mp4" | "webm" = "mp4",
) {
  if (!engine || busy.value) return;
  stopPlayback();
  clearTimeout(thumbnailTimer);
  thumbnailRevision++;
  busy.value = recording.value = true;
  error.value = "";
  notice.value =
    format === "mp4"
      ? "正在逐帧编码 MP4，可随时取消。"
      : "正在录制 WebM，请保持页面在前台。可随时取消。";
  const snapshot = cloneDirector(scene.value);
  recordAbort = new AbortController();
  try {
    const blob = await engine.recordAnimation(
      snapshot,
      recordAbort.signal,
      (time) => {
        timelineTime.value = time;
      },
      format,
    );
    if (recordAbort.signal.aborted || disposed) return;
    const name = `${snapshot.title || "3D导演台"}-预演-${Date.now()}.${format}`;
    recording.value = false;
    if (destination === "download") download(blob, name);
    else {
      notice.value = "正在上传预演视频…";
      await props.publish(
        new File([blob], name, { type: blob.type }),
        snapshot,
        false,
      );
    }
    notice.value =
      destination === "download"
        ? `${format.toUpperCase()} 预演视频已导出（无音频）。`
        : "预演视频已添加到画布。";
  } catch (reason) {
    if (!disposed) {
      notice.value = "";
      error.value = reason instanceof Error ? reason.message : "录制失败";
    }
  } finally {
    recordAbort = undefined;
    recording.value = false;
    busy.value = false;
    if (!disposed) {
      engine?.sync(scene.value);
      scheduleThumbnails();
    }
  }
}
function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob),
    link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
function exportScene() {
  download(
    new Blob([JSON.stringify(scene.value, null, 2)], {
      type: "application/json",
    }),
    `${scene.value.title || "片场"}.json`,
  );
}
async function capture(destination: "download" | "canvas" | "generate") {
  if (!engine || busy.value) return;
  stopPlayback();
  busy.value = true;
  error.value = "";
  notice.value = "";
  const snapshot = cloneDirector(scene.value);
  try {
    const blob = await engine.capture(),
      name = `${snapshot.title || "3D 导演台"}-${Date.now()}.png`;
    if (destination === "download") download(blob, name);
    else
      await props.publish(
        new File([blob], name, { type: "image/png" }),
        snapshot,
        destination === "generate",
      );
    if (!disposed)
      notice.value =
        destination === "generate"
          ? "已创建带构图参考的图片节点，返回画布即可选择模型并生成。"
          : destination === "canvas"
            ? "取景图已添加到画布。"
            : "取景图已导出。";
  } catch (reason) {
    if (!disposed)
      error.value =
        reason instanceof Error ? reason.message : "取景失败，请重试";
  } finally {
    busy.value = false;
  }
}
async function importScene(event: Event) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0];
  input.value = "";
  if (!file) return;
  try {
    if (file.size > 1024 * 1024) throw new Error("片场文件不能超过 1 MB");
    const data = JSON.parse(await file.text());
    if (disposed) return;
    if (data?.version !== 1 || !Array.isArray(data.objects))
      throw new Error("请选择导演台导出的片场 JSON 文件");
    stopPlayback();
    scene.value = readDirectorScene(data);
    selectedIds.value = scene.value.objects[0]
      ? [scene.value.objects[0].id]
      : [];
    activeShot.value = "";
    checkpoint();
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "无法读取片场文件";
  }
}
function close(character = false) {
  if (busy.value || !persist()) return;
  stopPlayback();
  if (character) emit("character");
  else emit("close");
}
async function uploadPanorama(event: Event) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0];
  input.value = "";
  if (!file || busy.value) return;
  busy.value = true;
  error.value = "";
  let image: ImageBitmap | undefined;
  try {
    if (
      !["image/jpeg", "image/png", "image/webp"].includes(file.type) ||
      file.size > 20 * 1024 * 1024
    )
      throw new Error("请选择 20 MB 以内的 JPG、PNG 或 WebP 全景图");
    image = await createImageBitmap(file);
    if (Math.abs(image.width / image.height - 2) > 0.05)
      throw new Error("全景背景需要宽高比 2:1 的等距柱状全景图");
    const canvas = document.createElement("canvas");
    canvas.width = Math.min(4096, image.width);
    canvas.height = Math.round(canvas.width / 2);
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("无法处理全景图");
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob(
        (value) =>
          value ? resolve(value) : reject(new Error("全景图处理失败")),
        "image/jpeg",
        0.9,
      ),
    );
    const result = await props.upload(
      new File([blob], "director-panorama.jpg", { type: "image/jpeg" }),
    );
    if (disposed) return;
    const url = directorImageUrl(result.url);
    if (!url) throw new Error("全景图未返回可保存的地址，请重试");
    scene.value.panorama = { url, yaw: 0, intensity: 1 };
    scene.value.groundVisible = false;
    checkpoint();
    notice.value = "全景背景已保存，可调整旋转与亮度。";
  } catch (reason) {
    if (!disposed)
      error.value = reason instanceof Error ? reason.message : "全景图上传失败";
  } finally {
    image?.close();
    busy.value = false;
  }
}
async function exportStoryboard() {
  if (!engine || busy.value || !scene.value.shots.length) return;
  stopPlayback();
  busy.value = true;
  error.value = "";
  const snapshot = cloneDirector(scene.value);
  try {
    const columns = Math.min(3, snapshot.shots.length),
      cellWidth = 640,
      cellHeight = 430;
    const canvas = document.createElement("canvas");
    canvas.width = columns * cellWidth;
    canvas.height =
      70 + Math.ceil(snapshot.shots.length / columns) * cellHeight;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("分镜总览导出失败");
    ctx.fillStyle = "#171c20";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#e2c7a2";
    ctx.font = "24px sans-serif";
    ctx.fillText(`${snapshot.title} · ${localize("分镜总览")}`, 24, 42, canvas.width - 48);
    for (const [index, shot] of snapshot.shots.entries()) {
      const image = await createImageBitmap(
        await engine.capture(shot.camera, 640),
      );
      try {
        const x = (index % columns) * cellWidth + 16,
          y = 70 + Math.floor(index / columns) * cellHeight;
        const scale = Math.min(608 / image.width, 360 / image.height);
        const width = image.width * scale,
          height = image.height * scale;
        ctx.drawImage(
          image,
          x + (608 - width) / 2,
          y + (360 - height) / 2,
          width,
          height,
        );
        ctx.fillStyle = "#e7e9eb";
        ctx.font = "18px sans-serif";
        ctx.fillText(
          `${String(index + 1).padStart(2, "0")}  ${shot.name} · ${Math.round(shot.camera.lens)} mm`,
          x,
          y + 390,
          608,
        );
        ctx.fillStyle = "#95a0a8";
        ctx.font = "14px sans-serif";
        ctx.fillText(
          index < snapshot.shots.length - 1
            ? localize(`运镜至下一机位 ${shot.duration} 秒`)
            : localize("结束机位"),
          x,
          y + 414,
        );
      } finally {
        image.close();
      }
    }
    const blob = await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob(
        (value) =>
          value ? resolve(value) : reject(new Error("分镜总览导出失败")),
        "image/png",
      ),
    );
    if (!disposed) {
      download(blob, `${snapshot.title}-分镜总览.png`);
      notice.value = "分镜总览已导出，所有机位使用当前布景。";
    }
  } catch (reason) {
    if (!disposed)
      error.value = reason instanceof Error ? reason.message : "导出失败";
  } finally {
    busy.value = false;
  }
}
function keydown(event: KeyboardEvent) {
  event.stopPropagation();
  if (
    (event.target as HTMLElement).closest(
      "input, textarea, select, [contenteditable=true]",
    ) ||
    imageImportOpen.value ||
    event.isComposing ||
    busy.value ||
    playing.value ||
    timelinePreview.value
  )
    return;
  const key = event.key.toLowerCase();
  if (event.metaKey || event.ctrlKey) {
    if (key === "z") {
      event.preventDefault();
      restoreHistory(event.shiftKey ? 1 : -1);
    }
    if (key === "g") {
      event.preventDefault();
      event.shiftKey ? ungroupSelected() : groupSelected();
    }
    if (key === "a") {
      event.preventDefault();
      selectedIds.value = filteredObjects.value.map((item) => item.id);
    }
    if (key === "d") {
      event.preventDefault();
      duplicate();
    }
    return;
  }
  if (event.altKey) return;
  if (
    ["v", "r", "s", "x", "t", "y", "q", "f", "delete", "backspace"].includes(
      key,
    )
  )
    event.preventDefault();
  if (key === "v") mode.value = "translate";
  if (key === "r") mode.value = "rotate";
  if (key === "s") mode.value = "scale";
  if (key === "x") snap.value = !snap.value;
  if (["t", "y", "q", "f"].includes(key)) view.value = "stage";
  if (key === "t") engine?.viewFrom("top");
  if (key === "y") engine?.viewFrom("front");
  if (key === "q") engine?.viewFrom("perspective");
  if (key === "f") engine?.focus();
  if (key === "delete" || key === "backspace") remove();
}

onMounted(async () => {
  window.addEventListener("pagehide", persist);
  dialog.value?.showModal();
  dialog.value?.focus();
  await nextTick();
  if (disposed || !host.value || !monitor.value || !compass.value) return;
  try {
    engine = createDirectorRenderer(host.value, monitor.value, compass.value, {
      readImage: props.readImage,
      assetStatus: (message) => {
        assetStatus.value = message;
      },
      readModel: props.readModel,
      modelStatus: (message) => {
        modelStatus.value = message;
      },
      select: selectObject,
      chooseShot: (id) => {
        if (playing.value || busy.value || timelinePreview.value) return;
        openShot(id);
        inspectorTab.value = "camera";
      },
      choosePose: (id) => {
        if (playing.value || busy.value || timelinePreview.value) return;
        if (["leftHand", "rightHand", "leftFoot", "rightFoot"].includes(id)) {
          selectedJoint.value = "";
          void chooseIK(id as DirectorEffector);
        } else {
          void chooseIK("");
          selectedJoint.value = id as DirectorJoint;
        }
      },
      ik: (id, joints, distance, position) => {
        const item = scene.value.objects.find((item) => item.id === id);
        if (!item || item.locked) return;
        item.joints = joints;
        ikPoint.value = position;
        checkpoint();
        notice.value =
          distance > 0.03
            ? `目标受肢长或关节范围限制，已尽量接近（偏差 ${distance.toFixed(2)}）。`
            : "IK 姿势已保存，可在动画时间轴打帧。";
      },
      transform: (updates) => {
        if (
          updates.some(
            (item) =>
              !Number.isFinite(item.scale) ||
              item.scale < 0.1 ||
              item.scale > 10 ||
              item.position.some(
                (n) => !Number.isFinite(n) || Math.abs(n) > 100,
              ),
          )
        ) {
          error.value =
            "变换超出范围（位置 ±100，比例 0.1–10），本次操作未应用";
          engine?.sync(scene.value);
          return;
        }
        for (const update of updates) {
          const item = scene.value.objects.find(
            (item) => item.id === update.id,
          );
          if (!item || item.locked) continue;
          item.position = update.position;
          [item.rotationX, item.rotation, item.rotationZ] = update.rotation;
          item.scale = update.scale;
        }
        checkpoint();
      },
      error: (message) => {
        error.value = message;
        ready.value = false;
        stopPlayback();
      },
    });
    viewportObserver = new ResizeObserver(() => {
      if (!host.value || scene.value.ratio !== "auto") return;
      const aspect = Math.max(
        0.2,
        Math.min(
          5,
          host.value.clientWidth / Math.max(1, host.value.clientHeight),
        ),
      );
      if (Math.abs(scene.value.autoAspect - aspect) > 0.001)
        scene.value.autoAspect = aspect;
    });
    viewportObserver.observe(host.value);
    engine.sync(scene.value);
    engine.select(selectedIds.value);
    engine.frameAll();
    ready.value = true;
    scheduleThumbnails();
  } catch (reason) {
    error.value =
      reason instanceof Error ? reason.message : "3D 片场初始化失败";
  }
});
onBeforeUnmount(() => {
  disposed = true;
  recordAbort?.abort();
  window.removeEventListener("pagehide", persist);
  clearTimeout(persistTimer);
  cancelAnimationFrame(animation);
  clearTimeout(thumbnailTimer);
  thumbnailRevision++;
  releaseThumbnails();
  viewportObserver?.disconnect();
  engine?.dispose();
  dialog.value?.close();
});
</script>

<template>
  <dialog
    ref="dialog"
    class="director-studio"
    tabindex="-1"
    :class="{
      'library-collapsed': libraryCollapsed,
      'inspector-open': mobileInspector,
    }"
    aria-labelledby="director-title"
    @cancel.prevent="imageImportOpen ? (imageImportOpen = false) : close()"
    @keydown="keydown"
    @pointerdown.stop
    @mousedown.stop
    @wheel.stop
  >
    <DirectorImageImport
      :open="imageImportOpen"
      :references="importReferences"
      :upload="upload"
      :read-image="readImage"
      @close="imageImportOpen = false"
      @busy="busy = $event"
      :apply="importImageScene"
    />
    <div class="director-body">
      <aside class="director-library">
        <header class="director-library-header">
          <button
            class="director-icon"
            aria-label="关闭导演台"
            title="关闭导演台"
            :disabled="busy"
            @click="close()"
          >
            <Close />
          </button>
          <h2 id="director-title">3D 导演台</h2>
          <button
            class="director-icon director-fold"
            :aria-expanded="!libraryCollapsed"
            aria-label="切换场景侧栏"
            title="切换场景侧栏"
            @click="libraryCollapsed = !libraryCollapsed"
          >
            <component :is="libraryCollapsed ? Expand : Fold" />
          </button>
        </header>
        <div class="director-library-body">
          <nav class="director-rail" aria-label="片场工具">
            <button
              v-for="tab in libraryTabs"
              :key="tab.id"
              class="director-icon"
              :title="tab.label"
              :aria-label="tab.label"
              :aria-pressed="library === tab.id && !libraryCollapsed"
              @click="openLibrary(tab.id)"
            >
              <component :is="tab.icon" />
            </button>
            <button
              class="director-icon"
              aria-label="AI 识图导入"
              title="AI 识图导入"
              :disabled="playing || busy || timelinePreview"
              @click="imageImportOpen = true"
            >
              <Picture />
            </button>
            <button
              class="director-icon director-mobile-inspect"
              aria-label="切换属性面板"
              title="属性面板"
              @click="
                mobileInspector = !mobileInspector;
                libraryCollapsed = true;
              "
            >
              <SetUp />
            </button>
          </nav>
          <fieldset
            v-show="!libraryCollapsed"
            class="director-sidebar director-assets"
            :disabled="playing || busy || timelinePreview"
          >
            <h3 class="director-panel-heading">
              {{ libraryTabs.find((tab) => tab.id === library)?.label
              }}<span v-if="library === 'scene'"
                >{{ scene.objects.length }} 个对象</span
              >
            </h3>
            <div v-if="library === 'assets'">
              <div class="director-add-grid">
                <button
                  v-for="kind in directorKinds"
                  :key="kind.id"
                  :disabled="scene.objects.length >= 80"
                  @click="add(kind.id)"
                >
                  <component :is="kindIcons[kind.id]" aria-hidden="true" />{{
                    kind.label
                  }}
                </button>
              </div>
              <div
                v-if="actorPicker"
                class="director-body-picker"
                aria-label="选择角色体型"
              >
                <button
                  v-for="body in directorBodies"
                  :key="body.id"
                  @click="add('actor', body.id)"
                >
                  <svg viewBox="0 0 36 48" aria-hidden="true">
                    <g
                      :transform="`translate(18 45) scale(${body.proportions[0]} ${body.proportions[1]}) translate(-18 -45)`"
                    >
                      <circle cx="18" cy="8" :r="4 * body.head" />
                      <path
                        d="M12 16 Q18 13 24 16 L22 29 H14 Z M12 17 L8 29 M24 17 L28 29 M15 29 L13 43 M21 29 L23 43"
                      />
                    </g>
                  </svg>
                  {{ body.label }}
                </button>
              </div>
              <button
                class="director-full-button"
                :disabled="busy"
                @click="close(true)"
              >
                打开角色造型室 ↗
              </button>
              <p class="director-muted">
                GLB ≤20 MB · 内嵌纹理 · 普通未压缩模型
              </p>
            </div>
            <div v-if="library === 'shots'">
              <h3>
                添加机位 <span>{{ scene.shots.length }} / 24</span>
              </h3>
              <div class="director-camera-grid">
                <button
                  :disabled="!ready || scene.shots.length >= 24"
                  @click="addCurrentShot"
                >
                  ▣ 当前视角
                </button>
                <button
                  v-for="item in directorCameraPresets"
                  :key="item.id"
                  :disabled="scene.shots.length >= 24"
                  @click="preset(item.id, true)"
                >
                  ▣ {{ item.label }}
                </button>
              </div>
            </div>
            <template v-if="library === 'scene'">
              <label class="director-search">
                <Search aria-hidden="true" />
                <input
                  v-model="objectQuery"
                  type="search"
                  aria-label="搜索场景对象"
                  placeholder="搜索场景对象"
                />
              </label>
              <div
                v-if="scene.shots.length"
                class="director-shot-switcher"
                aria-label="切换机位"
              >
                <button
                  v-for="shot in scene.shots"
                  :key="shot.id"
                  :aria-pressed="activeShot === shot.id"
                  @click="
                    openShot(shot.id);
                    view = 'camera';
                  "
                >
                  <VideoCamera aria-hidden="true" />{{ shot.name }}
                </button>
              </div>
              <div class="director-group-list">
                <button
                  v-for="group in scene.groups"
                  :key="group.id"
                  :class="{ 'is-selected': activeGroup?.id === group.id }"
                  @click="
                    selectedIds = scene.objects
                      .filter((item) => item.groupId === group.id)
                      .map((item) => item.id)
                  "
                >
                  ▧ {{ group.name }}
                  <small>{{
                    scene.objects.filter((item) => item.groupId === group.id)
                      .length
                  }}</small>
                </button>
              </div>
              <div class="director-object-list">
                <div
                  v-for="item in filteredObjects"
                  :key="item.id"
                  class="director-object"
                  :class="{ active: selectedIds.includes(item.id) }"
                >
                  <button
                    class="director-object-name"
                    @click="
                      selectObject(
                        item.id,
                        $event.shiftKey || $event.metaKey || $event.ctrlKey,
                        $event.altKey,
                      )
                    "
                  >
                    <component
                      :is="kindIcons[item.kind]"
                      aria-hidden="true"
                    /><span>{{ item.name }}</span>
                  </button>
                  <button
                    :aria-label="`${item.locked ? '解锁' : '锁定'}${item.name}`"
                    :aria-pressed="item.locked"
                    @click="
                      item.locked = !item.locked;
                      checkpoint();
                    "
                  >
                    <component
                      :is="item.locked ? Lock : Unlock"
                      aria-hidden="true"
                    />
                  </button>
                  <button
                    :aria-label="`${item.visible ? '隐藏' : '显示'}${item.name}`"
                    :aria-pressed="item.visible"
                    @click="
                      item.visible = !item.visible;
                      checkpoint();
                    "
                  >
                    <component
                      :is="item.visible ? View : Hide"
                      aria-hidden="true"
                    />
                  </button>
                </div>
                <p
                  v-if="scene.objects.length && !filteredObjects.length"
                  class="director-muted"
                >
                  没有匹配的对象。
                </p>
                <p v-if="!scene.objects.length" class="director-muted">
                  添加角色或道具，开始布置片场。
                </p>
              </div>
              <div class="director-object-actions">
                <button
                  title="复制对象"
                  aria-label="复制对象"
                  :disabled="
                    !selectedMembers.length || scene.objects.length >= 80
                  "
                  @click="duplicate"
                >
                  <CopyDocument />
                </button>
                <button
                  title="删除"
                  aria-label="删除"
                  :disabled="!selectedMembers.length || selectionLocked"
                  @click="remove"
                >
                  <Delete />
                </button>
                <button
                  :disabled="selectedMembers.length < 2 || selectionLocked"
                  @click="groupSelected"
                >
                  编组
                </button>
                <button
                  :disabled="
                    !selectedMembers.some((item) => item.groupId) ||
                    selectionLocked
                  "
                  @click="ungroupSelected"
                >
                  解组
                </button>
              </div>
            </template>
            <input
              ref="modelInput"
              type="file"
              accept=".glb,model/gltf-binary"
              hidden
              @change="importModel"
            />
            <p v-if="modelStatus" role="status" class="director-muted">
              {{ modelStatus }}
            </p>
            <button
              v-if="modelStatus.includes('失败')"
              @click="
                engine?.retryModels();
                scheduleThumbnails();
              "
            >
              重新加载模型
            </button>
            <template v-if="library === 'files'">
              <label class="director-file-title"
                >片场名称<input
                  v-model="scene.title"
                  aria-label="片场名称"
                  maxlength="100"
                  @change="checkpoint"
              /></label>
              <div class="director-scene-files">
                <button @click="exportScene">↓ 导出片场</button
                ><button @click="importInput?.click()">↑ 导入片场</button
                ><input
                  ref="importInput"
                  type="file"
                  accept=".json,application/json"
                  hidden
                  @change="importScene"
                />
              </div>
              <p class="director-muted">
                布景、镜头随画布保存。角色素模用于确认站位与构图。
              </p>
              <details class="director-details">
                <summary>快捷键</summary>
                <p class="director-muted">
                  V 移动 · R 旋转 · S 缩放<br />X 吸附 · F 聚焦<br />T 俯视 · Y
                  正面 · Q 重置<br />Shift / ⌘ / Ctrl 多选 · Alt 单选组内对象<br />⌘/Ctrl
                  D 复制 · Delete 删除<br />⌘/Ctrl Z 撤销 · Shift Z 重做
                </p>
              </details>
            </template>
          </fieldset>
        </div>
      </aside>
      <main class="director-center">
        <div
          class="director-viewport"
          :class="{ 'is-locked': playing || busy || timelinePreview }"
        >
          <div ref="host" class="director-webgl" aria-label="可交互三维片场" />
          <div v-if="!ready && !error" class="director-loading">
            正在打开片场…
          </div>
          <nav class="director-view-switch" aria-label="视角">
            <button :aria-pressed="view === 'stage'" @click="view = 'stage'">
              导演视角
            </button>
            <button :aria-pressed="view === 'camera'" @click="view = 'camera'">
              机位视角
            </button>
          </nav>
          <div v-show="view === 'stage'" class="director-navigation">
            <button
              class="director-compass"
              title="重置视角"
              aria-label="重置视角"
              @click="engine?.viewFrom('perspective')"
            >
              <canvas
                ref="compass"
                width="128"
                height="128"
                aria-hidden="true"
              />
            </button>
            <details class="director-view-menu">
              <summary>视图 <ArrowDown /></summary>
              <div>
                <button @click="engine?.viewFrom('front')">正面</button>
                <button @click="engine?.viewFrom('top')">俯视</button>
                <button
                  :disabled="!selectedMembers.length"
                  @click="engine?.focus()"
                >
                  聚焦所选
                </button>
                <button @click="engine?.frameAll()">显示全场</button>
                <button
                  :aria-pressed="showCameraGuide"
                  @click="
                    showCameraGuide = !showCameraGuide;
                    engine?.cameraGuide(showCameraGuide);
                  "
                >
                  机位显示
                </button>
              </div>
            </details>
          </div>
          <div
            v-show="view === 'stage'"
            class="director-edit-dock"
            aria-label="变换工具"
          >
            <button
              v-for="tool in transformTools"
              :key="tool.id"
              :aria-label="tool.label"
              :title="tool.label + ' · ' + tool.key"
              :aria-pressed="mode === tool.id"
              :disabled="playing || busy || timelinePreview"
              @click="mode = tool.id"
            >
              <component :is="tool.icon" />
            </button>
            <i aria-hidden="true" />
            <button
              title="吸附 · X"
              aria-label="吸附"
              :aria-pressed="snap"
              :disabled="playing || busy || timelinePreview"
              @click="snap = !snap"
            >
              <Magnet />
            </button>
            <button
              aria-label="撤销片场修改"
              title="撤销"
              :disabled="
                historyIndex === 0 || playing || busy || timelinePreview
              "
              @click="restoreHistory(-1)"
            >
              <RefreshLeft />
            </button>
            <button
              aria-label="重做片场修改"
              title="重做"
              :disabled="
                historyIndex === undoStack.length - 1 ||
                playing ||
                busy ||
                timelinePreview
              "
              @click="restoreHistory(1)"
            >
              <RefreshRight />
            </button>
          </div>
          <div
            class="director-monitor"
            :class="{ 'is-collapsed': !monitorOpen }"
            v-show="view === 'stage'"
          >
            <div class="director-monitor-heading">
              <button
                :aria-expanded="monitorOpen"
                aria-label="展开或收起实时取景"
                @click="monitorOpen = !monitorOpen"
              >
                <VideoCamera /> 实时取景 <ArrowDown /></button
              ><button
                v-if="monitorOpen"
                :aria-pressed="guides"
                @click="guides = !guides"
              >
                井字线
              </button>
            </div>
            <div
              class="director-monitor-frame"
              v-show="monitorOpen"
              :style="{
                aspectRatio: directorAspect(scene.ratio, scene.autoAspect),
                width: `min(100%, ${310 * directorAspect(scene.ratio, scene.autoAspect)}px)`,
              }"
            >
              <div ref="monitor" />
              <div v-if="guides" class="director-guides" />
            </div>
            <div class="director-monitor-meta" v-show="monitorOpen">
              <span>{{ scene.ratio === "auto" ? "自适应" : scene.ratio }}</span
              ><span>{{ Math.round(previewCamera.lens) }} mm</span
              ><span
                >{{
                  directorActorCount(
                    scene.objects.filter((item) => item.visible),
                  )
                }}
                位角色</span
              >
            </div>
          </div>
          <p v-if="timelinePreview" class="director-viewport-tip">
            动画预览中 · 点击「取此帧编辑」继续调整
          </p>
        </div>
        <div class="director-tray-tabs">
          <button
            :class="{ active: trayOpen && !timelineTab }"
            :aria-expanded="trayOpen && !timelineTab"
            :disabled="busy"
            @click="toggleTray(false)"
          >
            <Film /> 镜头序列
          </button>
          <button
            :class="{ active: trayOpen && timelineTab }"
            :aria-expanded="trayOpen && timelineTab"
            :disabled="busy"
            @click="toggleTray(true)"
          >
            <Switch /> 动画时间轴
          </button>
          <button
            v-if="trayOpen && !busy"
            class="director-tray-collapse"
            @click="
              stopPlayback();
              trayOpen = false;
            "
          >
            收起面板
          </button>
          <span v-if="recording"
            >导出中 {{ timelineTime.toFixed(1) }} /
            {{ scene.animation.duration }} 秒</span
          >
          <button v-if="recording" @click="recordAbort?.abort()">
            取消导出
          </button>
        </div>
        <DirectorTimeline
          v-if="trayOpen && timelineTab"
          :scene="scene"
          :time="timelineTime"
          :preview="timelinePreview"
          :playing="timelinePlaying"
          :busy="busy"
          :ready="ready"
          :selected-ids="selectedIds"
          @seek="seekTimeline"
          @play="playTimeline"
          @restore="stopPlayback"
          @edit="editTimelineFrame"
          @change="changeAnimation"
          @key="writeAnimationKey([$event])"
          @selected-keys="writeAnimationKey(selectedIds)"
          @error="error = $event"
          @record="recordAnimation"
          @path="engine?.path($event)"
        />
        <fieldset
          v-else-if="trayOpen"
          class="director-shot-section"
          :disabled="busy"
        >
          <div class="director-shot-heading">
            <h3>
              镜头序列 <small>{{ scene.shots.length }} 个镜头</small>
            </h3>
            <div class="director-row">
              <button
                :disabled="!ready || playing || !scene.shots.length"
                @click="exportStoryboard"
              >
                ↓ 分镜总览
              </button>
              <button
                :disabled="!ready || scene.shots.length < 2"
                @click="play"
              >
                {{ playing ? "■ 停止预演" : "▷ 运镜预演" }}</button
              ><button
                :disabled="!ready || playing || scene.shots.length >= 24"
                @click="saveShot"
              >
                ＋ 保存当前机位
              </button>
            </div>
          </div>
          <progress
            v-if="playing"
            :value="progress"
            max="100"
            aria-label="运镜进度"
          />
          <div class="director-shots">
            <p v-if="!scene.shots.length" class="director-shot-empty">
              先摆好角色，再保存机位。保存两个以上机位，即可预览镜头间的平滑运镜。
            </p>
            <article
              v-for="(shot, index) in scene.shots"
              :key="shot.id"
              class="director-shot"
              :class="{ active: activeShot === shot.id }"
            >
              <button
                class="director-shot-select"
                :disabled="playing"
                @click="openShot(shot.id)"
              >
                <img
                  v-if="thumbnails[shot.id]"
                  :src="thumbnails[shot.id]"
                  :alt="`${shot.name}机位预览`"
                  class="director-shot-thumbnail"
                />
                <span>{{ String(index + 1).padStart(2, "0") }}</span
                ><strong>{{ shot.name }}</strong
                ><small>{{ Math.round(shot.camera.lens) }} mm</small>
              </button>
              <input
                v-model="shot.name"
                :aria-label="`镜头 ${index + 1} 名称`"
                maxlength="100"
                :disabled="playing"
                class="director-shot-name"
                @change="checkpoint"
              />
              <div class="director-shot-actions">
                <button
                  :disabled="playing || index === 0"
                  aria-label="前移镜头"
                  @click="moveShot(index, -1)"
                >
                  ←</button
                ><label title="运镜至下个机位的时长"
                  ><input
                    v-model.number="shot.duration"
                    :disabled="playing"
                    type="number"
                    min="1"
                    max="15"
                    :aria-label="`${shot.name}运镜秒数`"
                    @change="checkpoint"
                  />秒</label
                ><button
                  :disabled="playing || index === scene.shots.length - 1"
                  aria-label="后移镜头"
                  @click="moveShot(index, 1)"
                >
                  →</button
                ><button
                  :disabled="playing"
                  :aria-label="`删除${shot.name}`"
                  @click="deleteShot(shot.id)"
                >
                  ×
                </button>
              </div>
            </article>
          </div>
        </fieldset>
      </main>
      <aside class="director-properties">
        <header class="director-inspector-heading">
          <span>{{
            inspectorTab === "camera"
              ? "机位"
              : inspectorTab === "environment"
                ? "环境"
                : selected
                  ? directorKinds.find((k) => k.id === selected?.kind)?.label
                  : "场景属性"
          }}</span
          ><button
            class="director-icon director-mobile-inspect"
            aria-label="收起属性面板"
            @click="mobileInspector = false"
          >
            <Close />
          </button>
        </header>
        <nav class="director-inspector-tabs" aria-label="导演台属性分类">
          <button
            v-for="tab in [
              { id: 'object', label: '属性' },
              { id: 'pose', label: '姿势' },
              { id: 'camera', label: '镜头' },
              { id: 'environment', label: '环境' },
            ] as const"
            :key="tab.id"
            :aria-pressed="inspectorTab === tab.id"
            @click="inspectorTab = tab.id"
          >
            {{ tab.label }}
          </button>
        </nav>
        <div v-if="timelinePreview" class="director-edit-hint">
          正在预览 {{ timelineTime.toFixed(2) }} 秒
          <button :disabled="busy || playing" @click="editTimelineFrame">
            取此帧编辑
          </button>
        </div>
        <fieldset
          class="director-sidebar director-inspector-content"
          :disabled="playing || busy || timelinePreview"
        >
          <p
            v-if="
              !selected &&
              !selectedMembers.length &&
              (inspectorTab === 'object' || inspectorTab === 'pose')
            "
            class="director-muted"
          >
            先点击场景中的对象或左侧列表，再编辑{{
              inspectorTab === "pose" ? "姿势" : "属性"
            }}。
          </p>
          <section
            v-if="selectedMembers.length > 1 && inspectorTab === 'object'"
          >
            <h3>
              {{ activeGroup ? "组合属性" : "多选对象" }}
              <span>{{ selectedMembers.length }} 个</span>
            </h3>
            <label v-if="activeGroup"
              >组名<input
                v-model="activeGroup.name"
                maxlength="40"
                :disabled="selectionLocked"
                @change="checkpoint"
            /></label>
            <p class="director-muted">
              {{
                selectionLocked
                  ? "包含锁定对象，请先解锁后整体变换。"
                  : "在自由布景中使用移动、旋转、缩放轴整体调整。复制会保留组关系，解组不改变站位。"
              }}
            </p>
            <div class="director-pose-tools">
              <button :disabled="selectionLocked" @click="groupSelected">
                重新编组</button
              ><button
                :disabled="!activeGroup || selectionLocked"
                @click="ungroupSelected"
              >
                解组
              </button>
            </div>
          </section>
          <section
            v-if="
              selected && (inspectorTab === 'object' || inspectorTab === 'pose')
            "
          >
            <p v-if="selected.locked" class="director-muted">
              对象已锁定，请在左侧对象列表解锁后编辑。
            </p>
            <fieldset
              class="director-object-fields"
              :disabled="selected.locked"
            >
              <template v-if="inspectorTab === 'object'">
                <label
                  >名称<input
                    v-model="selected.name"
                    maxlength="100"
                    @change="checkpoint"
                /></label>
                <p class="director-field-caption">位置</p>
                <div class="director-transform-values director-axes">
                  <label v-for="(axis, index) in ['X', 'Y', 'Z']" :key="axis"
                    >{{ axis
                    }}<input
                      v-model.number="selected.position[index]"
                      type="number"
                      min="-100"
                      max="100"
                      step="0.1"
                      :aria-label="`位置 ${axis}`"
                      @change="checkpoint"
                  /></label>
                </div>
                <p v-if="selected.kind === 'model'" class="director-muted">
                  导入 GLB · 保留原材质。导入动画与自定义骨骼暂不播放。
                </p>
                <p
                  class="director-field-caption"
                  title="X 俯仰 / Y 朝向 / Z 翻滚"
                >
                  旋转
                </p>
                <div class="director-transform-values director-axes">
                  <label
                    v-for="axis in [
                      { key: 'rotationX', label: 'X' },
                      { key: 'rotation', label: 'Y' },
                      { key: 'rotationZ', label: 'Z' },
                    ] as const"
                    :key="axis.key"
                    >{{ axis.label
                    }}<input
                      v-model.number="selected[axis.key]"
                      type="number"
                      min="-180"
                      max="180"
                      step="1"
                      :aria-label="`旋转 ${axis.label}`"
                      @change="checkpoint"
                  /></label>
                </div>
                <p class="director-field-caption">缩放</p>
                <div class="director-transform-values director-axes">
                  <label v-for="(axis, index) in ['X', 'Y', 'Z']" :key="axis"
                    >{{ axis }}
                    <input
                      v-model.number="selected.dimensions[index]"
                      type="number"
                      min="0.1"
                      max="10"
                      step="0.1"
                      :aria-label="`缩放 ${axis}`"
                      @change="checkpoint"
                    />
                  </label>
                </div>
                <p class="director-field-caption">统一缩放</p>
                <div class="director-uniform-scale">
                  <input
                    v-model.number="selected.scale"
                    type="range"
                    min="0.1"
                    max="10"
                    step="0.1"
                    aria-label="统一缩放滑杆"
                    @change="checkpoint"
                  />
                  <input
                    v-model.number="selected.scale"
                    type="number"
                    min="0.1"
                    max="10"
                    step="0.1"
                    aria-label="统一缩放"
                    @change="checkpoint"
                  />
                </div>
                <label
                  >颜色<span class="director-swatch"
                    ><input
                      v-model="selected.color"
                      type="color"
                      aria-label="标识颜色"
                      @change="checkpoint"
                    /><output>{{ selected.color.toUpperCase() }}</output></span
                  ></label
                >
                <button
                  class="director-full-button"
                  :disabled="!ready"
                  @click="groundSelected"
                >
                  将对象底部贴地
                </button>
                <details
                  class="director-casting-details"
                  v-if="selected.kind === 'actor' || selected.kind === 'crowd'"
                >
                  <summary>角色设置</summary>
                  <label
                    >角色体型<select
                      v-model="selected.body"
                      @change="checkpoint"
                    >
                      <option
                        v-for="body in directorBodies"
                        :key="body.id"
                        :value="body.id"
                      >
                        {{ body.label }}
                      </option>
                    </select></label
                  >
                  <div
                    v-if="selected.kind === 'crowd'"
                    class="director-transform-values"
                  >
                    <label
                      >行数<input
                        v-model.number="selected.crowd.rows"
                        aria-label="群众行数"
                        type="number"
                        min="1"
                        max="6"
                        @change="checkpoint"
                    /></label>
                    <label
                      >列数<input
                        v-model.number="selected.crowd.columns"
                        aria-label="群众列数"
                        type="number"
                        min="1"
                        max="6"
                        @change="checkpoint"
                    /></label>
                    <label
                      >间距<input
                        v-model.number="selected.crowd.spacing"
                        aria-label="群众间距"
                        type="number"
                        min="0.4"
                        max="5"
                        step="0.1"
                        @change="checkpoint"
                    /></label>
                  </div>
                  <p v-if="selected.kind === 'crowd'" class="director-muted">
                    群众作为整体摆位，每阵列最多 6 × 6 人；片场总计最多 144 人。
                  </p>
                  <label
                    >角色身份参考<select
                      v-model="selected.referenceUrl"
                      @change="checkpoint"
                    >
                      <option value="">无 · 仅使用素模构图</option>
                      <option
                        v-for="item in references"
                        :key="item.url"
                        :value="item.url"
                      >
                        {{ item.name }}
                      </option>
                      <option
                        v-if="
                          selected.referenceUrl &&
                          !references.some(
                            (item) => item.url === selected?.referenceUrl,
                          )
                        "
                        :value="selected.referenceUrl"
                      >
                        已绑定的角色参考
                      </option>
                    </select></label
                  >
                  <p class="director-muted">
                    参考图在后续图片生成时保留身份，不改变当前素模。
                  </p>
                </details>
              </template>
              <template
                v-if="
                  inspectorTab === 'pose' &&
                  (selected.kind === 'actor' || selected.kind === 'crowd')
                "
              >
                <DirectorIKControls
                  v-if="selected.kind === 'actor'"
                  :effector="ikEffector"
                  :point="ikPoint"
                  @choose="chooseIK"
                  @move="moveIK"
                />
                <DirectorPoseEditor
                  :value="selected"
                  :presets="scene.posePresets"
                  :selected-joint="selectedJoint"
                  @update:value="applyPose"
                  @commit="checkpoint"
                  @save="savePose"
                  @remove="deletePose"
                />
              </template>
              <p
                v-if="
                  inspectorTab === 'pose' &&
                  selected.kind !== 'actor' &&
                  selected.kind !== 'crowd'
                "
                class="director-muted"
              >
                姿势与 IK 用于内置角色。请在属性中调整此道具的位置与旋转。
              </p>
            </fieldset>
          </section>
          <section v-if="inspectorTab === 'camera'">
            <h3>摄影机 <span>CAMERA</span></h3>
            <div class="director-presets">
              <button
                v-for="presetItem in directorCameraPresets"
                :key="presetItem.id"
                @click="preset(presetItem.id)"
              >
                {{ presetItem.label }}
              </button>
            </div>
            <label
              >焦距 <output>{{ scene.camera.lens }} mm</output
              ><input
                v-model.number="scene.camera.lens"
                type="range"
                min="14"
                max="135"
                @change="checkpoint"
            /></label>
            <label
              >镜头倾斜 <output>{{ scene.camera.roll || 0 }}°</output>
              <input
                :value="scene.camera.roll || 0"
                type="range"
                min="-45"
                max="45"
                @input="
                  scene.camera.roll = (
                    $event.target as HTMLInputElement
                  ).valueAsNumber
                "
                @change="checkpoint"
              />
            </label>
            <p class="director-muted">选择画幅比例</p>
            <div class="director-ratio-grid" aria-label="画幅比例">
              <button
                v-for="ratio in directorRatios"
                :key="ratio.id"
                :aria-pressed="scene.ratio === ratio.id"
                @click="
                  scene.ratio = ratio.id;
                  scene.autoAspect = Math.max(
                    0.2,
                    Math.min(
                      5,
                      (host?.clientWidth || 16) / (host?.clientHeight || 9),
                    ),
                  );
                  checkpoint();
                "
              >
                <i
                  :style="{
                    aspectRatio: directorAspect(ratio.id, scene.autoAspect),
                    width: `${Math.min(28, 20 * directorAspect(ratio.id, scene.autoAspect))}px`,
                  }"
                />
                {{ ratio.label }}
              </button>
            </div>
            <details class="director-details">
              <summary>精确机位与注视点</summary>
              <template
                v-for="field in ['position', 'target'] as const"
                :key="field"
              >
                <p class="director-muted">
                  {{ field === "position" ? "摄影机位置" : "摄影机注视点" }}
                </p>
                <div class="director-transform-values">
                  <label v-for="(axis, index) in ['X', 'Y', 'Z']" :key="axis"
                    >{{ axis
                    }}<input
                      v-model.number="scene.camera[field][index]"
                      type="number"
                      min="-100"
                      max="100"
                      step="0.1"
                      :aria-label="`${field === 'position' ? '机位' : '注视点'} ${axis}`"
                      @change="checkpoint"
                  /></label>
                </div>
              </template>
            </details>
            <button
              class="director-full-button"
              :disabled="!ready || view === 'camera'"
              @click="useView"
            >
              将自由视角设为机位
            </button>
            <button
              v-if="
                activeShot && scene.shots.some((item) => item.id === activeShot)
              "
              class="director-full-button"
              @click="updateShot"
            >
              更新选中镜头的机位
            </button>
          </section>
          <section v-if="inspectorTab === 'environment'">
            <h3>环境与光线</h3>
            <button
              class="director-full-button"
              @click="panoramaInput?.click()"
            >
              {{ scene.panorama.url ? "替换全景背景" : "＋ 上传全景背景" }}
            </button>
            <input
              ref="panoramaInput"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              hidden
              @change="uploadPanorama"
            />
            <p class="director-muted">
              2:1 等距柱状全景图 · JPG / PNG / WebP · ≤20 MB
            </p>
            <template v-if="scene.panorama.url">
              <label
                >背景旋转 <output>{{ scene.panorama.yaw }}°</output
                ><input
                  v-model.number="scene.panorama.yaw"
                  type="range"
                  min="-180"
                  max="180"
                  @change="checkpoint"
              /></label>
              <label
                >背景亮度 <output>{{ scene.panorama.intensity }}</output
                ><input
                  v-model.number="scene.panorama.intensity"
                  type="range"
                  min="0.1"
                  max="3"
                  step="0.1"
                  @change="checkpoint"
              /></label>
              <button
                class="director-full-button"
                @click="
                  scene.panorama.url = '';
                  checkpoint();
                "
              >
                移除全景背景
              </button>
            </template>
            <p v-if="assetStatus" role="status" class="director-muted">
              {{ assetStatus }}
            </p>
            <label class="director-check"
              ><input
                v-model="scene.groundVisible"
                type="checkbox"
                @change="checkpoint"
              />显示实体地面</label
            >
            <label
              >灯光预设<select v-model="scene.lighting" @change="checkpoint">
                <option value="daylight">柔和日光</option>
                <option value="sunset">暖色夕阳</option>
                <option value="night">冷色夜景</option>
              </select></label
            ><label class="director-color-label"
              >片场底色<input
                v-model="scene.background"
                type="color"
                @change="checkpoint"
            /></label>
          </section>
          <section v-if="inspectorTab === 'environment'">
            <h3>画面描述</h3>
            <textarea
              v-model="scene.description"
              rows="3"
              maxlength="4000"
              aria-label="画面描述"
              placeholder="描述场景、角色服装和画面风格，用于后续生成…"
              @change="checkpoint"
            />
          </section>
        </fieldset>
      </aside>
    </div>
    <div
      v-if="error || notice"
      class="director-message"
      :class="{ 'is-error': error }"
      :role="error ? 'alert' : 'status'"
    >
      {{ error || notice
      }}<button
        aria-label="关闭提示"
        @click="
          error = '';
          notice = '';
        "
      >
        ×
      </button>
    </div>
    <footer class="director-footer">
      <span
        :class="{ 'director-save-error': saveError }"
        :title="saveError || undefined"
        >{{ saveError ? "● 片场尚未保存" : "● 片场随画布自动保存" }}
        <small v-if="saveError">{{ saveError }}</small>
      </span>
      <div v-if="saveError" class="director-row">
        <button @click="persist">重试保存</button>
        <button
          @click="
            exportScene();
            emit('close');
          "
        >
          导出片场并退出
        </button>
      </div>
      <div class="director-row">
        <button
          :disabled="!ready || busy || playing || timelinePreview"
          @click="capture('download')"
        >
          <Document /> 导出 PNG</button
        ><button
          :disabled="!ready || busy || playing || timelinePreview"
          @click="capture('canvas')"
        >
          <Camera /> 拍摄到画布</button
        ><button
          class="director-primary"
          :disabled="!ready || busy || playing || timelinePreview"
          @click="capture('generate')"
        >
          {{ busy ? "正在处理…" : "用此构图创作 ↗" }}
        </button>
      </div>
    </footer>
  </dialog>
</template>

<style src="./director-studio.css"></style>
