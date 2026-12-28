import {
  copyDirectorPose,
  readDirectorJoints,
  directorJointControls,
  type DirectorPoseValue,
} from "./director-pose.ts";
import { directorPoses } from "./director-studio.ts";
import type {
  DirectorCamera,
  DirectorObject,
  DirectorScene,
  Vec3,
} from "./director-studio.ts";

export type DirectorEase = "linear" | "smooth" | "hold";
export type DirectorMotion = {
  position: Vec3;
  rotation: Vec3;
  scale: number;
  pose?: DirectorPoseValue;
};
export type DirectorPath = { out: Vec3; in: Vec3 };
export type DirectorKeyframe<T> = {
  time: number;
  ease: DirectorEase;
  path?: DirectorPath;
  value: T;
};
export type DirectorTrack =
  | { target: ""; keys: DirectorKeyframe<DirectorCamera>[] }
  | { target: string; keys: DirectorKeyframe<DirectorMotion>[] };
export type DirectorAnimation = { duration: number; tracks: DirectorTrack[] };
export type DirectorFrame = {
  camera: DirectorCamera;
  objects: { id: string; value: DirectorMotion }[];
};
const copy = <T>(v: T): T => JSON.parse(JSON.stringify(v));
const bound = (v: unknown, fallback: number, min: number, max: number) =>
  typeof v === "number" && Number.isFinite(v)
    ? Math.max(min, Math.min(max, v))
    : fallback;
const vec = (v: any, fallback: Vec3, limit = 100): Vec3 =>
  fallback.map((n, i) => bound(v?.[i], n, -limit, limit)) as Vec3;
export const directorMotion = (item: DirectorObject): DirectorMotion => ({
  position: [...item.position],
  rotation: [item.rotationX, item.rotation, item.rotationZ],
  scale: item.scale,
  ...(item.kind === "actor" || item.kind === "crowd"
    ? { pose: copyDirectorPose(item) }
    : {}),
});
export function readDirectorAnimation(
  raw: any,
  objects: DirectorObject[],
  camera: DirectorCamera,
): DirectorAnimation {
  const duration = Math.round(bound(raw?.duration, 6, 1, 60) * 100) / 100,
    tracks: DirectorTrack[] = [],
    targets = new Set<string>();
  let budget = 320;
  for (const track of Array.isArray(raw?.tracks)
    ? raw.tracks.slice(0, 81)
    : []) {
    if (!track || typeof track.target !== "string" || targets.has(track.target))
      continue;
    const object = objects.find((item) => item.id === track.target);
    if (track.target !== "" && !object) continue;
    targets.add(track.target);
    const keys = new Map<number, DirectorKeyframe<any>>();
    for (const key of Array.isArray(track.keys)
      ? track.keys.slice(0, 80)
      : []) {
      if (
        !budget ||
        !key ||
        typeof key.time !== "number" ||
        !Number.isFinite(key.time) ||
        key.time < 0 ||
        key.time > duration ||
        !key.value
      )
        continue;
      const time = Math.round(key.time * 100) / 100,
        value = key.value;
      keys.set(time, {
        time,
        ...(key.path && typeof key.path === "object"
          ? {
              path: {
                out: vec(key.path.out, [0, 0, 0]),
                in: vec(key.path.in, [0, 0, 0]),
              },
            }
          : {}),
        ease: ["linear", "smooth", "hold"].includes(key.ease)
          ? key.ease
          : "smooth",
        value: object
          ? {
              position: vec(value.position, object.position),
              rotation: vec(
                value.rotation,
                directorMotion(object).rotation,
                360,
              ),
              scale: bound(value.scale, object.scale, 0.1, 10),
              ...(object.kind === "actor" || object.kind === "crowd"
                ? {
                    pose: {
                      pose: directorPoses.some((p) => p.id === value.pose?.pose)
                        ? value.pose.pose
                        : object.pose,
                      joints: readDirectorJoints(
                        value.pose?.joints ?? object.joints,
                      ),
                      mirrored: value.pose
                        ? value.pose.mirrored === true
                        : object.mirrored,
                    },
                  }
                : {}),
            }
          : {
              position: vec(value.position, camera.position),
              target: vec(value.target, camera.target),
              lens: bound(value.lens, camera.lens, 14, 135),
              ...(value.roll !== undefined
                ? { roll: bound(value.roll, 0, -45, 45) }
                : {}),
            },
      });
      budget--;
    }
    if (keys.size)
      tracks.push({
        target: track.target,
        keys: [...keys.values()].sort((a, b) => a.time - b.time),
      } as DirectorTrack);
  }
  return { duration, tracks };
}
export function setDirectorKey(
  scene: DirectorScene,
  target: string,
  time: number,
  ease: DirectorEase = "smooth",
) {
  const object = scene.objects.find((item) => item.id === target);
  if (target && (!object || object.locked))
    throw new Error("请先选择未锁定的对象");
  const t = Math.round(bound(time, 0, 0, scene.animation.duration) * 100) / 100;
  let track = scene.animation.tracks.find((item) => item.target === target);
  const existing = track?.keys.find((item) => item.time === t);
  if (
    !existing &&
    (scene.animation.tracks.reduce((n, item) => n + item.keys.length, 0) >=
      320 ||
      (track?.keys.length || 0) >= 80)
  )
    throw new Error("最多 320 个关键帧，每条轨道最多 80 个");
  const key = {
    time: t,
    ease: existing?.ease || ease,
    ...(existing?.path ? { path: copy(existing.path) } : {}),
    value: object ? directorMotion(object) : copy(scene.camera),
  };
  if (!track) {
    track = { target, keys: [] };
    scene.animation.tracks.push(track);
  }
  // The target determines the value shape; sanitation verifies this on load/save.
  const keys = track.keys as DirectorKeyframe<
    DirectorMotion | DirectorCamera
  >[];
  if (existing) keys[keys.indexOf(existing)] = key;
  else keys.push(key);
  keys.sort((a, b) => a.time - b.time);
}
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const mixVec = (a: Vec3, b: Vec3, t: number): Vec3 =>
  a.map((n, i) => mix(n, b[i]!, t)) as Vec3;
function sample<T>(
  keys: DirectorKeyframe<T>[],
  seconds: number,
  interpolate: (a: T, b: T, t: number, path?: DirectorPath) => T,
): T {
  if (seconds <= keys[0]!.time) return copy(keys[0]!.value);
  const right = keys.findIndex((key) => key.time > seconds);
  if (right < 0) return copy(keys.at(-1)!.value);
  const a = keys[right - 1]!,
    b = keys[right]!,
    t = (seconds - a.time) / (b.time - a.time);
  return interpolate(
    a.value,
    b.value,
    a.ease === "hold" ? 0 : a.ease === "smooth" ? t * t * (3 - 2 * t) : t,
    a.path,
  );
}
export function sampleDirectorAnimation(
  scene: DirectorScene,
  seconds: number,
): DirectorFrame {
  const frame: DirectorFrame = {
    camera: copy(scene.camera),
    objects: scene.objects.map((item) => ({
      id: item.id,
      value: directorMotion(item),
    })),
  };
  for (const track of scene.animation.tracks) {
    if (!track.keys.length) continue;
    if (!track.target)
      frame.camera = sample(
        track.keys as DirectorKeyframe<DirectorCamera>[],
        seconds,
        (a, b, t, path) => ({
          position: directorPathPoint(a.position, b.position, t, path),
          target: mixVec(a.target, b.target, t),
          lens: mix(a.lens, b.lens, t),
          ...(a.roll !== undefined || b.roll !== undefined
            ? { roll: mix(a.roll || 0, b.roll || 0, t) }
            : {}),
        }),
      );
    else {
      const object = frame.objects.find((item) => item.id === track.target);
      if (object)
        object.value = sample(
          track.keys as DirectorKeyframe<DirectorMotion>[],
          seconds,
          (a, b, t, path) => ({
            position: directorPathPoint(a.position, b.position, t, path),
            ...(a.pose && b.pose
              ? { pose: mixDirectorPose(a.pose, b.pose, t) }
              : {}),
            scale: mix(a.scale, b.scale, t),
            rotation: a.rotation.map(
              (n, i) =>
                ((((n +
                  (((((b.rotation[i]! - n) % 360) + 540) % 360) - 180) * t +
                  180) %
                  360) +
                  360) %
                  360) -
                180,
            ) as Vec3,
          }),
        );
    }
  }
  return frame;
}

export function directorPathPoint(
  a: Vec3,
  b: Vec3,
  t: number,
  path?: DirectorPath,
): Vec3 {
  if (!path) return mixVec(a, b, t);
  const u = 1 - t;
  return a.map(
    (n, i) =>
      u * u * u * n +
      3 * u * u * t * bound(n + path.out[i]!, n, -100, 100) +
      3 * u * t * t * bound(b[i]! + path.in[i]!, b[i]!, -100, 100) +
      t * t * t * b[i]!,
  ) as Vec3;
}
function mixDirectorPose(
  a: DirectorPoseValue,
  b: DirectorPoseValue,
  t: number,
): DirectorPoseValue {
  // Presets define different rest geometries. Discrete preset/mirror changes occur at the next key;
  // angles within a shared rest pose interpolate continuously without stretching limbs.
  if (a.pose !== b.pose || a.mirrored !== b.mirrored)
    return copyDirectorPose(t < 1 ? a : b);
  const joints = readDirectorJoints(a.joints);
  for (const joint of directorJointControls)
    joints[joint.id] = mixVec(a.joints[joint.id], b.joints[joint.id], t);
  return { ...a, joints: readDirectorJoints(joints) };
}
