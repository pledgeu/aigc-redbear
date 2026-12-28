import type { CanvasNode } from "../../../entities/canvas/model/types";
import type { CanvasNodeRequest } from "@hidata/frontend-sdk/api";

type CanvasNodeLike = Partial<CanvasNode> | Record<string, any>;
type PromptNormalizer = (value: unknown) => string;

const INTERNAL_MEDIA_URL_PREFIXES = [
  "/api/upload/content/",
  "/api/upload/image-content",
  "/api/upload/media-content",
  "asset://",
];

export const persistableCanvasOutputUrl = (value: unknown) => {
  if (typeof value !== "string") return "";
  const normalized = value.trim();
  if (!normalized) return "";
  if (/^https?:\/\//i.test(normalized)) return normalized;
  return INTERNAL_MEDIA_URL_PREFIXES.some((prefix) =>
    normalized.startsWith(prefix),
  )
    ? normalized
    : "";
};

export const createCanvasPersistence = (normalizePrompt: PromptNormalizer) => {
  const shouldDropPersistedUrl = (value: unknown) => {
    if (typeof value !== "string") return false;
    return (
      value.startsWith("blob:") ||
      (value.startsWith("data:") && value.length > 180_000)
    );
  };

  const compactPersistedValue = (value: any): any => {
    if (shouldDropPersistedUrl(value)) return "";
    if (Array.isArray(value)) {
      return value.map(compactPersistedValue).filter(Boolean);
    }
    if (!value || typeof value !== "object") return value;
    const next: Record<string, any> = {};
    Object.entries(value).forEach(([key, item]) => {
      if (key === "raw") return;
      const compacted = compactPersistedValue(item);
      if (compacted !== "" && compacted !== undefined) {
        next[key] = compacted;
      }
    });
    return next;
  };

  const persistedNodePrompt = (node: CanvasNodeLike) => {
    const inputs =
      node?.inputs &&
      typeof node.inputs === "object" &&
      !Array.isArray(node.inputs)
        ? node.inputs
        : {};
    const outputs =
      node?.outputs &&
      typeof node.outputs === "object" &&
      !Array.isArray(node.outputs)
        ? node.outputs
        : {};
    const data =
      node?.data && typeof node.data === "object" && !Array.isArray(node.data)
        ? node.data
        : {};
    const fallback =
      inputs.prompt ||
      (node as any)?.prompt ||
      node?.outputText ||
      (node as any)?.output_text ||
      outputs.prompt_desc ||
      "";
    return normalizePrompt(
      data.promptDraft !== undefined ? data.promptDraft : fallback,
    );
  };

  const persistedNodeInputs = (node: CanvasNodeLike) => {
    const inputs =
      node?.inputs &&
      typeof node.inputs === "object" &&
      !Array.isArray(node.inputs)
        ? { ...node.inputs }
        : {};
    const prompt = persistedNodePrompt(node);
    if (inputs.prompt !== prompt) inputs.prompt = prompt;
    return inputs;
  };

  const persistableNode = (node: CanvasNode): CanvasNodeRequest => {
    const data = compactPersistedValue(node.data || {});
    const outputs = compactPersistedValue(node.outputs || {});
    const inputs = compactPersistedValue(persistedNodeInputs(node));
    const config = compactPersistedValue(node.config || {});
    const outputUrl = persistableCanvasOutputUrl(
      shouldDropPersistedUrl(node.outputUrl)
        ? String(
            outputs.image_url ||
              outputs.video_url ||
              outputs.audio_url ||
              outputs.cdn ||
              outputs.output ||
              data.src ||
              "",
          )
        : node.outputUrl,
    );
    return {
      id: node.id,
      type: node.type,
      name: node.name,
      x: node.x,
      y: node.y,
      inputPorts: [...node.inputPorts],
      outputPorts: [...node.outputPorts],
      status: node.status,
      error: node.error,
      outputUrl,
      outputText: node.outputText,
      taskId: node.taskId,
      config,
      data,
      outputs,
      inputs,
    };
  };

  return {
    shouldDropPersistedUrl,
    compactPersistedValue,
    persistedNodePrompt,
    persistedNodeInputs,
    persistableNode,
  };
};
