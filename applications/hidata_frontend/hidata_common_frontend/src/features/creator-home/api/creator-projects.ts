import { mockEnabled } from "@/shared/config/runtime";
import { canvasApi } from "@/features/canvas-integration/api/canvas-api";
import { listMockProjects } from "@/shared/mocks/project-store";
export const creatorProjects = {
  list: async (limit: number) =>
    mockEnabled
      ? listMockProjects().slice(0, limit)
      : canvasApi.listCanvases(limit),
  prefetch: (id: string) => {
    if (!mockEnabled) canvasApi.prefetchCanvas(id);
  },
};
