import type { CanvasNode, CanvasNodeType } from "@/entities/canvas/model/types";
import { getNodeOutputUrl } from "./media-presentation";

export const MIN_CANVAS_ZOOM = 1 / 64;
export const MAX_CANVAS_ZOOM = 32;

export const clampCanvasZoom = (value: number) =>
  Math.max(
    MIN_CANVAS_ZOOM,
    Math.min(MAX_CANVAS_ZOOM, Number.isFinite(value) ? value : 1),
  );

export const normalizeWheelDelta = (
  value: number,
  mode: number,
  viewportSize: number,
) => {
  if (mode === 1) return value * 16;
  if (mode === 2) return value * viewportSize;
  return value;
};

export const parseCanvasAspectRatio = (value: unknown) => {
  const match = String(value || "")
    .trim()
    .match(/^(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)$/);
  if (!match) return 0;
  const width = Number(match[1]);
  const height = Number(match[2]);
  return width > 0 && height > 0 ? width / height : 0;
};

export const fitMediaNodeSize = (aspectRatio: number) => {
  if (!Number.isFinite(aspectRatio) || aspectRatio <= 0) return null;
  if (aspectRatio >= 1) {
    const height = Math.min(390, 690 / aspectRatio);
    return {
      width: height * aspectRatio,
      height,
    };
  }
  return {
    width: 390 * aspectRatio,
    height: 390,
  };
};

export const getMediaNodeSize = (node: CanvasNode) => {
  const configuredSize = fitMediaNodeSize(
    parseCanvasAspectRatio(node.config?.ratio),
  );
  const hasMedia = Boolean(getNodeOutputUrl(node));
  const measuredAspectRatio = Number(node.data?.mediaAspectRatio || 0);
  // Once a node has real media, its intrinsic ratio is the source of truth.
  // The configured ratio only describes the next generation request and can
  // differ from imported media or from a provider's actual output.
  if (
    hasMedia &&
    Number.isFinite(measuredAspectRatio) &&
    measuredAspectRatio > 0
  ) {
    const measuredSize = fitMediaNodeSize(measuredAspectRatio);
    if (measuredSize) return measuredSize;
  }
  const mediaWidth = Number(node.data?.mediaWidth || 0);
  const mediaHeight = Number(node.data?.mediaHeight || 0);
  if (hasMedia && mediaWidth > 0 && mediaHeight > 0) {
    const measuredSize = fitMediaNodeSize(mediaWidth / mediaHeight);
    if (measuredSize) return measuredSize;
  }
  if (node.data?.ratioOverride === node.config?.ratio && configuredSize)
    return configuredSize;
  if (mediaWidth > 0 && mediaHeight > 0) {
    const measuredSize = fitMediaNodeSize(mediaWidth / mediaHeight);
    if (measuredSize) return measuredSize;
  }
  if (configuredSize) return configuredSize;
  return node.type === "video"
    ? { width: 690, height: 390 }
    : { width: 390, height: 390 };
};

export const getCanvasNodeSize = (node: CanvasNode) => {
  if (node.type === "image" || node.type === "video")
    return getMediaNodeSize(node);
  if (node.type === "music") {
    return getNodeOutputUrl(node)
      ? { width: 630, height: 285 }
      : { width: 690, height: 310 };
  }
  return { width: 390, height: 390 };
};

export const getPromptCardSize = (type: CanvasNodeType) => {
  if (type === "image") {
    return { width: 1360, height: 340 };
  }
  if (type === "video") {
    return { width: 1280, height: 320 };
  }
  if (type === "music") {
    return { width: 980, height: 370 };
  }
  return { width: 1260, height: 330 };
};
