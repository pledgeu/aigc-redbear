import type { CanvasNode } from "../../../entities/canvas/model/types";
import { cloneCharacter, type CharacterVersion } from "./character-studio";
import { getNodeOutputUrl } from "./media-presentation";

/** Generation nodes remain durable task/version records, not separate characters. */
export function characterLibraryRecords(nodes: CanvasNode[]): CanvasNode[] {
  const records = new Map<string, CanvasNode>();
  for (const node of nodes) {
    const record = node.data?.characterStudio;
    if (node.type !== "image" || !record?.draft?.id) continue;
    const previous = records.get(record.draft.id);
    if (
      !previous ||
      record.updatedAt >= (previous.data?.characterStudio?.updatedAt || "")
    )
      records.set(record.draft.id, node);
  }
  return [...records.values()];
}

export function characterVersions(
  nodes: CanvasNode[],
  id: string,
): CharacterVersion[] {
  return nodes.flatMap((node) => {
    const record = node.data?.characterStudio;
    const url = getNodeOutputUrl(node);
    if (
      node.type !== "image" ||
      record?.draft?.id !== id ||
      node.status !== "succeeded" ||
      !url
    )
      return [];
    const draft = cloneCharacter(record.draft);
    draft.originalSourceUrl ||= draft.sourceUrl || url;
    draft.sourceUrl = url;
    draft.sourceNodeId = node.id;
    draft.values = {};
    draft.selections = {};
    draft.detail = "";
    draft.referenceUrl = "";
    delete draft.adjustmentPreviewUrl;
    return [{ nodeId: node.id, url, draft, saved: record.saved }];
  });
}
