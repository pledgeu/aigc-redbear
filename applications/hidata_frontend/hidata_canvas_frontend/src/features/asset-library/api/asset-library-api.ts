import { authFetch } from "@/shared/api/auth";
import { mockEnabled } from "@/shared/config/runtime";
import {
  normalizeLibraryAsset,
  type LibraryAsset,
  type AssetFolder,
  type AssetAction,
} from "../model/asset-library";
export type {
  LibraryAsset,
  AssetFolder,
  AssetAction,
} from "../model/asset-library";
const unsupported = () => {
  throw new Error("当前服务尚未开放文件夹、收藏和回收站管理");
};
export const assetLibraryApi = {
  managementEnabled: mockEnabled,
  async list(
    query: URLSearchParams,
    signal: AbortSignal,
  ): Promise<{ records: LibraryAsset[]; total: number }> {
    signal.throwIfAborted();
    if (mockEnabled)
      return (await import("../mocks/asset-library-mock")).listMockAssets(
        query,
      );
    const params = new URLSearchParams({
      kind: query.get("kind") || "all",
      page: query.get("page") || "1",
      page_size: query.get("page_size") || "48",
    });
    const response = await authFetch(`/api/assets/library?${params}`, {
      signal,
    });
    const data = await response.json().catch(() => null);
    if (!response.ok || data?.code !== 200)
      throw new Error(data?.message || "资产加载失败，请重试");
    if (
      !Array.isArray(data.data?.records) ||
      !Number.isInteger(data.data.total) ||
      data.data.total < 0
    )
      throw new Error("资产服务返回格式不正确");
    const records = data.data.records
      .map(normalizeLibraryAsset)
      .filter((v: LibraryAsset | null): v is LibraryAsset => v !== null);
    return { records, total: data.data.total };
  },
  async folders(): Promise<{ folders: AssetFolder[] }> {
    return mockEnabled
      ? (await import("../mocks/asset-library-mock")).mockAssetFolders()
      : { folders: [] };
  },
  async createFolder(name: string): Promise<AssetFolder> {
    if (!mockEnabled) return unsupported();
    return (await import("../mocks/asset-library-mock")).createMockFolder(name);
  },
  async update(
    ids: number[],
    action: AssetAction,
    extra: { name?: string; folder_id?: string } = {},
  ): Promise<{ updated: number }> {
    if (!mockEnabled) return unsupported();
    return (await import("../mocks/asset-library-mock")).updateMockAssets(
      ids,
      action,
      extra,
    );
  },
};
