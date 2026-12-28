import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";
import {
  characterVoiceOptions,
  matchCharacterVoice,
  newCharacterDraft,
} from "../src/features/canvas/model/character-studio.ts";
import { characterCrop } from "../src/features/canvas/model/character-framing.ts";

test("framing responds without landmarks and full view preserves the entire image", () => {
  const half = characterCrop(800, 1600, "half");
  const full = characterCrop(800, 1600, "full");
  assert.ok(half.height < full.height);
  assert.deepEqual(full, { x: 0, y: 0, width: 800, height: 1600 });
  const body = [];
  body[23] = { x: 0.4, y: 0.45, visibility: 1 };
  body[24] = { x: 0.6, y: 0.45, visibility: 1 };
  assert.equal(characterCrop(800, 1600, "half", [], body).height, 720);
});

test("Seed TTS 2.0 uses compatible male voices, including old saved selections", () => {
  const options = characterVoiceOptions({
    code: "doubao-seed-tts-2-0",
    default_params: {},
  });
  const draft = newCharacterDraft();
  draft.gender = "男性";
  matchCharacterVoice(draft, options);
  assert.equal(draft.voice.speaker, "zh_male_m191_uranus_bigtts");
  draft.voice.speaker = "zh_male_M392_conversation_wvae_bigtts";
  draft.voice.selectionMode = "manual";
  matchCharacterVoice(draft, options);
  assert.equal(draft.voice.speaker, "zh_male_m191_uranus_bigtts");
});

test("one library card retains all successful versions and saving imports is idempotent", async () => {
  const server = await createServer({
    server: { middlewareMode: true, hmr: false },
    optimizeDeps: { noDiscovery: true, include: [] },
    appType: "custom",
  });
  try {
    const { createCharacterStudioController } = await server.ssrLoadModule(
      "/src/features/canvas/model/character-studio-controller.ts",
    );
    const { characterLibraryRecords, characterVersions } =
      await server.ssrLoadModule(
        "/src/features/canvas/model/character-library.ts",
      );
    const nodes = [];
    const draft = newCharacterDraft();
    draft.sourceUrl = draft.originalSourceUrl = "/original.png";
    draft.model = "gpt-image-2-image-edit";
    const controller = createCharacterStudioController({
      nodes: () => nodes,
      createNode: (type, x, y, extra) => ({
        type,
        x,
        y,
        status: "idle",
        config: {},
        inputs: {},
        outputs: {},
        data: {},
        ...extra,
      }),
      generate: async (id) => {
        const node = nodes.find((n) => n.id === id);
        node.status = "succeeded";
        node.outputUrl = `/result-${nodes.length}.png`;
      },
      save: () => {},
      flush: async () => {},
      active: () => true,
      scope: () => "canvas",
      center: () => ({ x: 0, y: 0 }),
      select: () => {},
      cost: () => 10,
    });
    const imported = { nodeId: "", url: draft.sourceUrl, draft };
    await controller.save(draft, imported, false);
    await controller.save(draft, imported, false);
    assert.equal(
      nodes.length,
      1,
      "repeated save must update the same imported character",
    );
    await controller.generate(draft);
    const latest = await controller.generate(draft);
    await controller.save(draft, latest, false);
    assert.equal(characterLibraryRecords(nodes).length, 1);
    const history = characterVersions(nodes, draft.id);
    assert.equal(history.length, 3);
    assert.equal(history.filter((v) => v.saved).length, 1);
    assert.equal(history.at(-1).url, latest.url);
    assert.deepEqual(history.at(-1).draft.values, {});
  } finally {
    await server.close();
  }
});
