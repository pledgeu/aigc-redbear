import { authFetch } from "@/shared/api/auth";
import type { Generation } from "./api";

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob),
    link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

export function downloadText(taskId: string, content: string, index = 0) {
  let json = false;
  try {
    JSON.parse(content);
    json = true;
  } catch {
    /* Plain text output. */
  }
  saveBlob(
    new Blob([content], {
      type: json
        ? "application/json;charset=utf-8"
        : "text/plain;charset=utf-8",
    }),
    `${taskId}${index ? "-" + index : ""}.${json ? "json" : "txt"}`,
  );
}

export async function downloadOutput(
  taskId: string,
  out: Generation["outputs"][number],
  signal?: AbortSignal,
) {
  const response = await authFetch(out.url, { signal });
  if (!response.ok) throw new Error("下载失败，请重新查询任务后重试。");
  const blob = await response.blob();
  if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
  const extensions: Record<string, string> = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/avif": "avif",
    "video/mp4": "mp4",
    "video/webm": "webm",
    "video/quicktime": "mov",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/aac": "aac",
    "audio/opus": "opus",
    "audio/flac": "flac",
    "audio/ogg": "ogg",
    "audio/pcm": "pcm",
  };
  const extension =
    extensions[blob.type.split(";")[0] || ""] ||
    (out.type === "image" ? "png" : out.type === "video" ? "mp4" : "mp3");
  saveBlob(blob, `${taskId}-${out.file_id}.${extension}`);
}

export async function downloadGeneration(
  task: Generation,
  signal?: AbortSignal,
) {
  for (const out of task.outputs)
    await downloadOutput(task.task_id, out, signal);
  if (signal?.aborted) return;
  task.text_outputs?.forEach((out, index) =>
    downloadText(task.task_id, out.content, index),
  );
}
