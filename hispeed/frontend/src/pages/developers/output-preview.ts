import type { Generation } from "./api";

// The generation service writes a returned last frame after its video.
// Older responses have no role field. Never guess from an arbitrary image.
export function lastFrame(task: Generation) {
  const [video, frame] = task.outputs;
  if (
    task.parameters?.return_last_frame === true &&
    task.outputs.length === 2 &&
    video?.type === "video" &&
    frame?.type === "image"
  )
    return frame;
}

export function videoAspect(task: Generation) {
  const ratio = task.parameters?.ratio ?? task.parameters?.aspect_ratio;
  if (typeof ratio !== "string") return;
  const match = /^([1-9]\d{0,4}):([1-9]\d{0,4})$/.exec(ratio);
  if (match) return Number(match[1]) / Number(match[2]);
}
