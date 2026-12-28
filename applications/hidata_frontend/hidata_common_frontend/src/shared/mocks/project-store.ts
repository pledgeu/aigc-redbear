import { mockEnabled } from "@/shared/config/runtime";
import productImage from "@/shared/assets/images/marketing/case_product.optimized.jpg";
import brandImage from "@/shared/assets/images/marketing/case_multimodal.optimized.jpg";
import videoImage from "@/shared/assets/images/home/model_matrix_seedance.jpg";
function assertMock() {
  if (!mockEnabled) throw new Error("当前环境禁止项目演示数据");
}
const projects = [
  { id: "preview-demo", title: "商品主视觉设计", preview_url: productImage },
  { id: "preview-1", title: "品牌视觉创作", preview_url: brandImage },
  { id: "preview-2", title: "旅行视频创意", preview_url: videoImage },
].map((item, index) => ({
  ...item,
  revision: 1,
  nodes: [] as Record<string, unknown>[],
  edges: [] as Record<string, unknown>[],
  node_count: 3,
  preview_type: "image" as const,
  update_time: new Date(Date.UTC(2026, 9, 12, 6, index)).toISOString(),
}));
export function listMockProjects() {
  assertMock();
  return structuredClone(projects);
}
export function deleteMockProject(id: string) {
  assertMock();
  const index = projects.findIndex((item) => item.id === id);
  if (index >= 0) projects.splice(index, 1);
}
export function copyMockProject(title: string, previewUrl: string) {
  assertMock();
  const project = {
    id: `preview-copy-${crypto.randomUUID()}`,
    title,
    preview_url: previewUrl,
    revision: 1,
    nodes: [] as Record<string, unknown>[],
    edges: [] as Record<string, unknown>[],
    node_count: 3,
    preview_type: "image" as const,
    update_time: new Date().toISOString(),
  };
  projects.unshift(project);
  return structuredClone(project);
}
