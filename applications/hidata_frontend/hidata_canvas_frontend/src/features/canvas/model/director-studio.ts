import {
  readDirectorAnimation,
  type DirectorAnimation,
} from "./director-animation.ts";
import {
  readDirectorJoints,
  type DirectorJoints,
  type DirectorPosePreset,
} from "./director-pose.ts";

export type Vec3 = [number, number, number];
export type DirectorObjectKind =
  "actor" | "crowd" | "model" | "box" | "sphere" | "cylinder" | "wall";
export type DirectorPose =
  | "standing"
  | "walking"
  | "sitting"
  | "pointing"
  | "arms-up"
  | "running"
  | "crouching"
  | "kneeling"
  | "waving"
  | "t-pose"
  | "crossed-arms"
  | "fighting"
  | "double-kneeling"
  | "hands-on-hips"
  | "leaning"
  | "bowing"
  | "thinking"
  | "kicking"
  | "throwing"
  | "pushing"
  | "phone";
export type DirectorBody =
  | "standard"
  | "female"
  | "teen"
  | "slim"
  | "athletic"
  | "broad"
  | "child"
  | "chibi";
export type DirectorObject = {
  id: string;
  name: string;
  kind: DirectorObjectKind;
  color: string;
  pose: DirectorPose;
  body: DirectorBody;
  joints: DirectorJoints;
  mirrored: boolean;
  dimensions: Vec3;
  crowd: { rows: number; columns: number; spacing: number };
  locked: boolean;
  position: Vec3;
  rotation: number;
  rotationX: number;
  rotationZ: number;
  scale: number;
  visible: boolean;
  referenceUrl: string;
  groupId: string;
  modelUrl: string;
};
export type DirectorCamera = {
  position: Vec3;
  target: Vec3;
  lens: number;
  roll?: number;
};
export type DirectorShot = {
  id: string;
  name: string;
  camera: DirectorCamera;
  duration: number;
};
export type DirectorScene = {
  version: 1;
  title: string;
  objects: DirectorObject[];
  camera: DirectorCamera;
  ratio: "auto" | "21:9" | "16:9" | "4:3" | "1:1" | "3:4" | "9:16" | "2.35:1";
  autoAspect: number;
  lighting: "daylight" | "sunset" | "night";
  background: string;
  panorama: { url: string; yaw: number; intensity: number };
  groundVisible: boolean;
  shots: DirectorShot[];
  posePresets: DirectorPosePreset[];
  groups: { id: string; name: string }[];
  animation: DirectorAnimation;
  description: string;
};
export const directorPoses: { id: DirectorPose; label: string }[] = [
  { id: "standing", label: "站立" },
  { id: "walking", label: "行走" },
  { id: "sitting", label: "坐姿" },
  { id: "pointing", label: "指向" },
  { id: "arms-up", label: "举手" },
  { id: "running", label: "跑步" },
  { id: "crouching", label: "蹲下" },
  { id: "kneeling", label: "单膝跪" },
  { id: "waving", label: "招手" },
  { id: "t-pose", label: "T 型" },
  { id: "crossed-arms", label: "抱臂" },
  { id: "fighting", label: "格斗" },
  { id: "double-kneeling", label: "双膝跪" },
  { id: "hands-on-hips", label: "叉腰" },
  { id: "leaning", label: "倚靠" },
  { id: "bowing", label: "鞠躬" },
  { id: "thinking", label: "思考" },
  { id: "kicking", label: "踢球" },
  { id: "throwing", label: "投掷" },
  { id: "pushing", label: "推举" },
  { id: "phone", label: "看手机" },
];
export const directorBodies: {
  id: DirectorBody;
  label: string;
  proportions: Vec3;
  head: number;
}[] = [
  { id: "standard", label: "标准男性", proportions: [1, 1, 1], head: 1 },
  {
    id: "female",
    label: "标准女性",
    proportions: [0.88, 0.94, 0.9],
    head: 0.95,
  },
  { id: "teen", label: "少年", proportions: [0.78, 0.83, 0.78], head: 1.06 },
  { id: "slim", label: "纤细", proportions: [0.8, 1.03, 0.85], head: 1 },
  {
    id: "athletic",
    label: "健硕",
    proportions: [1.25, 1.05, 1.15],
    head: 0.95,
  },
  { id: "broad", label: "宽厚", proportions: [1.4, 0.98, 1.3], head: 1 },
  { id: "child", label: "儿童", proportions: [0.7, 0.65, 0.7], head: 1.25 },
  { id: "chibi", label: "二头身", proportions: [0.95, 0.5, 0.95], head: 2.9 },
];
export const directorActorCount = (objects: DirectorObject[]) =>
  objects.reduce(
    (sum, item) =>
      sum +
      (item.kind === "crowd"
        ? item.crowd.rows * item.crowd.columns
        : item.kind === "actor"
          ? 1
          : 0),
    0,
  );
export const directorKinds: {
  id: DirectorObjectKind;
  label: string;
  icon: string;
}[] = [
  { id: "model", label: "导入模型", icon: "⬡" },
  { id: "actor", label: "角色", icon: "♙" },
  { id: "crowd", label: "群众", icon: "♙♙" },
  { id: "box", label: "方块", icon: "◇" },
  { id: "sphere", label: "球体", icon: "○" },
  { id: "cylinder", label: "圆柱", icon: "▱" },
  { id: "wall", label: "墙体", icon: "▥" },
];
export const cloneDirector = <T>(value: T): T =>
  JSON.parse(JSON.stringify(value));
export function newDirectorObject(
  kind: DirectorObjectKind,
  index: number,
): DirectorObject {
  return {
    id: crypto.randomUUID(),
    name: `${directorKinds.find((item) => item.id === kind)?.label || "物体"} ${index + 1}`,
    kind,
    color: ["#4f8ef7", "#87b6bf", "#b29bd3", "#a0b899"][index % 4]!,
    pose: "standing",
    body: "standard",
    joints: readDirectorJoints(),
    mirrored: false,
    dimensions: [1, 1, 1],
    crowd: { rows: 3, columns: 3, spacing: 1.2 },
    locked: false,
    position: [(index % 5) - 2, 0, 0],
    rotation: 0,
    rotationX: 0,
    rotationZ: 0,
    scale: 1,
    visible: true,
    referenceUrl: "",
    groupId: "",
    modelUrl: "",
  };
}
export function newDirectorScene(): DirectorScene {
  const a = newDirectorObject("actor", 0),
    b = newDirectorObject("actor", 1);
  a.name = "角色 A";
  a.position = [-1, 0, 0];
  a.rotation = 25;
  b.name = "角色 B";
  b.position = [1, 0, -0.5];
  b.rotation = -25;
  return {
    version: 1,
    title: "双人对话片场",
    objects: [a, b],
    camera: { position: [4.8, 2.8, 7.5], target: [0, 1, 0], lens: 40 },
    ratio: "16:9",
    autoAspect: 16 / 9,
    lighting: "daylight",
    background: "#090a0e",
    panorama: { url: "", yaw: 0, intensity: 1 },
    groundVisible: true,
    shots: [],
    posePresets: [],
    groups: [],
    animation: { duration: 6, tracks: [] },
    description: "",
  };
}
const finite = (value: unknown, fallback: number, min: number, max: number) =>
  typeof value === "number" && Number.isFinite(value)
    ? Math.max(min, Math.min(max, value))
    : fallback;
const vector = (value: unknown, fallback: Vec3): Vec3 =>
  Array.isArray(value)
    ? (fallback.map((n, i) => finite(value[i], n, -100, 100)) as Vec3)
    : [...fallback];
const color = (value: unknown, fallback: string) =>
  typeof value === "string" && /^#[\da-f]{6}$/i.test(value) ? value : fallback;
const short = (value: unknown, fallback: string, max = 100) =>
  typeof value === "string" ? value.slice(0, max) : fallback;
export const directorModelUrl = (value: unknown) =>
  typeof value === "string" &&
  /^\/api\/upload\/content\/[1-9][0-9]*$/.test(value)
    ? value
    : "";
export const directorImageUrl = (value: unknown) =>
  typeof value === "string" && /^(https?:\/\/|\/(?!\/))/.test(value)
    ? value.slice(0, 4096)
    : "";
function readCamera(value: any, fallback: DirectorCamera): DirectorCamera {
  return {
    position: vector(value?.position, fallback.position),
    target: vector(value?.target, fallback.target),
    lens: finite(value?.lens, fallback.lens, 14, 135),
    ...(value?.roll !== undefined
      ? { roll: finite(value.roll, 0, -45, 45) }
      : {}),
  };
}
// Canvas documents and imported JSON cross a trust boundary. Keep only bounded,
// known fields; never load scripts, remote models or arbitrary object graphs.
export function readDirectorScene(value: unknown): DirectorScene {
  const defaults = newDirectorScene();
  if (!value || typeof value !== "object" || (value as any).version !== 1)
    return defaults;
  const raw = value as Record<string, any>;
  const ids = new Set<string>();
  const id = (candidate: unknown) => {
    let result = short(candidate, crypto.randomUUID());
    if (!result || ids.has(result)) result = crypto.randomUUID();
    ids.add(result);
    return result;
  };
  let actorBudget = 144,
    modelBudget = 8;
  const result: DirectorScene = {
    version: 1,
    animation: { duration: 6, tracks: [] },
    title: short(raw.title, defaults.title),
    description: short(raw.description, "", 4000),
    camera: readCamera(raw.camera, defaults.camera),
    autoAspect: finite(raw.autoAspect, 16 / 9, 0.2, 5),
    ratio: directorRatios.some((item) => item.id === raw.ratio)
      ? raw.ratio
      : defaults.ratio,
    lighting: ["daylight", "sunset", "night"].includes(raw.lighting)
      ? raw.lighting
      : "daylight",
    background: color(raw.background, defaults.background),
    panorama: {
      url: directorImageUrl(raw.panorama?.url),
      yaw: finite(raw.panorama?.yaw, 0, -180, 180),
      intensity: finite(raw.panorama?.intensity, 1, 0.1, 3),
    },
    groundVisible: raw.groundVisible !== false,
    objects: Array.isArray(raw.objects)
      ? raw.objects
          .slice(0, 80)
          .filter(
            (item) =>
              item && directorKinds.some((kind) => kind.id === item.kind),
          )
          .map((item, i) => {
            if (item.kind === "model" && modelBudget-- <= 0) return null;
            const fallback = newDirectorObject(item.kind, i);
            const crowd = {
              rows: Math.round(finite(item.crowd?.rows, 3, 1, 6)),
              columns: Math.round(finite(item.crowd?.columns, 3, 1, 6)),
              spacing: finite(item.crowd?.spacing, 1.2, 0.4, 5),
            };
            if (item.kind === "crowd") {
              crowd.columns = Math.min(crowd.columns, Math.max(1, actorBudget));
              crowd.rows = Math.min(
                crowd.rows,
                Math.max(1, Math.floor(actorBudget / crowd.columns)),
              );
            }
            const cost =
              item.kind === "crowd"
                ? crowd.rows * crowd.columns
                : item.kind === "actor"
                  ? 1
                  : 0;
            if (cost > actorBudget) return null;
            actorBudget -= cost;
            return {
              ...fallback,
              groupId: short(item.groupId, ""),
              modelUrl: directorModelUrl(item.modelUrl),
              id: id(item.id),
              name: short(item.name, fallback.name),
              color: color(item.color, fallback.color),
              pose: directorPoses.some((pose) => pose.id === item.pose)
                ? item.pose
                : "standing",
              body: directorBodies.some((body) => body.id === item.body)
                ? item.body
                : "standard",
              dimensions: [0, 1, 2].map((axis) =>
                finite(item.dimensions?.[axis], 1, 0.1, 10),
              ) as Vec3,
              crowd,
              locked: item.locked === true,
              joints: readDirectorJoints(item.joints),
              mirrored: item.mirrored === true,
              position: vector(item.position, fallback.position),
              rotation: finite(item.rotation, 0, -360, 360),
              rotationX: finite(item.rotationX, 0, -180, 180),
              rotationZ: finite(item.rotationZ, 0, -180, 180),
              scale: finite(item.scale, 1, 0.1, 10),
              visible: item.visible !== false,
              referenceUrl: directorImageUrl(item.referenceUrl),
            };
          })
          .filter((item): item is DirectorObject => item !== null)
      : defaults.objects,
    groups: Array.isArray(raw.groups)
      ? raw.groups
          .slice(0, 40)
          .filter((item) => item && typeof item === "object")
          .map((item, i) => ({
            id: id(item.id),
            name: short(item.name, `组合 ${i + 1}`, 40),
          }))
      : [],
    posePresets: Array.isArray(raw.posePresets)
      ? raw.posePresets
          .slice(0, 16)
          .filter((item) => item && typeof item === "object")
          .map((item, i) => ({
            id: id(item.id),
            name: short(item.name, `自定义姿势 ${i + 1}`, 40),
            pose: directorPoses.some((pose) => pose.id === item.pose)
              ? item.pose
              : "standing",
            joints: readDirectorJoints(item.joints),
            mirrored: item.mirrored === true,
          }))
      : [],
    shots: Array.isArray(raw.shots)
      ? raw.shots
          .slice(0, 24)
          .filter((item) => item && typeof item === "object")
          .map((item, i) => ({
            id: id(item.id),
            name: short(item.name, `镜头 ${i + 1}`),
            camera: readCamera(item.camera, defaults.camera),
            duration: finite(item.duration, 3, 1, 15),
          }))
      : [],
  };
  result.groups = result.groups.filter(
    (group) =>
      result.objects.filter((item) => item.groupId === group.id).length >= 2,
  );
  const groups = new Set(result.groups.map((group) => group.id));
  result.objects.forEach((item) => {
    if (!groups.has(item.groupId)) item.groupId = "";
  });
  result.animation = readDirectorAnimation(
    raw.animation,
    result.objects,
    result.camera,
  );
  return result;
}
export const directorRatios: { id: DirectorScene["ratio"]; label: string }[] = [
  { id: "auto", label: "自适应" },
  ...(["21:9", "16:9", "4:3", "1:1", "3:4", "9:16", "2.35:1"] as const).map(
    (id) => ({ id, label: id }),
  ),
];
export function directorAspect(
  ratio: DirectorScene["ratio"],
  autoAspect = 16 / 9,
) {
  if (ratio === "auto") return finite(autoAspect, 16 / 9, 0.2, 5);
  const [w, h] = ratio.split(":").map(Number);
  return w! / h!;
}
export function directorPrompt(scene: DirectorScene) {
  const references = [
    ...new Set(
      scene.objects
        .filter((item) => item.visible && item.referenceUrl)
        .map((item) => item.referenceUrl),
    ),
  ];
  return [
    "依据第一张 3D 构图参考图创作正式画面，保持人物数量、站位、遮挡关系、姿态、透视和镜头构图；将素模替换为有细节的角色和场景。",
    scene.description,
    `画幅 ${scene.ratio === "auto" ? `${scene.autoAspect.toFixed(3)}:1` : scene.ratio}，镜头焦距 ${scene.camera.lens}mm，灯光：${{ daylight: "日光", sunset: "暖色夕阳", night: "冷色夜景" }[scene.lighting]}。`,
    ...scene.objects
      .filter((item) => item.visible)
      .map(
        (item) =>
          `${item.name}：${directorKinds.find((kind) => kind.id === item.kind)?.label}，${item.color}，位置 (${item.position.join(", ")})，朝向 ${item.rotation}°${item.kind === "actor" || item.kind === "crowd" ? `，${directorBodies.find((body) => body.id === item.body)?.label}体型，${directorPoses.find((pose) => pose.id === item.pose)?.label}${item.kind === "crowd" ? `，${item.crowd.rows * item.crowd.columns} 人阵列` : ""}` : ""}。`,
      ),
    ...scene.objects
      .filter(
        (item) =>
          item.visible &&
          (item.kind === "actor" || item.kind === "crowd") &&
          (item.mirrored ||
            Object.values(item.joints).some((angles) =>
              angles.some((angle) => angle !== 0),
            )),
      )
      .map(
        (item) =>
          `${item.name} 已有自定义关节调整${item.mirrored ? "和左右镜像" : ""}，以构图参考图中的实际姿态为准。`,
      ),
    ...scene.objects
      .filter((item) => item.visible && item.referenceUrl)
      .map(
        (item) =>
          `参考图 ${references.indexOf(item.referenceUrl) + 2} 对应 ${item.name}，保留此角色身份和造型。`,
      ),
  ]
    .filter(Boolean)
    .join("\n");
}
