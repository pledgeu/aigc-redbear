import { mockEnabled } from "@/shared/config/runtime";
import showcasePreviewImage from "@/shared/assets/images/marketing/case_multimodal.optimized.jpg";
import showcaseReferenceImage from "@/shared/assets/images/marketing/image2_synth.optimized.jpg";
import productImage from "@/shared/assets/images/marketing/case_product.optimized.jpg";
import videoImage from "@/shared/assets/images/home/model_matrix_seedance.jpg";
import {
  copyMockProject,
  listMockProjects,
} from "@/shared/mocks/project-store";
import type { ShowcaseProject, ShowcaseReplay } from "../showcase";
function assertMock() {
  if (!mockEnabled) throw new Error("当前环境禁止作品演示数据");
}
const GUEST_PREVIEW_PUBLIC_ID = "preview-demo";
const guestPreviewProject: ShowcaseProject = {
  public_id: GUEST_PREVIEW_PUBLIC_ID,
  project_type: "canvas",
  title: "品牌主视觉创作流程",
  description: "从创意简报、参考图到最终视觉的完整只读工作流示例。",
  category: "视觉创作",
  tags: ["品牌视觉", "工作流", "访客预览"],
  cover_url: showcasePreviewImage,
  cover_media_type: "image",
  status: "published",
  is_featured: true,
  view_count: 1286,
  like_count: 326,
  favorite_count: 94,
  remix_count: 48,
  published_at: "2026-08-27T00:00:00.000Z",
  author: {
    id: 0,
    username: "Design Team",
    avatar_url: null,
  },
};

const guestPreviewReplay: ShowcaseReplay = {
  public_id: GUEST_PREVIEW_PUBLIC_ID,
  project_type: "canvas",
  snapshot_version: 1,
  snapshot_schema_version: 1,
  snapshot_payload: {
    title: "品牌主视觉创作流程",
    selected_node_id: "final-visual",
    nodes: [
      {
        id: "creative-brief",
        type: "text",
        name: "创意简报",
        x: 0,
        y: 120,
        status: "succeeded",
        inputs: {
          prompt:
            "为新一代 AI 视觉创作平台设计一套具有未来感、可信赖且适合企业传播的品牌主视觉。",
        },
        outputText:
          "以深色空间为背景，用柔和霓虹光构建科技感；主体保持清晰、克制，并保留足够的标题排版区域。",
      },
      {
        id: "reference-image",
        type: "image",
        name: "风格参考",
        x: 620,
        y: -100,
        status: "succeeded",
        inputs: {
          prompt: "分析参考图的光影、材质、构图和色彩关系。",
        },
        outputs: {
          image_url: "showcase-resource://reference-image",
        },
        config: { model: "GPT Image 2", ratio: "16:9", resolution: "2k" },
      },
      {
        id: "final-visual",
        type: "image",
        name: "最终主视觉",
        x: 1240,
        y: 120,
        status: "succeeded",
        inputs: {
          prompt:
            "生成企业级 AI 品牌主视觉，电影级光影、精致材质、深色科技空间、干净构图，不包含水印。",
        },
        outputs: {
          image_url: "showcase-resource://final-image",
        },
        config: { model: "GPT Image 2", ratio: "16:9", resolution: "2k" },
      },
    ],
    edges: [
      {
        id: "brief-to-reference",
        source: "creative-brief",
        target: "reference-image",
        sourceOutput: "text",
        targetInput: "prompt",
      },
      {
        id: "reference-to-final",
        source: "reference-image",
        target: "final-visual",
        sourceOutput: "image",
        targetInput: "reference_image",
      },
    ],
  },
  resources: [
    {
      logical_key: "reference-image",
      resource_role: "reference",
      media_type: "image",
      mime_type: "image/jpeg",
      access_url: showcaseReferenceImage,
    },
    {
      logical_key: "final-image",
      resource_role: "output",
      media_type: "image",
      mime_type: "image/jpeg",
      access_url: showcasePreviewImage,
    },
  ],
  published_at: "2026-08-27T00:00:00.000Z",
  readonly: true,
};

const samples = [
  { title: "商品主视觉设计", category: "产品设计", image: productImage },
  { title: "品牌视觉创作", category: "品牌设计", image: showcasePreviewImage },
  { title: "旅行视频创意", category: "视频创作", image: videoImage },
];
export function getMockShowcaseProject(publicId: string): ShowcaseProject {
  assertMock();
  if (publicId === GUEST_PREVIEW_PUBLIC_ID)
    return structuredClone(guestPreviewProject);
  const item = samples.find((_, index) => publicId === `home-preview-${index}`);
  if (!item) throw new Error("演示作品不存在，请从首页灵感区域选择作品");
  return {
    ...structuredClone(guestPreviewProject),
    public_id: publicId,
    title: item.title,
    category: item.category,
    cover_url: item.image,
  };
}
export function getMockShowcaseReplay(publicId: string): ShowcaseReplay {
  assertMock();
  const project = getMockShowcaseProject(publicId);
  const replay = structuredClone(guestPreviewReplay);
  replay.public_id = publicId;
  replay.snapshot_payload.title = project.title;
  const final = replay.resources.find(
    (item) => item.logical_key === "final-image",
  );
  if (final) final.access_url = project.cover_url || showcasePreviewImage;
  return replay;
}
export function remixMockShowcase(publicId: string, title?: string) {
  assertMock();
  const source = getMockShowcaseProject(publicId);
  const project = copyMockProject(
    title || `${source.title} - 同款`,
    source.cover_url || showcasePreviewImage,
  );
  return {
    request_id: `preview:${project.id}`,
    status: "succeeded" as const,
    project_type: "canvas" as const,
    target_project_key: project.id,
    target_path: "/projects",
  };
}
export function listMockShowcase(limit: number) {
  assertMock();
  const items = [
    getMockShowcaseProject("preview-demo"),
    ...samples.map((_, index) =>
      getMockShowcaseProject(`home-preview-${index}`),
    ),
  ];
  return {
    items: items.slice(0, limit),
    total: items.length,
    offset: 0,
    limit,
  };
}
export function listMockShowcaseSources() {
  assertMock();
  const items = listMockProjects().map((item) => ({
    project_type: "canvas" as const,
    source_project_key: item.id,
    title: item.title,
    preview_url: item.preview_url,
    showcase_status: "published" as const,
  }));
  return { items, total: items.length, offset: 0, limit: 100 };
}

export function listMockPublishSources(
  type: import("../showcase").ShowcaseProjectType,
  offset = 0,
) {
  assertMock();
  const items = listMockShowcaseSources().items.filter(item => item.project_type === type);
  return {
    items: items.slice(offset, offset + 20),
    total: items.length,
    offset,
    limit: 20,
  };
}
export function publishMockShowcase(input: {
  project_type: import("../showcase").ShowcaseProjectType;
  source_project_key: string;
  description?: string;
  category?: string;
  tags: string[];
  idempotency_key: string;
}): ShowcaseProject {
  assertMock();
  const key = `hidata.mock.showcase.publish.${input.idempotency_key}`;
  const cached = sessionStorage.getItem(key);
  if (cached) return JSON.parse(cached);
  const result: ShowcaseProject = {
    ...getMockShowcaseProject("preview-demo"),
    public_id: crypto.randomUUID(),
    project_type: input.project_type,
    title: "本地演示发布（待审核）",
    description: input.description,
    category: input.category,
    tags: input.tags,
    status: "pending",
    published_at: null,
  };
  sessionStorage.setItem(key, JSON.stringify(result));
  return result;
}
