import { getCachedUser } from "@/shared/api/auth";
import { frontendEnvironment, mockEnabled } from "@/shared/config/runtime";
import { getMockCanvas, saveMockCanvas } from "./canvas-mock";
import type { CanvasDocument } from "@/entities/canvas/model/types";
const historyKey = (id: string) =>
  `hidata:canvas-history:${frontendEnvironment.environment}:${getCachedUser()?.id || 0}:${id}`;
export const readStoredRevisions = (id: string): CanvasDocument[] => {
  if (!mockEnabled) throw new Error("当前环境禁止模拟历史");
  const key = historyKey(id);
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (Array.isArray(saved) && saved.length) return saved;
  } catch {}
  return [];
};
const store = (id: string): CanvasDocument[] => {
  const saved = readStoredRevisions(id);
  return saved.length ? saved : [{ ...getMockCanvas(id), revision: 1 }];
};
export const recordRevision = (id: string, canvas: CanvasDocument) => {
  const rows = store(id);
  const next = {
    ...structuredClone(canvas),
    revision: Number((rows.at(-1) as any)?.revision || 0) + 1,
  };
  rows.push(next);
  localStorage.setItem(historyKey(id), JSON.stringify(rows.slice(-50)));
  return next;
};
export const listRevisions = (id: string, before?: number) => {
  const rows = store(id);
  return {
    head_revision: Number((rows.at(-1) as any).revision),
    items: [...rows]
      .reverse()
      .filter((r: any) => !before || r.revision < before)
      .map((r: any) => ({
        revision: r.revision,
        title: r.title || "画布",
        created_at: new Date().toISOString(),
        source_type: "manual",
        node_count: r.nodes?.length || 0,
      })),
    next_before: null,
  };
};
export const getRevision = (id: string, revision: number) => {
  const document = store(id).find((r: any) => r.revision === revision);
  if (!document) throw new Error("版本不存在");
  return {
    head_revision: listRevisions(id).head_revision,
    revision,
    document: structuredClone(document),
  };
};
const restores = new Map<string, CanvasDocument>();
export const restoreRevision = (
  id: string,
  revision: number,
  head: number,
  key: string,
) => {
  if (restores.has(`${id}:${key}`)) return restores.get(`${id}:${key}`)!;
  if (listRevisions(id).head_revision !== head)
    throw new Error("画布已更新，请重新打开历史");
  const canvas = saveMockCanvas({
    ...getRevision(id, revision).document,
    id,
  } as any);
  restores.set(`${id}:${key}`, canvas);
  return canvas;
};
