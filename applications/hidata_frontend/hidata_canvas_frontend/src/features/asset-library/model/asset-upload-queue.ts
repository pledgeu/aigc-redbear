import { validateAssetFile } from "./asset-file-types.ts";

export type UploadState =
  "queued" | "uploading" | "succeeded" | "failed" | "cancelled";
export type AssetUploadTask = {
  id: string;
  name: string;
  size: number;
  fingerprint: string;
  file: File | null;
  folderId: string;
  status: UploadState;
  error: string;
};
export { assetUploadAccept, validateAssetFile } from "./asset-file-types.ts";

/** Three requests at a time; failed files remain available for an explicit retry. */
export function createAssetUploadQueue(options: {
  tasks: AssetUploadTask[];
  upload: (file: File, folderId: string, signal: AbortSignal) => Promise<void>;
  onIdle?: () => void;
  concurrency?: number;
  timeoutMs?: number;
}) {
  let active = 0;
  let disposed = false;
  const controllers = new Map<string, AbortController>();
  function pump() {
    if (disposed) return;
    while (active < (options.concurrency || 3)) {
      const task = options.tasks.find((item) => item.status === "queued");
      if (!task) break;
      task.status = "uploading";
      active++;
      const controller = new AbortController();
      controllers.set(task.id, controller);
      let timedOut = false;
      const timeout = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, options.timeoutMs ?? 300_000);
      void (async () => {
        try {
          if (!task.file) throw new Error("请重新选择文件");
          const format = validateAssetFile(task.file);
          const file = task.file.type
            ? task.file
            : new File([task.file], task.name, { type: format.mime });
          await options.upload(file, task.folderId, controller.signal);
          controller.signal.throwIfAborted();
          task.status = "succeeded";
          task.file = null;
        } catch (error) {
          task.status =
            controller.signal.aborted && !timedOut ? "cancelled" : "failed";
          task.error = timedOut
            ? "上传超时，请重试"
            : error instanceof Error
              ? error.message
              : "上传失败";
        } finally {
          clearTimeout(timeout);
          active--;
          controllers.delete(task.id);
          if (!disposed) {
            pump();
            if (
              !active &&
              !options.tasks.some((item) => item.status === "queued")
            )
              options.onIdle?.();
          }
        }
      })();
    }
  }
  return {
    add(files: File[], folderId = "") {
      if (disposed) return 0;
      let skipped = 0;
      for (const file of files) {
        const fingerprint = `${folderId}:${file.name}:${file.size}:${file.lastModified}`;
        if (
          options.tasks.some(
            (item) =>
              item.fingerprint === fingerprint && item.status !== "cancelled",
          )
        ) {
          skipped++;
          continue;
        }
        let error = "";
        try {
          validateAssetFile(file);
        } catch (cause) {
          error = (cause as Error).message;
        }
        options.tasks.push({
          id: crypto.randomUUID(),
          name: file.name,
          size: file.size,
          fingerprint,
          file,
          folderId,
          status: error ? "failed" : "queued",
          error,
        });
      }
      pump();
      return skipped;
    },
    retry(id?: string) {
      for (const task of options.tasks) {
        if ((!id || id === task.id) && task.status === "failed" && task.file) {
          task.status = "queued";
          task.error = "";
        }
      }
      pump();
    },
    cancelPending() {
      for (const task of options.tasks) {
        if (task.status === "queued") {
          task.status = "cancelled";
          task.file = null;
        }
      }
    },
    dispose() {
      disposed = true;
      for (const controller of controllers.values()) controller.abort();
      for (const task of options.tasks) {
        task.file = null;
        if (task.status === "queued") task.status = "cancelled";
      }
    },
  };
}
