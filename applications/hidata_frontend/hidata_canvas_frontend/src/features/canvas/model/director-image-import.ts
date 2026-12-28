import { FilesetResolver, PoseLandmarker } from "@mediapipe/tasks-vision";
import simdLoader from "../../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.js?url";
import simdBinary from "../../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.wasm?url";
import plainLoader from "../../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_nosimd_internal.js?url";
import plainBinary from "../../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_nosimd_internal.wasm?url";
import * as THREE from "three";
import {
  newDirectorScene,
  newDirectorObject,
  directorRatios,
  directorAspect,
} from "./director-studio";
import { buildDirectorObject } from "./director-geometry";
import { solveDirectorIK } from "./director-ik";
import { disposeDirectorObject } from "./director-model";

let detector: Promise<PoseLandmarker> | undefined;
async function bodyDetector() {
  if (!detector)
    detector = (async () => {
      const simd = await FilesetResolver.isSimdSupported();
      return PoseLandmarker.createFromOptions(
        {
          wasmLoaderPath: simd ? simdLoader : plainLoader,
          wasmBinaryPath: simd ? simdBinary : plainBinary,
        },
        {
          baseOptions: {
            modelAssetPath: `${import.meta.env.BASE_URL}models/character-studio/pose_landmarker_lite.task`,
            delegate: "CPU",
          },
          runningMode: "IMAGE",
          numPoses: 8,
          minPoseDetectionConfidence: 0.55,
          minPosePresenceConfidence: 0.55,
        },
      );
    })().catch((error) => {
      detector = undefined;
      throw error;
    });
  return detector;
}

/** A single image gives approximate blocking, not a metric reconstruction of a room. */
export async function importDirectorImage(image: HTMLImageElement) {
  const detector = await bodyDetector();
  // Bound synchronous inference work and memory for large phone photos.
  const canvas = document.createElement("canvas");
  const size = Math.min(
    1,
    1600 / Math.max(image.naturalWidth, image.naturalHeight),
  );
  canvas.width = Math.max(1, Math.round(image.naturalWidth * size));
  canvas.height = Math.max(1, Math.round(image.naturalHeight * size));
  canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
  const poses = detector
    .detect(canvas)
    .landmarks.filter((points) =>
      [11, 12, 23, 24, 27, 28].every(
        (index) => (points[index]?.visibility ?? 0) >= 0.5,
      ),
    )
    .sort((a, b) => a[23]!.x + a[24]!.x - (b[23]!.x + b[24]!.x));
  if (!poses.length)
    throw new Error(
      "未识别到清晰的全身人物。请使用手脚可见的单人或多人图片；当前不支持从空场景还原建筑和家具。",
    );
  const aspect = image.naturalWidth / image.naturalHeight;
  const heights = poses.map((points) =>
    Math.max(
      0.15,
      Math.max(points[27]!.y, points[28]!.y) - points[0]!.y + 0.06,
    ),
  );
  const span = 1.95 / Math.max(...heights);
  const floor = Math.max(
    ...poses.map((points) => Math.max(points[27]!.y, points[28]!.y)),
  );
  const scene = newDirectorScene();
  scene.title = "识图站位参考";
  scene.objects = poses.map((points, index) => {
    const item = newDirectorObject("actor", index);
    const center = (points[23]!.x + points[24]!.x) / 2;
    const foot = Math.max(points[27]!.y, points[28]!.y);
    item.name = `识图角色 ${index + 1}`;
    item.scale = Math.max(0.4, heights[index]! / Math.max(...heights));
    item.position = [(center - 0.5) * span * aspect, 0, (foot - floor) * span];
    const root = buildDirectorObject(item);
    root.position.fromArray(item.position);
    root.scale.setScalar(item.scale);
    // Use screen-left/right to match the front-facing editable mannequin.
    const leftIsLeft = points[11]!.x < points[12]!.x;
    const tips = [
      ["leftHand", leftIsLeft ? 15 : 16],
      ["rightHand", leftIsLeft ? 16 : 15],
      ["leftFoot", leftIsLeft ? 27 : 28],
      ["rightFoot", leftIsLeft ? 28 : 27],
    ] as const;
    try {
      for (const [effector, pointIndex] of tips) {
        const point = points[pointIndex]!;
        if ((point.visibility ?? 0) < 0.55) continue;
        const target = new THREE.Vector3(
          item.position[0] + (point.x - center) * span * aspect,
          Math.max(0.08 * item.scale, (foot - point.y) * span),
          item.position[2] + 0.04 * item.scale,
        );
        item.joints = solveDirectorIK(
          root,
          effector,
          target,
          item.joints,
        ).joints;
      }
    } finally {
      disposeDirectorObject(root);
    }
    return item;
  });
  scene.ratio = directorRatios
    .filter((r) => r.id !== "auto")
    .sort(
      (a, b) =>
        Math.abs(directorAspect(a.id) - aspect) -
        Math.abs(directorAspect(b.id) - aspect),
    )[0]!.id;
  scene.camera = {
    position: [0, span / 2, Math.max(3, span * Math.max(1, aspect) * 1.7)],
    target: [0, span / 2, 0],
    lens: 45,
  };
  scene.description =
    "依据图片识别的人物站位与手脚姿态参考；深度为估计值，可继续调整。";
  return scene;
}
