import test from "node:test";
import assert from "node:assert/strict";
import {
  supportsProtocol,
  connectionBaseUrl,
  connectionModelName,
} from "../src/pages/developers/connection-protocols.ts";

const image = { modality: "image", task_type: "text_to_image" };

test("official WaveSpeed SDK base produces the server route after SDK appends api/v3", () => {
  const base = connectionBaseUrl(
    "https://example.test/api/open/v1",
    "wavespeed",
  );
  const name = connectionModelName("custom-image", "wavespeed");
  assert.equal(
    base + "/api/v3/" + name,
    "https://example.test/api/compat/wavespeed/api/v3/hispeed/custom-image",
  );
});

test("OpenAI and native configuration preserve the existing URL and public model ID", () => {
  for (const protocol of ["native", "openai_images"]) {
    assert.equal(
      connectionBaseUrl("https://example.test/api/open/v1", protocol),
      "https://example.test/api/open/v1",
    );
    assert.equal(connectionModelName("custom-image", protocol), "custom-image");
  }
});

test("new frontend keeps old backend usable and requires SDK alias capability for WaveSpeed", () => {
  assert.equal(supportsProtocol(image, "native"), true);
  assert.equal(supportsProtocol(image, "openai_images"), true);
  assert.equal(supportsProtocol(image, "wavespeed"), false);
  assert.equal(
    supportsProtocol(
      { ...image, protocols: { openai_images: { available: false } } },
      "openai_images",
    ),
    false,
  );
});

test("material-dependent and video models stay out of OpenAI image generation choices", () => {
  assert.equal(
    supportsProtocol(
      { ...image, file_inputs: { min_files: 1 } },
      "openai_images",
    ),
    false,
  );
  assert.equal(
    supportsProtocol({ ...image, modality: "video" }, "openai_images"),
    false,
  );
  assert.equal(
    supportsProtocol(
      { ...image, protocols: { wavespeed: { available: true } } },
      "wavespeed",
    ),
    true,
  );
});

test('chat and edit selection requires explicit backend protocol capability', () => {
  for (const protocol of ['openai_chat', 'openai_image_edits']) {
    assert.equal(supportsProtocol(image, protocol), false);
    assert.equal(supportsProtocol({ ...image, protocols: { [protocol]: { available: true } } }, protocol), true);
    assert.equal(connectionBaseUrl('https://example.test/api/open/v1', protocol), 'https://example.test/api/open/v1');
    assert.equal(connectionModelName('public-model', protocol), 'public-model');
  }
});

test("guide shows chat only for an explicit streaming contract and leaves media lists intact", async () => {
  const { guideModels } = await import("../src/pages/developers/connection-protocols.ts");
  const declaration = {
    model: "chat", available: true, stream: true,
    base_path: "/api/open/v1", submit_path: "/chat/completions",
  };
  const chat = { id: "chat", modality: "text", protocols: { openai_chat: declaration } };
  const catalog = [image, chat];
  assert.deepEqual(guideModels(catalog, [image], "openai_chat"), [chat]);
  assert.deepEqual(guideModels(catalog, [image], "native"), [image]);
  for (const change of [{ available: false }, { stream: false }, { stream: undefined },
                        { base_path: "https://elsewhere.test" }, { model: "other" }]) {
    const invalid = { ...chat, protocols: { openai_chat: { ...declaration, ...change } } };
    assert.deepEqual(guideModels([invalid], [], "openai_chat"), []);
  }
  assert.deepEqual(guideModels([], [image], "wavespeed"), []);
});
