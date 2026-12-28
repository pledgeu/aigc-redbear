import type { ImageToolOptions, ImageToolResult } from "./image-tools-client";

export type ImageToolCheckpoint = {
  key: string;
  body: Record<string, unknown>;
  tool: string;
  taskId?: string;
  phase:
    "ready" | "submitting" | "unknown" | "polling" | "completed" | "failed";
};
type Ports = {
  request: (url: string, init?: RequestInit) => Promise<Response>;
  upload: (blob: Blob, name: string) => Promise<{ file_id: number }>;
  read: (nodeId: string) => ImageToolCheckpoint | undefined;
  save: (nodeId: string, checkpoint: ImageToolCheckpoint) => void;
  disposed: () => boolean;
  delay?: () => Promise<void>;
};
const models: Record<string, string> = {
  "upscale-crisp": "ws-image-upscale-crisp",
  "edit-qwen": "ws-image-edit-qwen",
  erase: "ws-image-erase",
  outpaint: "ws-image-outpaint",
  "remove-background": "ws-image-remove-background",
  layered: "ws-image-layered",
};
async function readResponse(response: Response) {
  const envelope = await response.json().catch(() => null);
  if (!response.ok || envelope?.code !== 200 || !envelope.data) {
    const error = new Error(
      envelope?.message || "图片任务响应无效",
    ) as Error & { status?: number };
    error.status = response.status;
    throw error;
  }
  return envelope.data;
}
/** Checkpoints belong to the authenticated canvas node, never a global shared cache. */
export function createImageToolTaskClient(mock: boolean, ports: Ports) {
  const active = new Set<string>();
  return async (
    options: ImageToolOptions & {
      nodeId: string;
      layerCount?: number;
      resume?: boolean;
    },
  ): Promise<ImageToolResult & { layers?: Blob[] }> => {
    if (!models[options.tool] || !options.nodeId || !options.imageBlob.size)
      throw new Error("图片工具或源文件无效");
    if (mock)
      return {
        blob: options.imageBlob,
        layers:
          options.tool === "layered"
            ? Array.from(
                { length: options.layerCount || 4 },
                () => options.imageBlob,
              )
            : undefined,
        model: "本地演示（未执行 AI 处理）",
        elapsedMs: 0,
        mock: true,
      };
    if (active.has(options.nodeId))
      throw new Error("该图片任务正在处理，请勿重复提交");
    active.add(options.nodeId);
    let state = ports.read(options.nodeId);
    const save = () => ports.save(options.nodeId, structuredClone(state!));
    try {
      if (state?.phase === "failed" && !options.resume) {
        state = {
          ...state,
          key: crypto.randomUUID(),
          taskId: undefined,
          phase: "ready",
        };
        save();
      }
      if (!state || state.phase === "failed") {
        if (options.resume)
          throw new Error("缺少原始任务快照，不能自动重新付费提交");
        if (options.tool === "erase" && !options.maskBlob?.size)
          throw new Error("擦除必须提供精准蒙版");
        if (options.size) throw new Error("当前专用工具不支持尺寸覆盖");
        const files = [
          await ports.upload(options.imageBlob, "tool-source.png"),
        ];
        if (options.maskBlob)
          files.push(await ports.upload(options.maskBlob, "tool-mask.png"));
        if (
          files.some(
            (file) => !Number.isSafeInteger(file.file_id) || file.file_id <= 0,
          )
        )
          throw new Error("素材上传未返回有效文件标识");
        state = {
          key: crypto.randomUUID(),
          tool: options.tool,
          phase: "ready",
          body: {
            model_code: models[options.tool],
            task_type: "image_to_image",
            title: `图片工具 ${options.tool}`,
            prompt:
              options.prompt?.trim() || "执行指定图片工具；不要修改未指定区域",
            params:
              options.tool === "layered"
                ? { provider_options: { num_layers: options.layerCount || 4 } }
                : {},
            input_files: files.map((file) => ({
              file_id: file.file_id,
              role: "reference_image",
            })),
          },
        };
        save();
      }
      if (!state.taskId) {
        if (options.resume && ["unknown", "submitting"].includes(state.phase))
          throw new Error("提交结果待核对；请手动重试原请求，不自动重新提交");
        const body = JSON.stringify(state.body);
        const quote = await readResponse(
          await ports.request("/api/generation/quote", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body,
          }),
        );
        if (!quote.quote_token || !Number.isFinite(quote.quoted_point))
          throw new Error("图片处理报价无效，未提交任务");
        state.phase = "submitting";
        save();
        try {
          const accepted = await readResponse(
            await ports.request("/api/generation/tasks", {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
                "Idempotency-Key": state.key,
                "X-Generation-Quote-Token": quote.quote_token,
              },
              body,
            }),
          );
          if (!accepted.task_id)
            throw new Error("提交未返回任务标识，请核对原请求");
          state.taskId = accepted.task_id;
          state.phase = "polling";
          save();
        } catch (error) {
          const status = (error as Error & { status?: number }).status;
          state.phase =
            status && [400, 401, 403, 404, 422].includes(status)
              ? "failed"
              : "unknown";
          save();
          throw error;
        }
      }
      for (let attempt = 0; attempt < 240; attempt++) {
        if (ports.disposed())
          throw new Error("页面已关闭，任务保留在服务端；重新打开后恢复查询");
        const task = await readResponse(
          await ports.request(
            `/api/generation/tasks/${encodeURIComponent(state.taskId!)}`,
          ),
        );
        if (["failed", "cancelled"].includes(task.status)) {
          state.phase = "failed";
          save();
          throw new Error(task.error_message || "图片处理失败");
        }
        if (task.status === "success") {
          const outputs = task.outputs?.filter(
            (output: { output_type: string; file_id: number }) =>
              output.output_type === "image" && output.file_id > 0,
          );
          if (!outputs?.length || outputs.length > 16)
            throw new Error("图片任务缺少有效输出，请核对已付费任务");
          const layers: Blob[] = [];
          for (const output of outputs) {
            const response = await ports.request(
              `/api/upload/content/${output.file_id}`,
            );
            if (!response.ok)
              throw new Error(
                "任务已完成，但图片读取失败；保留任务标识以便恢复",
              );
            const blob = await response.blob();
            if (
              !blob.size ||
              !["image/png", "image/jpeg", "image/webp"].includes(
                blob.type.split(";")[0],
              )
            )
              throw new Error("图片任务返回无效文件");
            if (
              options.tool === "layered" &&
              blob.type.split(";")[0] !== "image/png"
            )
              throw new Error("分层任务必须返回PNG图层");
            layers.push(blob);
          }
          state.phase = "completed";
          save();
          return {
            blob: layers[0]!,
            layers,
            model: String(state.body.model_code),
            elapsedMs: 0,
          };
        }
        await (ports.delay?.() ||
          new Promise((resolve) => setTimeout(resolve, 3000)));
      }
      throw new Error(
        "图片任务仍在服务端处理，稍后恢复查询；不要重新付费创建任务",
      );
    } finally {
      active.delete(options.nodeId);
    }
  };
}
