import { mockEnabled } from "@/shared/config/runtime";
import { canvasApi } from "@/features/canvas-integration/api/canvas-api";
import { normalizeProjects, type ProjectSummary } from "../model/project-list";
export const PROJECT_PAGE_SIZE = 100;
export async function listProjects() {
  const rows = mockEnabled
    ? (await import("@/shared/mocks/project-store")).listMockProjects()
    : await canvasApi.listCanvases(PROJECT_PAGE_SIZE);
  return normalizeProjects(rows);
}
export function prefetchProject(id: string) {
  if (!mockEnabled) canvasApi.prefetchCanvas(id);
}
export async function deleteProject(project: ProjectSummary) {
  if (mockEnabled) {
    (await import("@/shared/mocks/project-store")).deleteMockProject(
      String(project.id),
    );
    return;
  }
  const revision =
    project.revision ??
    (await canvasApi.getCanvas(String(project.id))).revision;
  if (!Number.isInteger(revision) || Number(revision) < 1)
    throw new Error("无法确认项目版本，请刷新列表后再删除");
  await canvasApi.deleteCanvas(String(project.id), Number(revision));
}
