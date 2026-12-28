export type ShowcaseProjectType = "canvas";

type Project = { project_type: unknown };

// Older servers can return project types this client can no longer open.
export function isShowcaseProject(project: Project | null | undefined) {
  return project?.project_type === "canvas";
}

export function requireShowcaseProject<T extends Project>(project: T): T {
  if (!isShowcaseProject(project)) throw new Error("作品不存在或已下架");
  return project;
}
