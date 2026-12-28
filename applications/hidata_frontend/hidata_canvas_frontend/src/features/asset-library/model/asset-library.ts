export type LibraryAsset = {
  id: number;
  kind: "image" | "video" | "audio";
  name: string;
  url: string;
  thumbnail_url: string;
  source: "upload" | "generated";
  folder_id: string;
  favorite: boolean;
  archived?: boolean;
  size?: number;
  duration?: number;
  width?: number;
  height?: number;
  created_at?: string;
};
export type AssetFolder = { id: string; name: string };
export type AssetAction =
  "rename" | "move" | "favorite" | "unfavorite" | "archive" | "restore";
export function normalizeLibraryAsset(value: unknown): LibraryAsset | null {
  if (!value || typeof value !== "object") return null;
  const v = value as Record<string, unknown>;
  if (
    !Number.isInteger(v.id) ||
    Number(v.id) < 1 ||
    !["image", "video", "audio"].includes(String(v.kind)) ||
    typeof v.url !== "string" ||
    !v.url.trim() ||
    !/^(?:https?:\/\/|blob:|\/(?!\/))/i.test(v.url.trim())
  )
    return null;
  return {
    ...v,
    id: Number(v.id),
    kind: v.kind,
    name: typeof v.name === "string" ? v.name : "未命名素材",
    url: v.url,
    thumbnail_url:
      typeof v.thumbnail_url === "string" ? v.thumbnail_url : v.url,
    source: v.source === "generated" ? "generated" : "upload",
    folder_id: typeof v.folder_id === "string" ? v.folder_id : "",
    favorite: v.favorite === true,
  } as LibraryAsset;
}
