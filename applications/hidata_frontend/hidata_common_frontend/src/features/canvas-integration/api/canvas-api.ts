import type { CanvasDocument, CanvasMediaUpload } from "@/entities/canvas/model/types";
import { authFetch } from "@/shared/api/auth";

type ApiEnvelope<T> = {
  code?: number;
  message?: string;
  detail?: string;
  data?: T;
};

const CANVAS_PREFETCH_TTL_MS = 30_000;
const canvasRequests = new Map<
  string,
  { expiresAt: number; request: Promise<CanvasDocument> }
>();

export class CanvasApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "CanvasApiError";
    this.status = status;
  }
}

const request = async <T>(path: string, init: RequestInit = {}): Promise<T> => {
  const response = await authFetch(path, init);
  const payload = (await response.json().catch(() => ({}))) as ApiEnvelope<T>;
  if (
    !response.ok ||
    (payload.code !== undefined && payload.code !== 200) ||
    payload.data === undefined
  ) {
    throw new CanvasApiError(
      payload.message ||
        payload.detail ||
        `Canvas 请求失败（${response.status}）`,
      response.status,
    );
  }
  return payload.data;
};

const cachedCanvasRequest = (canvasId: string) => {
  const id = String(canvasId || "").trim();
  const cached = canvasRequests.get(id);
  if (cached && cached.expiresAt > Date.now()) return cached.request;

  const requestPromise = request<CanvasDocument>(
    `/api/canvas/${encodeURIComponent(id)}`,
  );
  canvasRequests.set(id, {
    expiresAt: Date.now() + CANVAS_PREFETCH_TTL_MS,
    request: requestPromise,
  });
  void requestPromise.catch(() => {
    if (canvasRequests.get(id)?.request === requestPromise) {
      canvasRequests.delete(id);
    }
  });
  return requestPromise;
};

const revisions = new Map<string, number>();
export const canvasApi = {
  async saveCanvas(payload: Record<string, unknown>): Promise<CanvasDocument> {
    const id = String(payload.id || "");
    const body = { ...payload, ...(id && revisions.has(id) ? { revision: revisions.get(id) } : {}) };
    const saved = await request<CanvasDocument>("/api/canvas", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (saved.id != null && saved.revision) revisions.set(String(saved.id), saved.revision);
    return saved;
  },
  async uploadMedia(file: File, context: { canvasId: string; nodeId: string; nodeType: string }): Promise<CanvasMediaUpload> {
    const form = new FormData();
    form.set("file", file); form.set("task_type", "canvas_upload");
    form.set("canvas_id", context.canvasId); form.set("node_id", context.nodeId); form.set("node_type", context.nodeType);
    return request<CanvasMediaUpload>("/api/upload/reference", {method:"POST",body:form});
  },
  getCanvas: (canvasId: string) => cachedCanvasRequest(canvasId),

  prefetchCanvas: (canvasId: string) => {
    void cachedCanvasRequest(canvasId).catch(() => undefined);
  },

  listCanvases: (limit = 20) =>
    request<CanvasDocument[]>(
      `/api/canvas?limit=${Math.min(100, Math.max(1, limit))}`,
    ),

  deleteCanvas: (canvasId: string, revision: number) =>
    request<CanvasDocument>(
      `/api/canvas/${encodeURIComponent(canvasId)}?revision=${Math.max(1, revision)}`,
      { method: "DELETE" },
    ),
};
