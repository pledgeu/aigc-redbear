import type {
  CanvasNode,
  CanvasNodeType,
} from "../../../entities/canvas/model/types";
import {
  characterPrompt,
  characterImageConfig,
  characterReferences,
  cloneCharacter,
  type CharacterDraft,
  type CharacterRecord,
  type CharacterVersion,
} from "./character-studio";
import { buildImageReferenceInputs } from "./image-references";
import { getNodeOutputUrl } from "./media-presentation";

import { characterSheetPrompt } from "./character-sheet";

type StudioIO = {
  nodes: () => CanvasNode[];
  createNode: (
    type: CanvasNodeType,
    x: number,
    y: number,
    extra: Partial<CanvasNode>,
  ) => CanvasNode;
  generate: (id: string) => Promise<void>;
  save: () => void;
  flush: () => Promise<void>;
  active: () => boolean;
  scope: () => string;
  center: () => { x: number; y: number };
  select: (id: string) => void;
  cost: (node: CanvasNode) => number;
};
export function createCharacterStudioController(io: StudioIO) {
  const record = (draft: CharacterDraft, saved = false): CharacterRecord => ({
    version: 1,
    draft: cloneCharacter(draft),
    saved,
    updatedAt: new Date().toISOString(),
  });
  function build(draft: CharacterDraft, audio = false) {
    const prompt = audio ? draft.voice.text.trim() : characterPrompt(draft);
    const refs = characterReferences(draft);
    return io.createNode(audio ? "music" : "image", 0, 0, {
      id: `character-${crypto.randomUUID()}`,
      name: `${draft.name}${audio ? " · 角色音色" : " · 角色造型"}`,
      inputs: audio ? { prompt } : buildImageReferenceInputs({ prompt }, refs),
      config: audio
        ? {
            model: draft.voice.model,
            speaker: draft.voice.speaker,
            text: draft.voice.text,
            speed: draft.voice.speed,
            pitch: draft.voice.pitch,
            volume: draft.voice.volume,
            speechMode: "audio_generation",
          }
        : characterImageConfig(draft),
      data: {
        hiddenFromCanvas: true,
        characterStudio: record(draft),
        characterStudioKind: audio ? "voice" : "portrait",
        characterGenerationPreset: audio
          ? undefined
          : draft.model.startsWith("nano-banana")
            ? "character-portrait"
            : "image2-low-2k",
        promptDraft: prompt,
        manualReferenceAssets: refs.map((url, index) => ({
          id: `character-ref-${index}`,
          kind: "image",
          url,
          name:
            url === draft.sourceUrl
              ? "角色身份参考"
              : url === draft.adjustmentPreviewUrl
                ? "局部调整目标"
                : "造型参考",
        })),
      },
    });
  }
  const quote = (draft: CharacterDraft, audio = false) =>
    io.cost(build(draft, audio));
  async function generate(
    draft: CharacterDraft,
    audio = false,
  ): Promise<CharacterVersion> {
    if (!io.active()) throw new Error("当前画布不可编辑");
    if (!(audio ? draft.voice.model : draft.model))
      throw new Error("请先选择可用的生成模型");
    if (audio && !draft.voice.speaker.trim())
      throw new Error("请选择与角色匹配的音色");
    if (audio && !draft.voice.text.trim()) throw new Error("请输入试听文本");
    if (!audio && !draft.sourceUrl && !draft.description.trim())
      throw new Error("请上传角色图片或填写角色描述");
    if (
      io
        .nodes()
        .some(
          (node) =>
            node.data?.characterStudio?.draft?.id === draft.id &&
            ["running", "uploading"].includes(node.status),
        )
    )
      throw new Error("这个角色还有任务处理中，请等待结果后再生成");
    const scope = io.scope();
    const node = build(draft, audio);
    io.nodes().push(node);
    io.save();
    await io.generate(node.id);
    if (!io.active() || (scope && io.scope() !== scope))
      throw new Error("画布已切换，请回到原画布查看生成结果");
    const current = io.nodes().find((item) => item.id === node.id);
    if (!current) throw new Error("角色任务已移除");
    if (current.status === "running")
      throw new Error("任务仍在后台处理中，可返回角色库查看进度，请勿重复提交");
    const url = getNodeOutputUrl(current);
    if (current.status !== "succeeded" || !url)
      throw new Error(
        current.error || "生成未完成，请检查积分、模型和登录状态后重试",
      );
    return { nodeId: current.id, url, draft: cloneCharacter(draft) };
  }
  async function save(
    draft: CharacterDraft,
    result: CharacterVersion,
    addToCanvas: boolean,
    sheetModel?: string,
  ) {
    if (!io.active()) throw new Error("当前画布不可编辑");
    if (!result.url || /^(blob:|data:)/i.test(result.url))
      throw new Error("请等待图片上传或生成完成后再保存");
    // Re-saving an import updates its existing version; never mutate a canvas source.
    let node = io
      .nodes()
      .find(
        (item) =>
          item.data?.characterStudio?.draft?.id === draft.id &&
          item.type === "image" &&
          item.status === "succeeded" &&
          getNodeOutputUrl(item) === result.url,
      );
    if (!node) {
      node = io.createNode("image", 0, 0, {
        id: `character-${crypto.randomUUID()}`,
        name: draft.name,
        outputUrl: result.url,
        outputs: { image_url: result.url, output: result.url },
        inputs: {},
        status: "succeeded",
        data: { src: result.url, hiddenFromCanvas: true },
      });
      io.nodes().push(node);
    }
    node.name = draft.name.trim() || "未命名角色";
    for (const item of io.nodes()) {
      if (
        item.type === "image" &&
        item.data?.characterStudio?.draft?.id === draft.id
      )
        item.data.characterStudio.saved = false;
    }
    node.data = {
      ...node.data,
      characterStudio: record(draft, true),
      characterStudioKind: "portrait",
    };
    if (addToCanvas && sheetModel) {
      const key = node.id;
      let sheet = io
        .nodes()
        .find((item) => item.data?.characterSheet?.portraitId === key);
      // Reopening a saved version reuses its running job or finished board.
      if (!sheet || sheet.status === "failed" || sheet.status === "idle") {
        const point = io.center();
        if (!sheet) {
          sheet = io.createNode(
            "image",
            point.x - 280,
            point.y - (draft.voice.previewUrl ? 360 : 317),
            {
              id: `character-sheet-${crypto.randomUUID()}`,
              name: node.name,
              inputs: buildImageReferenceInputs(
                { prompt: characterSheetPrompt },
                [result.url],
              ),
              config: {
                ...characterImageConfig({
                  ...draft,
                  sourceUrl: result.url,
                  model: sheetModel,
                }),
                ratio: "1:1",
              },
              data: {
                characterSheet: {
                  portraitId: key,
                  voiceUrl: draft.voice.previewUrl || "",
                },
                promptDraft: characterSheetPrompt,
                manualReferenceAssets: [
                  { id: key, kind: "image", url: result.url, name: node.name },
                ],
              },
            },
          );
          io.nodes().push(sheet);
        }
        const scope = io.scope();
        io.save();
        // Finish the initial graph save before reserving the generation key.
        await io.flush();
        if (!io.active() || (scope && scope !== io.scope()))
          throw new Error("请回到原画布查看多视图任务");
        const savedSheet = io.nodes().find((item) => item.id === sheet!.id);
        if (!savedSheet) throw new Error("多视图节点已移除");
        if (savedSheet.status === "idle" || savedSheet.status === "failed")
          await io.generate(savedSheet.id);
        if (!io.active() || (scope && scope !== io.scope()))
          throw new Error("请回到原画布查看多视图任务");
        sheet = io.nodes().find((item) => item.id === sheet!.id);
        if (sheet?.status === "idle") sheet.status = "failed";
        if (!sheet || !["running", "succeeded"].includes(sheet.status))
          throw new Error(
            sheet?.error || "多视图未生成，请检查积分与模型后重试",
          );
      }
      sheet.name = node.name;
      sheet.data!.characterSheet.voiceUrl = draft.voice.previewUrl || "";
      io.select(sheet.id);
    } else if (addToCanvas) {
      const point = io.center();
      node.x = point.x;
      node.y = point.y;
      node.data.hiddenFromCanvas = false;
      io.select(node.id);
    }
    io.save();
    await io.flush();
    return node.id;
  }
  async function removeFromLibrary(ids: string[]) {
    if (!io.active()) throw new Error("当前画布不可编辑");
    const selected = new Set(ids);
    const records = io
      .nodes()
      .filter((node) => selected.has(node.data?.characterStudio?.draft?.id));
    if (records.some((node) => ["running", "uploading"].includes(node.status)))
      throw new Error("角色仍在处理中，完成后可移除");
    // Remove library membership across versions, retaining canvas media and task history.
    for (const node of records) delete node.data!.characterStudio;
    io.save();
    await io.flush();
  }
  return { generate, save, quote, removeFromLibrary };
}
