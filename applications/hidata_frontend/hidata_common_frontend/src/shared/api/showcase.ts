import { authFetch } from "./auth";
import { mockEnabled } from "@/shared/config/runtime";

import {
  isShowcaseProject,
  requireShowcaseProject,
  type ShowcaseProjectType,
} from "@hidata/frontend-sdk/showcase";

export type { ShowcaseProjectType };

export type ShowcaseAuthor = {
  id: number;
  username?: string | null;
  avatar_url?: string | null;
};

export type ShowcaseProject = {
  public_id: string;
  project_type: ShowcaseProjectType;
  title: string;
  share_scope?: string;
  destination?: string;
  library_name?: string | null;
  description?: string | null;
  category?: string | null;
  tags: string[];
  cover_url?: string | null;
  cover_media_type?: string | null;
  status: "pending" | "published" | "rejected" | "offline";
  is_featured: boolean;
  view_count: number;
  like_count: number;
  favorite_count: number;
  remix_count: number;
  published_at?: string | null;
  author: ShowcaseAuthor;
};

export type ShowcaseSourceProject = {
  project_type: ShowcaseProjectType;
  source_project_key: string;
  title: string;
  preview_url?: string | null;
  preview_media_type?: string | null;
  updated_at?: string | null;
  showcase_public_id?: string | null;
  showcase_status?: ShowcaseProject["status"] | null;
};

export type ShowcaseReplayResource = {
  logical_key: string;
  resource_role: string;
  media_type?: string | null;
  mime_type?: string | null;
  access_url: string;
};

export type ShowcaseReplay = {
  public_id: string;
  project_type: ShowcaseProjectType;
  snapshot_version: number;
  snapshot_schema_version: number;
  snapshot_payload: Record<string, any>;
  resources: ShowcaseReplayResource[];
  published_at: string;
  readonly: true;
};

type ApiEnvelope<T> = {
  code?: number;
  success?: boolean;
  message?: string;
  detail?: string;
  data?: T;
};

type ProjectRecord = { project_type: ShowcaseProjectType };
const request = async <T extends ProjectRecord | { items: ProjectRecord[] }>(
  path: string,
  init: RequestInit = {},
): Promise<T> => {
  const response = await authFetch(path, init);
  const payload = (await response.json().catch(() => ({}))) as ApiEnvelope<T>;
  if (response.ok && payload.code === 200 && payload.data != null) {
    const data = payload.data;
    if ("items" in data) {
      return { ...data, items: data.items.filter(isShowcaseProject) };
    }
    requireShowcaseProject(data);
    return data;
  }
  throw new Error(
    payload.message || payload.detail || "作品广场服务暂时不可用",
  );
};

const idempotencyKey = (scope: string) => `${scope}:${crypto.randomUUID()}`;

const getReplay = (publicId: string): Promise<ShowcaseReplay> => {
  const key = String(publicId || "").trim();
  if (mockEnabled)
    return import("./mocks/showcase-mock").then((mock) => mock.getMockShowcaseReplay(key));
  // Audience/offline changes must be checked again whenever a snapshot is opened.
  return request<ShowcaseReplay>(`/api/showcase/projects/${encodeURIComponent(key)}/replay`);
};

export const hydrateShowcaseSnapshot = (
  replay: ShowcaseReplay,
): Record<string, any> => {
  const resourceUrls = new Map(
    replay.resources.map((item) => [item.logical_key, item.access_url]),
  );
  const visit = (value: any): any => {
    if (typeof value === "string" && value.startsWith("showcase-resource://")) {
      return resourceUrls.get(value.slice("showcase-resource://".length)) || "";
    }
    if (Array.isArray(value)) return value.map(visit);
    if (value && typeof value === "object") {
      return Object.fromEntries(
        Object.entries(value).map(([key, item]) => [key, visit(item)]),
      );
    }
    return value;
  };
  return visit(replay.snapshot_payload);
};

export const showcaseApi = {
  listProjects: (limit = 20) =>
    mockEnabled
      ? import("./mocks/showcase-mock").then((mock) =>
          mock.listMockShowcase(limit),
        )
      : request<{
          items: ShowcaseProject[];
          total: number;
          offset: number;
          limit: number;
        }>(
          `/api/showcase/projects?project_type=canvas&offset=0&limit=${limit}`,
        ),

  listSources: (type: ShowcaseProjectType, offset = 0) =>
    mockEnabled
      ? import("./mocks/showcase-mock").then((mock) =>
          mock.listMockPublishSources(type, offset),
        )
      : request<{
          items: ShowcaseSourceProject[];
          total: number;
          offset: number;
          limit: number;
        }>(
          `/api/showcase/source-projects?project_type=${type}&offset=${offset}&limit=20`,
        ),
  publish: (input: {
    project_type: ShowcaseProjectType;
    source_project_key: string;
    category?: string;
    description?: string;
    tags: string[];
    idempotency_key: string;
  }) =>
    mockEnabled
      ? import("./mocks/showcase-mock").then((mock) =>
          mock.publishMockShowcase(input),
        )
      : request<ShowcaseProject>("/api/showcase/projects", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(input),
        }),

  listCanvasSources: () =>
    mockEnabled
      ? import("./mocks/showcase-mock").then((mock) =>
          mock.listMockShowcaseSources(),
        )
      : request<{
          items: ShowcaseSourceProject[];
          total: number;
          offset: number;
          limit: number;
        }>(
          "/api/showcase/source-projects?project_type=canvas&offset=0&limit=100",
        ),

  getHomeTemplate: (templateKey: string) =>
    mockEnabled
      ? import("./mocks/showcase-mock").then((mock) =>
          mock.getMockShowcaseProject("preview-demo"),
        )
      : request<ShowcaseProject>(
          `/api/showcase/home-templates/${encodeURIComponent(templateKey)}`,
        ),

  publishCanvas: (
    sourceProjectKey: string,
    options: { category?: string; description?: string } = {},
  ) =>
    mockEnabled
      ? import("./mocks/showcase-mock").then((mock) =>
          mock.getMockShowcaseProject("preview-demo"),
        )
      : request<ShowcaseProject>("/api/showcase/projects", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            project_type: "canvas",
            source_project_key: sourceProjectKey,
            category: options.category || "视频创作",
            description: options.description || null,
            tags: ["画布作品", "视频"],
            idempotency_key: idempotencyKey(`publish:${sourceProjectKey}`),
          }),
        }),

  getProject: (publicId: string) =>
    mockEnabled
      ? import("./mocks/showcase-mock").then((mock) =>
          mock.getMockShowcaseProject(publicId),
        )
      : request<ShowcaseProject>(
          `/api/showcase/projects/${encodeURIComponent(publicId)}`,
        ),

  // Recheck the current audience and publication state on every open.
  getReplay,

  remix: (publicId: string, title?: string, requestKey?: string) =>
    mockEnabled
      ? import("./mocks/showcase-mock").then((mock) =>
          mock.remixMockShowcase(publicId, title),
        )
      : request<{
          request_id: string;
          status: "pending" | "processing" | "succeeded" | "failed";
          project_type: ShowcaseProjectType;
          target_project_key?: string | null;
          target_path?: string | null;
        }>(`/api/showcase/projects/${encodeURIComponent(publicId)}/remix`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: title?.trim() || undefined,
            idempotency_key: requestKey || idempotencyKey(`remix:${publicId}`),
          }),
        }),
};
