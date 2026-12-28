export type ProjectSummary = {
  id: string | number;
  revision?: number;
  title?: string;
  create_time?: string;
  update_time?: string;
  preview_url?: string;
  preview_type?: "image" | "video" | "audio" | "music";
};
function isProject(value: unknown): value is ProjectSummary {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  return (
    ((typeof item.id === "string" && !!item.id.trim()) ||
      (typeof item.id === "number" && Number.isFinite(item.id))) &&
    (item.revision === undefined ||
      (typeof item.revision === "number" &&
        Number.isInteger(item.revision) &&
        item.revision > 0)) &&
    ["title", "create_time", "update_time", "preview_url"].every(
      (key) => item[key] === undefined || typeof item[key] === "string",
    ) &&
    (item.preview_type === undefined ||
      ["image", "video", "audio", "music"].includes(String(item.preview_type)))
  );
}
export function normalizeProjects(value: unknown): ProjectSummary[] {
  if (!Array.isArray(value) || !value.every(isProject))
    throw new Error("项目列表返回格式不正确，请稍后重试");
  const items = new Map<string, ProjectSummary>();
  for (const item of value) items.set(String(item.id), item);
  const time = (item: ProjectSummary) =>
    Date.parse(item.update_time || item.create_time || "") || 0;
  return [...items.values()].sort((a, b) => time(b) - time(a));
}
export function readProjectCache(
  raw: string | null,
  maxAge: number,
  now = Date.now(),
  field: "projects" | "recentTasks" = "projects",
): ProjectSummary[] {
  try {
    const cache = JSON.parse(raw || "null");
    if (
      !cache ||
      typeof cache.cachedAt !== "number" ||
      !Number.isFinite(cache.cachedAt) ||
      cache.cachedAt <= 0 ||
      cache.cachedAt > now ||
      now - cache.cachedAt > maxAge
    )
      return [];
    return normalizeProjects(cache[field]);
  } catch {
    return [];
  }
}
