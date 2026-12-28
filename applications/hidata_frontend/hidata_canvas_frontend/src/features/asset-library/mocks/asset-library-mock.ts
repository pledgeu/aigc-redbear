import demoVideo from "@/shared/assets/videos/asset-demo.mp4";
import { mockEnabled } from "@/shared/config/runtime";
import brand from "@/shared/assets/images/marketing/case_multimodal.optimized.jpg";
import product from "@/shared/assets/images/marketing/image2_synth.optimized.jpg";
import productImage from "@/shared/assets/images/marketing/case_product.optimized.jpg";
import type {
  LibraryAsset,
  AssetFolder,
  AssetAction,
} from "../model/asset-library";
import type { CanvasMediaUpload } from "@/entities/canvas/model/types";
function assertMock() {
  if (!mockEnabled) throw new Error("当前环境禁止资产演示数据");
}
const folders: AssetFolder[] = [
  { id: "products", name: "产品素材" },
  { id: "brand", name: "品牌视觉" },
];
const records: LibraryAsset[] = [
  {
    id: 1,
    name: "品牌主视觉.jpg",
    url: brand,
    folder_id: "brand",
    source: "generated",
    favorite: true,
  },
  {
    id: 2,
    name: "产品参考图.jpg",
    url: product,
    folder_id: "products",
    source: "upload",
    favorite: false,
  },
  {
    id: 3,
    name: "商品图.jpg",
    url: productImage,
    folder_id: "",
    source: "upload",
    favorite: false,
  },
].map(
  (r, i) =>
    ({
      ...r,
      kind: "image",
      thumbnail_url: r.url,
      size: 128000,
      created_at: new Date(Date.UTC(2026, 9, 14, 6, i)).toISOString(),
    }) as LibraryAsset,
);
let mediaReady = false;
function ensureMediaFixtures() {
  if (mediaReady) return;
  mediaReady = true;
  const size = 8000,
    buffer = new ArrayBuffer(44 + size * 2),
    view = new DataView(buffer);
  const text = (offset: number, value: string) =>
    [...value].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + size * 2, true);
  text(8, "WAVE");
  text(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 8000, true);
  view.setUint32(28, 16000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, size * 2, true);
  for (let i = 0; i < size; i++)
    view.setInt16(
      44 + i * 2,
      Math.sin((i * 2 * Math.PI * 440) / 8000) *
        3000 *
        Math.sin((Math.PI * i) / size),
      true,
    );
  records.push(
    {
      id: 4,
      kind: "video",
      name: "视频素材演示.mp4",
      url: demoVideo,
      thumbnail_url: brand,
      source: "generated",
      folder_id: "brand",
      favorite: false,
      created_at: "2026-10-14T06:00:00Z",
    },
    {
      id: 5,
      kind: "audio",
      name: "本地演示提示音.wav",
      url: URL.createObjectURL(new Blob([buffer], { type: "audio/wav" })),
      thumbnail_url: "",
      source: "upload",
      folder_id: "",
      favorite: false,
      size: buffer.byteLength,
      duration: 1,
      created_at: "2026-10-14T06:00:00Z",
    },
  );
}
let nextId = 100;
export function listMockAssets(query: URLSearchParams) {
  assertMock();
  ensureMediaFixtures();
  const key = (query.get("keyword") || "").trim().toLocaleLowerCase(),
    kind = query.get("kind") || "all",
    source = query.get("source") || "all";
  const filtered = records.filter(
    (r) =>
      !!r.archived === (query.get("archived") === "true") &&
      (kind === "all" || r.kind === kind) &&
      (source === "all" || r.source === source) &&
      r.name.toLocaleLowerCase().includes(key) &&
      (!query.has("folder_id") || r.folder_id === query.get("folder_id")) &&
      (query.get("favorite") !== "true" || r.favorite),
  );
  filtered.sort((a, b) =>
    query.get("sort") === "name"
      ? a.name.localeCompare(b.name, "zh-CN")
      : (query.get("sort") === "oldest" ? 1 : -1) *
        (Date.parse(a.created_at || "") - Date.parse(b.created_at || "")),
  );
  const page = Math.max(1, Number(query.get("page")) || 1),
    size = Math.min(100, Math.max(1, Number(query.get("page_size")) || 48));
  return {
    records: structuredClone(filtered.slice((page - 1) * size, page * size)),
    total: filtered.length,
  };
}
export function mockAssetFolders() {
  assertMock();
  return { folders: structuredClone(folders) };
}
export function createMockFolder(name: string) {
  assertMock();
  const value = name.trim();
  if (!value || value.length > 80) throw new Error("请输入 1–80 字的名称");
  const folder = { id: crypto.randomUUID(), name: value };
  folders.push(folder);
  return structuredClone(folder);
}
export function updateMockAssets(
  ids: number[],
  action: AssetAction,
  extra: { name?: string; folder_id?: string },
) {
  assertMock();
  if (
    action === "rename" &&
    (!extra.name?.trim() || extra.name.trim().length > 200)
  )
    throw new Error("请输入 1–200 字的名称");
  if (
    action === "move" &&
    extra.folder_id &&
    !folders.some((f) => f.id === extra.folder_id)
  )
    throw new Error("目标文件夹不存在");
  const matches = records.filter((r) => ids.includes(r.id));
  for (const r of matches) {
    if (action === "rename") r.name = extra.name!.trim();
    if (action === "move") r.folder_id = extra.folder_id || "";
    if (action === "favorite" || action === "unfavorite")
      r.favorite = action === "favorite";
    if (action === "archive" || action === "restore")
      r.archived = action === "archive";
  }
  return { updated: matches.length };
}
export function uploadMockAsset(file: File, folderId = ""): CanvasMediaUpload {
  assertMock();
  const id = nextId++,
    url = URL.createObjectURL(file),
    kind = file.type.startsWith("video/")
      ? "video"
      : file.type.startsWith("audio/")
        ? "audio"
        : "image";
  records.unshift({
    id,
    kind,
    name: file.name,
    url,
    thumbnail_url: kind === "image" ? url : "",
    source: "upload",
    folder_id: folderId,
    favorite: false,
    size: file.size,
    created_at: new Date().toISOString(),
  });
  return {
    url,
    key: `preview/${id}/${file.name}`,
    file_id: id,
    media_type: kind,
    content_type: file.type,
    filename: file.name,
    size: file.size,
  };
}
