import { readStoredRevisions, recordRevision } from "./canvas-revision-mock";
import { frontendEnvironment, mockEnabled } from "@/shared/config/runtime";
import previewOutputImage from "@/shared/assets/images/marketing/case_multimodal.optimized.jpg";
import previewReferenceImage from "@/shared/assets/images/marketing/image2_synth.optimized.jpg";
import type { CanvasRequest } from "@hidata/frontend-sdk/api";
import type {
  CanvasDocument,
  CanvasRunNodeResult,
} from "@/entities/canvas/model/types";
function assertMock() {
  if (!mockEnabled) throw new Error("当前环境禁止画布演示数据");
}
export const MOCK_CANVAS_ID = "preview-demo";
const guestPreviewCanvas: CanvasDocument = {
  id: MOCK_CANVAS_ID,
  title: "品牌主视觉画布",
  zoom: 0.6,
  viewport: { x: 180, y: 175, zoom: 0.6 },
  nodes: [
    {
      id: "preview-brief",
      type: "text",
      name: "创意简报",
      x: 0,
      y: 160,
      status: "succeeded",
      inputs: { prompt: "打造具有企业可信度和未来科技感的 AI 品牌主视觉。" },
      outputText: "深色空间、克制霓虹光、清晰主体以及充足的标题排版区域。",
    },
    {
      id: "preview-reference",
      type: "image",
      name: "风格参考",
      x: 590,
      y: -80,
      status: "succeeded",
      inputs: { prompt: "分析光影、构图、色彩和材质。" },
      outputs: { image_url: previewReferenceImage },
      config: { model: "GPT Image 2", ratio: "16:9", resolution: "2k" },
    },
    {
      id: "preview-output",
      type: "image",
      name: "最终主视觉",
      x: 1480,
      y: 160,
      status: "succeeded",
      inputs: { prompt: "生成电影级、企业级、无水印的 AI 品牌主视觉。" },
      outputs: { image_url: previewOutputImage },
      config: { model: "GPT Image 2", ratio: "16:9", resolution: "2k" },
    },
  ],
  edges: [
    {
      id: "preview-edge-1",
      source: "preview-brief",
      target: "preview-reference",
      sourceOutput: "text",
      targetInput: "prompt",
    },
    {
      id: "preview-edge-2",
      source: "preview-reference",
      target: "preview-output",
      sourceOutput: "image",
      targetInput: "reference_image",
    },
  ],
};
const mockCanvases = new Map<string, CanvasDocument>([
  [MOCK_CANVAS_ID, guestPreviewCanvas],
]);

const draftPrefix = `hidataai.canvas.draft.v1.${frontendEnvironment.environment}.demo`;
const latestKey = `${draftPrefix}.latest`;
function readSavedCanvas(id: string): CanvasDocument | null {
  try {
    const saved = JSON.parse(
      localStorage.getItem(`${draftPrefix}.canvas.${encodeURIComponent(id)}`) ||
        "null",
    );
    return saved?.storageVersion === 2 &&
      saved.userId === 0 &&
      saved.canvasId === id &&
      Array.isArray(saved.nodes) &&
      Array.isArray(saved.edges)
      ? {
          id,
          title: saved.title,
          nodes: saved.nodes,
          edges: saved.edges,
          viewport: saved.viewport,
        }
      : null;
  } catch {
    return null;
  }
}
export function getMockCanvas(id: string): CanvasDocument {
  assertMock();
  return structuredClone(
    readStoredRevisions(id).at(-1) ||
      readSavedCanvas(id) ||
      mockCanvases.get(id) || { ...guestPreviewCanvas, id },
  );
}
export function listMockCanvases(limit: number): CanvasDocument[] {
  assertMock();
  let latest = "";
  try {
    latest = localStorage.getItem(latestKey) || "";
  } catch {
    /* In-memory demo remains usable. */
  }
  const items = [...mockCanvases.values()].filter(
    (canvas) => String(canvas.id) !== latest,
  );
  if (latest) items.unshift(getMockCanvas(latest));
  return structuredClone(items.slice(0, limit));
}
export function saveMockCanvas(payload: CanvasRequest): CanvasDocument {
  assertMock();
  const id = String(payload.id || `preview-${crypto.randomUUID()}`);
  const canvas = JSON.parse(
    JSON.stringify({ ...payload, id }),
  ) as CanvasDocument;
  const revisioned = recordRevision(id, canvas);
  Object.assign(canvas, revisioned);
  mockCanvases.set(id, canvas);
  try {
    localStorage.setItem(latestKey, id);
    if (!payload.id) localStorage.removeItem(`${draftPrefix}.canvas.new`);
  } catch {
    /* Page-level local save reports storage failures. */
  }
  return structuredClone(canvas);
}
export function runMockCanvasNode(
  payload: CanvasRequest,
  key: string,
): CanvasRunNodeResult {
  assertMock();
  const selected =
    payload.nodes?.find((node) => node.id === payload.selected_node_id) ||
    payload.nodes?.[0];
  const result: CanvasRunNodeResult = {
    status: "succeeded",
    canvas_id: String(payload.id || saveMockCanvas(payload).id),
    task_id: `preview:${key}`,
    remaining_point: 100_000,
    output_text:
      "# 本地文本演示\n\n这是无需连接 AI 服务即可编辑的示例正文。\n\n- 支持 Markdown 阅读与编辑\n- 修改只保存到本地演示草稿\n- 不提交真实生成任务",
  };
  if (
    String(selected?.title || selected?.name || "").endsWith("反推提示词演示")
  ) {
    result.output_text =
      "# 本地反推提示词演示\n\n以下为固定示例，未实际识别当前图片。\n\n## 中文提示词\n居中的产品主体，深色背景，柔和侧光勾勒材质，前景清晰，背景留白。\n\n## English Prompt\nA centered product against a dark background, soft side lighting revealing material details, a sharp foreground and ample negative space.";
  }
  if (selected?.type === "image") {
    result.output_url = previewOutputImage;
    result.image_url = previewOutputImage;
    result.outputs = {
      output: previewOutputImage,
      image_url: previewOutputImage,
    };
  }
  if (
    selected?.type === "video" &&
    (selected.config as Record<string, unknown>)?.model ===
      "video-subtitle-erase"
  ) {
    // Demo echoes the original and labels it explicitly; it does not simulate successful AI repair.
    const videos = (selected.inputs as Record<string, unknown>)?.video_urls;
    const url = String(Array.isArray(videos) ? videos[0] || "" : "");
    result.output_url = url;
    result.video_url = url;
    result.outputs = {
      output: url,
      video_url: url,
      mock: true,
      subtitle_repair_applied: false,
    };
  }
  return result;
}
