import { authFetch } from "@/shared/api/auth";
import type { Generation } from "./api";

import { maxArchiveBytes, resultZip } from "./result-zip";

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob),
    link = document.createElement("a");
  link.href = url;
  link.download = filename;
  try {
    link.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
}

function textFile(taskId: string, content: string, index = 0) {
  let json = false;
  try {
    JSON.parse(content);
    json = true;
  } catch {
    /* Plain text output. */
  }
  return new File(
    [content],
    `${taskId}${index ? "-" + index : ""}.${json ? "json" : "txt"}`,
    {
      type: json
        ? "application/json;charset=utf-8"
        : "text/plain;charset=utf-8",
    },
  );
}

export function downloadText(taskId: string, content: string, index = 0) {
  const file = textFile(taskId, content, index);
  saveBlob(file, file.name);
}

const extensions: Record<string, string> = {
  "image/jpeg": "jpg",
  "image/png": "png",
  "image/webp": "webp",
  "image/gif": "gif",
  "image/avif": "avif",
  "video/mp4": "mp4",
  "video/webm": "webm",
  "video/quicktime": "mov",
  "video/x-m4v": "m4v",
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
  "audio/webm": "webm",
};

class SessionExpired extends Error {}

class SizeLimit extends Error {
  constructor() {
    super("文件合计超过 256 MiB，请分批或单独下载。");
  }
}

export async function outputFile(
  taskId: string,
  out: Generation["outputs"][number],
  signal?: AbortSignal,
  remaining = Infinity,
) {
  signal?.throwIfAborted();
  const response = await authFetch(out.url, {
    signal,
    mode: "same-origin",
    redirect: "error",
  });
  const type =
    response.headers.get("Content-Type")?.split(";")[0]?.trim().toLowerCase() ||
    "";
  // The media endpoint serves raw PCM as an octet-stream attachment.
  const extension =
    out.type === "audio" && type === "application/octet-stream"
      ? "pcm"
      : type.startsWith(out.type + "/") && extensions[type];
  if (response.status !== 200 || !extension) {
    await response.body?.cancel();
    if (response.status === 401) throw new SessionExpired("请重新登录后下载。");
    throw new Error("下载失败，请重新查询任务后重试。");
  }
  const length = Number(response.headers.get("Content-Length"));
  if (length > remaining) {
    await response.body?.cancel();
    throw new SizeLimit();
  }
  // Stream through the browser's blob store. Enforce the same byte limit
  // even when the server omits Content-Length.
  let bytes = 0;
  const stream = Number.isFinite(remaining)
    ? response.body?.pipeThrough(
        new TransformStream<Uint8Array, Uint8Array>({
          transform(chunk, controller) {
            bytes += chunk.byteLength;
            if (bytes > remaining) throw new SizeLimit();
            controller.enqueue(chunk);
          },
        }),
        { signal },
      )
    : undefined;
  const blob = await (stream ? new Response(stream) : response).blob();
  signal?.throwIfAborted();
  if (
    !blob.size ||
    (length &&
      !response.headers.has("Content-Encoding") &&
      length !== blob.size)
  )
    throw new Error("文件不完整，请刷新后再试。");
  return new File([blob], `${taskId}-${out.file_id}.${extension}`, { type });
}

export async function downloadOutput(
  taskId: string,
  out: Generation["outputs"][number],
  signal?: AbortSignal,
) {
  const file = await outputFile(taskId, out, signal);
  signal?.throwIfAborted();
  saveBlob(file, file.name);
}

// A single browser download avoids the multiple-download permission prompt.
// Keep each task intact so retrying a failed selection won't duplicate files.
export async function downloadResults(
  tasks: Generation[],
  signal: AbortSignal,
  progress: (message: string) => void,
) {
  const files: File[] = [],
    failed: string[] = [];
  const single =
    tasks.length === 1 &&
    tasks[0]!.outputs.length + (tasks[0]!.text_outputs?.length ?? 0) === 1;
  let remaining = single ? Infinity : maxArchiveBytes,
    oversized = false;
  for (const [index, task] of tasks.entries()) {
    signal.throwIfAborted();
    progress(`正在读取结果 ${index + 1} / ${tasks.length}…`);
    const start = files.length,
      budget = remaining;
    try {
      if (task.status !== "succeeded") throw new Error();
      for (const out of task.outputs) {
        const file = await outputFile(task.task_id, out, signal, remaining);
        files.push(file);
        remaining -= file.size;
      }
      for (const [i, text] of (task.text_outputs || []).entries()) {
        const file = textFile(task.task_id, text.content, i);
        if (file.size > remaining) throw new SizeLimit();
        files.push(file);
        remaining -= file.size;
      }
      if (files.length === start) throw new Error();
    } catch (error) {
      signal.throwIfAborted();
      if (error instanceof SessionExpired) {
        return {
          failed: tasks.map((task) => task.task_id),
          notice: "",
          error: error.message,
        };
      }
      files.length = start;
      remaining = budget;
      if (error instanceof SizeLimit) oversized = true;
      failed.push(task.task_id);
    }
  }
  signal.throwIfAborted();
  const zip = tasks.length > 1 || files.length > 1;
  if (files.length && zip) {
    progress(`正在打包 ${files.length} 个文件…`);
    const blob = await resultZip(files, signal);
    signal.throwIfAborted();
    saveBlob(blob, `HiSpeed-${Date.now()}.zip`);
  } else if (files[0]) saveBlob(files[0], files[0].name);
  return {
    failed,
    notice: files.length
      ? `已发起${zip ? " ZIP " : ""}下载，共 ${files.length} 个文件。`
      : "",
    error: failed.length
      ? `${failed.length} 个任务未下载。${oversized ? new SizeLimit().message : "请刷新后重试。"}`
      : "",
  };
}
