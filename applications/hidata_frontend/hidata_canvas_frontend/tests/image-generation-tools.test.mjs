import test from "node:test";
import assert from "node:assert/strict";
import {
  supportsPanorama,
  panoramaSettings,
} from "../src/features/canvas/lib/image-generation-tools.ts";
const settings = panoramaSettings("2k", "high");
const supported = () => ({
  model_type: "image",
  input_types: ["image", "text"],
  capabilities: {
    modes: ["image_edit"],
    ratios: ["2:1"],
    resolutions: ["1k", "2k"],
    qualities: ["low", "medium", "high"],
    parameters: ["ratio", "resolution", "quality"],
  },
});
test("panorama needs explicit compatible type, input and edit mode", () => {
  assert.equal(supportsPanorama(supported(), settings), true);
  assert.equal(supportsPanorama(undefined, settings), false);
  for (const patch of [
    { model_type: "text" },
    { input_types: ["text"] },
    { capabilities: {} },
  ])
    assert.equal(
      supportsPanorama({ ...supported(), ...patch }, settings),
      false,
    );
});
test("reject each parameter that filtering would silently remove", () => {
  for (const key of ["ratio", "resolution", "quality"]) {
    const m = supported();
    m.capabilities.parameters = m.capabilities.parameters.filter(
      (k) => k !== key,
    );
    assert.equal(supportsPanorama(m, settings), false);
  }
});
test("reject missing or unsupported option metadata, honor explicit unrestricted null", () => {
  for (const key of ["ratios", "resolutions", "qualities"]) {
    const m = supported();
    delete m.capabilities[key];
    assert.equal(supportsPanorama(m, settings), false);
    m.capabilities[key] = [];
    assert.equal(supportsPanorama(m, settings), false);
    m.capabilities[key] = null;
    assert.equal(supportsPanorama(m, settings), true);
  }
});
