import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";
import {
  characterPrompt,
  characterVoiceOptions,
  matchCharacterVoice,
  characterImageConfig,
  characterSheetModel,
  characterModelOptions,
  characterPortraitSelection,
  characterReferences,
  characterControls,
  newCharacterDraft,
} from "../src/features/canvas/model/character-studio.ts";

test("admin labels never change the selected portrait model or its edit family", () => {
  const options = [
    { label: "管理员自定义名称", model: { code: "nano-banana-2-image-edit" } },
    { label: "管理员自定义名称", model: { code: "gpt-image-2-image-edit" } },
  ];
  assert.equal(characterPortraitSelection(options, "gpt-image-2-image-edit").model.code, "gpt-image-2-image-edit");
  assert.equal(characterPortraitSelection(options, "gpt-image-2-text-to-image").model.code, "gpt-image-2-image-edit");
  assert.equal(characterPortraitSelection(options, "nano-banana-2-text-to-image").model.code, "nano-banana-2-image-edit");
});

test("character edits preserve identity, signed adjustments and reference order", () => {
  const draft = newCharacterDraft();
  draft.sourceUrl = "/identity.png";
  draft.referenceUrl = "/outfit.png";
  draft.values = { noseWidth: -45, legs: 65, unknown: 100 };
  draft.selections = {
    hair: "保持原样",
    outfit: "职业西装",
    featureDetail: "左眼下方一颗小痣",
  };
  const prompt = characterPrompt(draft);
  assert.match(prompt, /保持人物身份/);
  assert.match(prompt, /适度收窄鼻翼/);
  assert.match(prompt, /增加腿部比例/);
  assert.match(prompt, /服装：职业西装/);
  assert.match(prompt, /参考图2仅用于/);
  assert.ok(!prompt.includes("发型：保持原样"));
  assert.deepEqual(characterReferences(draft), [
    "/identity.png",
    "/outfit.png",
  ]);
  for (const control of characterControls) {
    draft.values = { [control.id]: 50 };
    assert.ok(
      characterPrompt(draft).includes(control.positive || control.label),
      control.id,
    );
  }
});

test("generation, recovery and saving use durable nodes without changing the original", async () => {
  const server = await createServer({
    server: { middlewareMode: true, hmr: false },
    optimizeDeps: { noDiscovery: true, include: [] },
    appType: "custom",
  });
  try {
    const { createCharacterStudioController } = await server.ssrLoadModule(
      "/src/features/canvas/model/character-studio-controller.ts",
    );
    const nodes = [],
      selected = [];
    let scope = "",
      calls = 0,
      allowed = true,
      saves = 0;
    const persistedSheets = new Set();
    const io = {
      nodes: () => nodes,
      createNode: (type, x, y, extra) => ({
        id: "temp",
        type,
        x,
        y,
        name: "",
        inputs: {},
        outputs: {},
        config: {},
        data: {},
        status: "idle",
        inputPorts: [],
        outputPorts: [],
        ...extra,
      }),
      generate: async (id) => {
        calls++;
        scope = "new-workflow";
        const node = nodes.find((n) => n.id === id);
        if (node.data?.characterSheet) assert.ok(persistedSheets.has(id));
        node.status = "succeeded";
        node.outputUrl = "/generated.png";
      },
      save: () => {
        saves++;
      },
      flush: async () => {
        for (const node of nodes) if (node.data?.characterSheet) persistedSheets.add(node.id);
      },
      active: () => allowed,
      scope: () => scope,
      center: () => ({ x: 300, y: 400 }),
      select: (id) => selected.push(id),
      cost: () => 20,
    };
    const studio = createCharacterStudioController(io),
      draft = newCharacterDraft();
    draft.name = "定妆角色";
    draft.model = "gpt-image-2-image-edit";
    draft.description = "成年角色";
    const original = io.createNode("image", 20, 30, {
      id: "original",
      outputUrl: "/original.png",
      status: "succeeded",
    });
    nodes.push(original);
    draft.sourceUrl = "/original.png";
    draft.sourceNodeId = "original";
    const generated = await studio.generate(draft);
    assert.equal(calls, 1);
    assert.equal(generated.url, "/generated.png");
    assert.equal(nodes[1].config.quality, "low");
    assert.equal(nodes[1].config.resolution, "2k");
    assert.equal(nodes[1].config.model, "gpt-image-2-image-edit");
    assert.equal(nodes[1].data.characterGenerationPreset, "image2-low-2k");
    assert.equal(nodes[1].data.hiddenFromCanvas, true);
    assert.deepEqual(nodes[1].inputs.reference_images, ["/original.png"]);
    assert.equal(original.outputUrl, "/original.png");
    await studio.save(draft, generated, false);
    assert.equal(nodes[1].data.characterStudio.saved, true);
    assert.equal(nodes[1].data.hiddenFromCanvas, true);
    await studio.save(draft, generated, true);
    assert.equal(nodes[1].data.hiddenFromCanvas, false);
    assert.equal(nodes[1].x, 300);
    assert.equal(selected.at(-1), generated.nodeId);
    // Saving an imported source creates a separate character record.
    await studio.save(
      draft,
      { nodeId: original.id, url: original.outputUrl, draft },
      false,
    );
    assert.equal(original.data.characterStudio, undefined);
    assert.equal(nodes.length, 3);
    nodes[1].status = "running";
    await assert.rejects(studio.generate(draft), /还有任务处理中/);
    assert.equal(calls, 1);
    await assert.rejects(studio.removeFromLibrary([draft.id]), /仍在处理中/);
    assert.ok(nodes[2].data.characterStudio);
    nodes[1].status = "succeeded";
    await studio.removeFromLibrary([draft.id]);
    assert.ok(nodes.every(node => !node.data.characterStudio));
    assert.equal(nodes.length, 3);
    assert.equal(nodes[1].outputUrl, generated.url);
    assert.equal(nodes[1].data.hiddenFromCanvas, false);
    const saved = { nodeId: original.id, url: original.outputUrl, draft };
    await studio.save(draft, saved, true, "gpt-image-2-image-edit");
    const sheet = nodes.find(n => n.data.characterSheet);
    assert.equal(sheet.config.ratio, "1:1");
    assert.deepEqual(sheet.inputs.reference_images, [original.outputUrl]);
    assert.equal(calls, 2);
    sheet.status = "running";
    await studio.save(draft, saved, true, "gpt-image-2-image-edit");
    sheet.status = "succeeded";
    await studio.save(draft, saved, true, "gpt-image-2-image-edit");
    assert.equal(calls, 2);
    assert.equal(selected.at(-1), sheet.id);
    allowed = false;
    await assert.rejects(studio.removeFromLibrary([draft.id]), /不可编辑/);
    await assert.rejects(studio.save(draft, generated, true), /不可编辑/);
    assert.ok(saves > 0);
  } finally {
    await server.close();
  }
});

test("Image2 preset follows reference mode and sends a distinct target preview", () => {
  const models = [
    { code: "seedream" },
    { code: "gpt-image-2-5-image-edit" },
    { code: "azure-gpt-image-2-text-to-image" },
    { code: "azure-gpt-image-2-image-edit" },
  ];
  const draft = newCharacterDraft();
  draft.model = characterSheetModel(models, false).code;
  assert.deepEqual(characterImageConfig(draft), {
    model: "azure-gpt-image-2-text-to-image",
    resolution: "2k",
    quality: "low",
    ratio: "3:4",
    imageEditMode: "generate",
  });
  draft.sourceUrl = "/identity.png";
  draft.adjustmentPreviewUrl = "/adjustment.png";
  draft.referenceUrl = "/outfit.png";
  draft.values = { waist: -35, eyeLeft: 20 };
  assert.throws(() => characterImageConfig(draft), /图像编辑/);
  draft.model = characterSheetModel(models, true).code;
  assert.equal(characterImageConfig(draft).imageEditMode, "edit");
  assert.deepEqual(characterReferences(draft), [
    "/identity.png",
    "/adjustment.png",
    "/outfit.png",
  ]);
  assert.match(characterPrompt(draft), /参考图2是参考图1的局部调整目标预览/);
  assert.match(characterPrompt(draft), /不要再次叠加/);
  assert.match(characterPrompt(draft), /参考图3仅用于/);
  assert.equal(
    characterSheetModel(
      [
        {
          code: "gpt-image-2-image-edit",
          capabilities: { qualities: ["medium"] },
        },
      ],
      true,
    ),
    undefined,
  );
  assert.equal(
    characterSheetModel([{ code: "gpt-image-2-5-image-edit" }], true),
    undefined,
  );
});

test("feedback: freckles survive retouch and wardrobe/framing have explicit priorities", () => {
  const d = newCharacterDraft();
  d.sourceUrl = "/person.jpg";
  d.values = { freckles: 70, smooth: 80 };
  d.selections = { outfit: "街头穿搭", blemish: "去除痘痘与色斑" };
  const full = characterPrompt({ ...d, frame: "full" });
  const half = characterPrompt({ ...d, frame: "half" });
  assert.match(full, /双脚鞋子必须可见/);
  assert.match(half, /双脚必须在画面之外/);
  assert.match(full, /连帽卫衣/);
  assert.match(full, /工装长裤/);
  assert.match(full, /不能只添加背包/);
  assert.match(full, /磨皮、美颜、透亮和美白不能抹除雀斑/);
  assert.match(full, /去除痘痘与非雀斑色斑/);
});

test("feedback: male descriptions choose a male voice and manual choices remain stable", () => {
  const draft = newCharacterDraft();
  draft.description = "年轻亚洲男性，蓝色衬衫";
  const options = characterVoiceOptions({
    code: "doubao-seed-tts-2-0",
    default_params: {},
    capabilities: { speaker_type: "system" },
  });
  matchCharacterVoice(draft, options);
  assert.match(draft.voice.speaker, /zh_male_/);
  draft.voice.selectionMode = "manual";
  draft.voice.speaker = options.find((v) => v.gender === "female").id;
  matchCharacterVoice(draft, options);
  assert.match(draft.voice.speaker, /zh_female_/);
  draft.voice.selectionMode = "auto";
  draft.gender = "女性";
  matchCharacterVoice(draft, options);
  assert.match(draft.voice.speaker, /zh_female_/);
  draft.gender = "男性";
  matchCharacterVoice(draft, []);
  assert.equal(draft.voice.speaker, "");
});

test("role studio defaults to Banana 2 and preserves the selected family when adding a reference", () => {
  const catalog = ["nano-banana-pro","gpt-image-2","nano-banana-2","nano-banana-2-1","nano-banana"]
    .flatMap(prefix => ["text-to-image","image-edit"].map(mode => ({code: prefix+"-"+mode})));
  const text = characterModelOptions(catalog, false);
  assert.equal(characterPortraitSelection(text, "").model.code, "nano-banana-2-text-to-image");
  const edit = characterModelOptions(catalog, true);
  for (const option of text) {
    const selected = characterPortraitSelection(edit, option.model.code);
    assert.equal(selected.label, option.label);
    const config = characterImageConfig({...newCharacterDraft(), model: selected.model.code, sourceUrl: "/portrait.jpg"});
    assert.equal(config.imageEditMode,"edit");
    assert.equal(config.quality, option.label === "Image2" ? "low" : undefined);
    assert.equal(config.resolution, option.label === "Nano Banana" ? "" : "2k");
  }
  assert.equal(characterSheetModel(catalog, true).code, "gpt-image-2-image-edit");
  assert.deepEqual(characterModelOptions([{code:"nano-banana-2-image-edit"}],false),[]);
});
