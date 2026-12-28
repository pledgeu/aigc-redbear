import type {
  CanvasNode,
  CanvasNodeType,
} from "../../../entities/canvas/model/types";
import {
  cloneDirector,
  directorAspect,
  directorRatios,
  directorPrompt,
  type DirectorScene,
} from "./director-studio";
import { buildImageReferenceInputs } from "./image-references";

export function createDirectorController(io: {
  nodes: () => CanvasNode[];
  createNode: (
    type: CanvasNodeType,
    x: number,
    y: number,
    extra: Partial<CanvasNode>,
  ) => CanvasNode;
  active: () => boolean;
  upload: (file: File) => Promise<{ url: string }>;
  save: () => void;
  flush: () => Promise<void>;
  center: () => { x: number; y: number };
  select: (id: string) => void;
}) {
  const source = () =>
    io
      .nodes()
      .find(
        (node) =>
          node.data?.directorStudio?.version === 1 &&
          node.data?.directorStudioSource === true,
      );
  function save(scene: DirectorScene) {
    if (!io.active())
      throw new Error("当前画布不可编辑，请返回可编辑画布后重试");
    let node = source();
    if (!node) {
      node = io.createNode("text", 0, 0, {
        id: `director-${crypto.randomUUID()}`,
        name: scene.title,
        data: { hiddenFromCanvas: true, directorStudioSource: true },
        inputs: {},
        outputs: {},
      });
      io.nodes().push(node);
    }
    node.name = scene.title || "3D 导演台";
    node.data = { ...node.data, directorStudio: cloneDirector(scene) };
    io.save();
    return node;
  }
  async function publish(
    file: File,
    scene: DirectorScene,
    prepareGeneration: boolean,
  ) {
    const video = file.type === "video/webm" || file.type === "video/mp4";
    if (video && prepareGeneration)
      throw new Error("预演视频不能作为图片构图参考");
    const owner = save(scene),
      uploaded = await io.upload(file);
    if (!io.active() || !io.nodes().some((node) => node.id === owner.id))
      throw new Error("画布已切换，媒体已上传到素材库，请返回原画布使用");
    const point = io.center(),
      prompt = directorPrompt(scene);
    const reference = io.createNode(
      video ? "video" : "image",
      point.x,
      point.y,
      {
        name: `${scene.title || "导演台"} · ${video ? "动画预演" : "构图参考"}`,
        status: "succeeded",
        outputUrl: uploaded.url,
        outputs: video
          ? { video_url: uploaded.url, output: uploaded.url }
          : { image_url: uploaded.url, output: uploaded.url },
        inputs: {},
        data: {
          src: uploaded.url,
          directorSceneSnapshot: cloneDirector(scene),
          generatedFromDirector: owner.id,
          fileName: file.name,
          ...(video
            ? { mediaType: "video", duration: scene.animation.duration }
            : {}),
        },
      },
    );
    io.nodes().push(reference);
    let result = reference;
    if (prepareGeneration) {
      const refs = [
        uploaded.url,
        ...new Set(
          scene.objects
            .filter((item) => item.visible && item.referenceUrl)
            .map((item) => item.referenceUrl),
        ),
      ];
      result = io.createNode("image", point.x + 420, point.y, {
        name: `${scene.title || "导演台"} · 构图创作`,
        inputs: buildImageReferenceInputs({ prompt }, refs),
        config: {
          model: "Image2",
          ratio:
            scene.ratio === "auto"
              ? directorRatios
                  .filter((item) => !["auto", "2.35:1"].includes(item.id))
                  .sort(
                    (a, b) =>
                      Math.abs(directorAspect(a.id) - scene.autoAspect) -
                      Math.abs(directorAspect(b.id) - scene.autoAspect),
                  )[0]!.id
              : scene.ratio === "2.35:1"
                ? "21:9"
                : scene.ratio,
          resolution: "2k",
        },
        data: {
          promptDraft: prompt,
          directorSceneSnapshot: cloneDirector(scene),
          generatedFromDirector: owner.id,
          manualReferenceAssets: refs.map((url, index) => ({
            id: `director-ref-${index}`,
            kind: "image",
            url,
            name:
              index === 0
                ? "3D 构图参考"
                : scene.objects.find((item) => item.referenceUrl === url)
                    ?.name || "角色身份参考",
          })),
        },
      });
      io.nodes().push(result);
    }
    io.select(result.id);
    io.save();
    await io.flush();
  }
  return { source, save, publish };
}
