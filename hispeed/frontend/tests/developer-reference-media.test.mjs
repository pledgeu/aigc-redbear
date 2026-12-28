import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";
import * as vue from "vue";
import { compileScript, parse } from "@vue/compiler-sfc";
import * as files from "../src/pages/developers/file-inputs.ts";
import * as display from "../src/pages/developers/form-display.ts";
import * as json from "../src/pages/developers/parameter-json.ts";
import * as access from "../src/pages/developers/model-access.ts";

// Use the same form state, validation and payload as the quote and submit buttons.
const source = new URL(
  "../src/pages/developers/playground-form.ts",
  import.meta.url,
);
const code = ts.transpileModule(readFileSync(source, "utf8"), {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
function form(model, previous) {
  const dependencies = {
    vue,
    "vue-router": {
      useRoute: () => ({ query: previous ? { reuse: "GT1" } : {} }),
    },
    "./api": { api: { task: async () => previous } },
    "./capabilities": { samplePrompt: () => "测试" },
    "./file-inputs": files,
    "./form-display": display,
    "./parameter-json": json,
    "./model-access": access,
  };
  const module = {};
  new Function("require", "exports", code)((id) => dependencies[id], module);
  return module.usePlaygroundForm(
    vue.ref(model),
    vue.ref("app"),
    vue.ref(model.modality),
    { onReset() {}, onScopeChange() {} },
  );
}

const image = { role: "supplier_images", file_id: 1 };
const second = { ...image, file_id: 2 };
const video = { role: "supplier_videos", file_id: 3 };
const audio = { role: "supplier_audios", file_id: 4 };

function card(modality, modes, id = "sample") {
  const mode = "text-to-" + modality;
  return {
    id,
    modality,
    defaults: { mode },
    parameters: { mode: { enum: [mode, ...modes] } },
    file_inputs: {
      min_files: 0,
      max_files: 6,
      roles: [
        { role: image.role, type: "image", max_count: 4 },
        { role: video.role, type: "video", max_count: 1 },
        { role: audio.role, type: "audio", max_count: 1 },
      ],
    },
  };
}

function check(page, selected, mode) {
  page.setFiles(selected);
  assert.equal(page.ready.value, true, page.parameterProblem.value);
  assert.equal(page.input.value.parameters.mode, mode);
  assert.deepEqual(
    page.input.value.input_files,
    selected.length ? selected : undefined,
  );
}

test("auto selection follows image count and preserves order and manual choices", () => {
  const page = form(card("image", ["image-edit", "multi-reference"]));
  check(page, [image], "image-edit");
  check(page, [second, image], "multi-reference");
  check(page, [second], "image-edit");
  check(page, [], "text-to-image");
  page.params.value.mode = "multi-reference";
  page.clearAutoMode();
  check(page, [second], "multi-reference");
  check(
    form(card("image", ["image-to-image"])),
    [image, second],
    "image-to-image",
  );
  check(form(card("image", ["multi-reference"])), [image], "multi-reference");
});

test("mixed video references select reference in either order, restoring frame modes on removal", () => {
  const page = form(
    card("video", ["first-frame", "first-last", "reference", "extend"]),
  );
  check(page, [image], "first-frame");
  check(page, [image, video], "reference");
  check(page, [image], "first-frame");
  check(page, [second, image], "first-last");
  check(page, [second, image, video], "reference");
  check(page, [], "text-to-video");
  check(page, [video], "reference");
  check(page, [video, image], "reference");
  check(page, [image, audio], "reference");
  check(form(card("video", ["first-frame"])), [image, audio], "first-frame");
  check(form(card("video", ["extend"])), [video], "extend");
});

test("unsupported combinations and explicit text or incompatible frame modes block requests", () => {
  const page = form(
    card("video", ["first-frame", "first-last", "edit", "extend"]),
  );
  page.setFiles([image, video]);
  assert.equal(page.ready.value, false);
  page.selectParameterMode(true);
  for (const mode of [
    undefined,
    "text-to-video",
    "first-frame",
    "first-last",
  ]) {
    page.parameterJson.value = JSON.stringify({ mode });
    page.setFiles(
      mode === "first-last" ? [image, second, video] : [image, video],
    );
    assert.equal(page.ready.value, false);
  }
  for (const mode of ["edit", "extend"]) {
    page.parameterJson.value = JSON.stringify({ mode });
    page.setFiles([image]);
    assert.equal(page.ready.value, false);
    check(page, [video], mode);
  }
  const stills = form(card("image", ["image-edit"]));
  stills.clearAutoMode();
  stills.setFiles([image]);
  assert.equal(stills.ready.value, false);
  assert.equal(stills.input.value.parameters.mode, "text-to-image");
});

test("source-only video slots never treat a clip as a general reference", () => {
  for (const id of ["flux-3-video", "grok-imagine-video", "veo-4-omni"]) {
    const page = form(
      card("video", ["first-frame", "reference", "extend"], id),
    );
    check(page, [video], "extend");
    page.setFiles([video, image]);
    assert.match(page.parameterProblem.value, /单个视频/);
    assert.equal(page.ready.value, false);
    check(page, [image], "first-frame");
    page.params.value.mode = "reference";
    page.clearAutoMode();
    page.setFiles([video]);
    assert.match(page.parameterProblem.value, /续写/);
    assert.equal(page.ready.value, false);
  }
});

function museCard() {
  const model = card(
    "video",
    ["first-frame", "first-last", "reference", "extend", "director"],
    "muse-video",
  );
  Object.assign(model.defaults, {
    duration: "10",
    resolution: "720p",
    aspect_ratio: "16:9",
    mute_voice: false,
    style_preset: "none",
    count: 1,
  });
  for (const name of [...Object.keys(model.defaults), "skill_preset"])
    model.parameters[name] ??= {};
  model.file_inputs.roles = model.file_inputs.roles.slice(0, 2);
  model.file_inputs.roles[0].max_count = 9;
  model.file_inputs.max_files = 10;
  return model;
}

test("Muse extension accepts one optional still and omits irrelevant fields without erasing form choices", () => {
  const page = form(museCard());
  page.params.value.duration = "4";
  page.params.value.skill_preset = ["match_cut"];
  check(page, [image], "first-frame");
  check(page, [image, video], "extend");
  assert.match(page.switchNotice.value, /视频续写/);
  assert.deepEqual(page.input.value.parameters, { mode: "extend", count: 1 });
  assert.deepEqual(Object.keys(page.otherParameters.value), ["count"]);
  check(page, [video], "extend");
  check(page, [video, image], "extend");
  page.setFiles([image, video, second]);
  assert.equal(page.ready.value, false);
  assert.match(page.parameterProblem.value, /一张参考图片/);
  check(page, [image], "first-frame");
  assert.equal(page.input.value.parameters.duration, "4");
  assert.deepEqual(page.input.value.parameters.skill_preset, ["match_cut"]);
  assert.ok("duration" in page.otherParameters.value);
  page.params.value.mode = "reference";
  page.clearAutoMode();
  page.setFiles([video, image]);
  assert.equal(page.ready.value, false);
  assert.match(page.parameterProblem.value, /续写/);
});

test("Muse reuses extension defaults and preserves incompatible explicit JSON for correction", async () => {
  const model = museCard();
  const previous = {
    model: model.id,
    prompt: "延续原镜头",
    input_files: [video, image],
    parameters: { ...model.defaults, mode: "extend" },
  };
  const page = form(model, previous);
  await vue.nextTick();
  assert.equal(page.ready.value, true);
  assert.deepEqual(page.input.value.parameters, { mode: "extend", count: 1 });
  const fingerprint = page.fingerprint.value;
  page.selectParameterMode(true);
  page.parameterJson.value = JSON.stringify(previous.parameters);
  assert.equal(page.ready.value, true);
  assert.equal(page.fingerprint.value, fingerprint);
  const extended = '{"duration":"20","mode":"extend","count":1}';
  page.parameterJson.value = extended;
  assert.equal(page.ready.value, true);
  assert.equal(page.fingerprint.value, fingerprint);
  assert.equal(page.parameterJson.value, extended);
  page.parameterJson.value = '{"duration":"4"}';
  assert.equal(page.ready.value, false);
  assert.match(page.parameterProblem.value, /duration/);
  assert.equal(page.parameterJson.value, '{"duration":"4"}');
  check(page, [image], "first-frame");
  assert.equal(page.input.value.parameters.duration, "4");
});

test("Muse duration and ratio limits depend on mode and still count", () => {
  const page = form(museCard());
  const images = Array.from({ length: 7 }, (_, i) => ({
    ...image,
    file_id: 10 + i,
  }));
  page.params.value.duration = "4";
  check(page, images.slice(0, 4), "reference");
  page.setFiles(images.slice(0, 5));
  assert.equal(page.ready.value, false);
  assert.match(page.parameterProblem.value, /10 秒/);
  page.params.value.duration = "10";
  page.params.value.aspect_ratio = "3:2";
  check(page, images, "reference");
  check(page, [], "text-to-video");
  page.setFiles([image]);
  assert.equal(page.ready.value, false);
  assert.match(page.parameterProblem.value, /3:2/);
  page.params.value.aspect_ratio = "16:9";
  page.params.value.skill_preset = ["none", "match_cut"];
  assert.match(page.parameterProblem.value, /不能与其他技能/);
  page.params.value.mode = "director";
  page.clearAutoMode();
  check(page, images.slice(0, 6), "director");
  for (const key of ["style_preset", "skill_preset", "mute_voice"]) {
    assert.ok(!(key in page.otherParameters.value));
    assert.ok(!(key in page.input.value.parameters));
  }
  page.setFiles(images);
  assert.match(page.parameterProblem.value, /6 张/);
  check(page, [], "director");
  page.params.value.duration = "4";
  assert.match(page.parameterProblem.value, /时长/);
  page.params.value.duration = "20";
  page.params.value.aspect_ratio = "4:3";
  assert.match(page.parameterProblem.value, /比例/);
});

test("video audio references respect each model's visual and frame rules", () => {
  const withVisual = [
    "minimax-h3",
    "wan-3-0",
    "seedance-2-0-promo",
    "seedance-2-0-special",
  ];
  const withImage = ["seedance-2-0-official", "seedance-2-5-special"];
  const audioOnly = [
    "seedance-2-5",
    "seedance-2-5-promo",
    "wan-3-0-special",
    "kling-v4",
    "magi-2",
    "magi-2-special",
  ];
  for (const id of [...withVisual, ...withImage, ...audioOnly]) {
    const page = form(
      card("video", ["reference", "first-frame", "first-last"], id),
    );
    page.setFiles([audio]);
    assert.equal(page.input.value.parameters.mode, "reference");
    assert.equal(page.ready.value, audioOnly.includes(id), id);
    page.setFiles([audio, video]);
    assert.equal(page.ready.value, !withImage.includes(id), id);
    check(page, [audio, image], "reference");
    check(page, [image], "first-frame");
    check(page, [image, audio], "reference");
    assert.match(page.switchNotice.value, /参考素材生成/);
    page.selectParameterMode(true);
    for (const mode of ["first-frame", "first-last"]) {
      page.parameterJson.value = JSON.stringify({ mode });
      page.setFiles(
        mode === "first-last" ? [image, second, audio] : [image, audio],
      );
      assert.equal(page.ready.value, false, id);
      assert.match(page.parameterProblem.value, /参考音频/);
      assert.equal(page.input.value.parameters.mode, mode);
    }
  }
});

test("Wan special reserves 480p for text and image input", () => {
  const model = card("video", ["reference", "first-frame"], "wan-3-0-special");
  model.parameters.resolution = { type: "string", enum: ["480p", "720p"] };
  model.defaults.resolution = "480p";
  const page = form(model);
  check(page, [image], "first-frame");
  for (const file of [video, audio]) {
    page.params.value.resolution = "480p";
    page.setFiles([image, file]);
    assert.match(page.parameterProblem.value, /720p/);
    page.params.value.resolution = "720p";
    assert.equal(page.ready.value, true);
  }
});

test("Flash quality and editing models apply their own audio constraints", () => {
  const kling = form(card("video", ["reference", "edit"], "kling-v4"));
  kling.params.value.quality = "flash";
  kling.setFiles([image, audio]);
  assert.match(kling.parameterProblem.value, /标准档位/);
  kling.params.value.quality = "standard";
  check(kling, [image, audio], "reference");
  kling.params.value.mode = "edit";
  kling.clearAutoMode();
  kling.setFiles([video, audio]);
  assert.equal(kling.ready.value, false);
  const official = form(
    card("video", ["reference", "edit"], "seedance-2-0-official"),
  );
  official.params.value.mode = "edit";
  official.clearAutoMode();
  check(official, [video, audio], "edit");
  for (const id of [
    "seedance-2-5",
    "seedance-2-5-promo",
    "seedance-2-5-special",
  ]) {
    const model = card("video", ["reference"], id);
    model.file_inputs.max_files = 11;
    model.file_inputs.roles[2].max_count = 10;
    const page = form(model);
    const clips = Array.from({ length: 6 }, (_, i) => ({
      ...audio,
      file_id: 10 + i,
    }));
    page.params.value.quality = "flash";
    check(page, [image, ...clips.slice(0, 5)], "reference");
    page.setFiles([image, ...clips]);
    assert.match(page.parameterProblem.value, /5 段/);
    page.params.value.quality = "标准";
    check(page, [image, ...clips], "reference");
  }
});

test("default and omitted JSON modes are sent to older APIs without rewriting the draft", () => {
  const page = form(card("video", ["first-frame", "reference"]));
  page.params.value.mode = undefined;
  page.clearAutoMode();
  check(page, [image], "first-frame");
  check(page, [video], "reference");
  page.selectParameterMode(true);
  page.parameterJson.value = '{"duration":4}';
  assert.deepEqual(page.input.value.parameters, {
    duration: 4,
    mode: "reference",
  });
  assert.equal(page.parameterJson.value, '{"duration":4}');
  assert.deepEqual(page.jsonParameters.value.value, { duration: 4 });
  assert.equal(page.ready.value, true);
  check(page, [image], "first-frame");
  page.parameterJson.value = '{"duration":4,"mode":"reference"}';
  check(page, [image], "reference");

  const explicit = card("video", ["edit"]);
  explicit.defaults.mode = "edit";
  check(form(explicit), [video], "edit");
  check(
    form({ ...explicit, defaults: {}, parameters: {} }),
    [video],
    undefined,
  );
});

test("changing quality only reselects automatic modes and leaves JSON and history intact", async () => {
  for (const [id, quality] of [
    ["seedance-2-5-promo", "flash"],
    ["seedance-2-5-special", "flash"],
    ["seedance-2-0-special", "高清"],
  ]) {
    const model = card("video", ["first-frame", "reference"], id);
    const page = form(model);
    check(page, [image], "first-frame");
    page.params.value.quality = quality;
    assert.equal(page.input.value.parameters.mode, "reference");
    assert.equal(page.autoVideoModes.value.includes("first-frame"), false);
    assert.equal(page.ready.value, true);
    page.params.value.quality = "标准";
    assert.equal(page.input.value.parameters.mode, "first-frame");
    page.clearAutoMode();
    page.params.value.quality = quality;
    assert.equal(page.input.value.parameters.mode, "first-frame");
    assert.equal(page.ready.value, false);
    assert.match(page.parameterProblem.value, /首帧/);
    page.selectParameterMode(true);
    page.parameterJson.value = JSON.stringify({ quality });
    assert.equal(page.input.value.parameters.mode, "reference");
    assert.equal(page.parameterJson.value, JSON.stringify({ quality }));
    const legacy = form({
      ...model,
      parameters: { ...model.parameters, quality: { default: quality } },
    });
    legacy.selectParameterMode(true);
    legacy.parameterJson.value = "{}";
    check(legacy, [image], "reference");
    assert.deepEqual(legacy.input.value.parameters, { mode: "reference" });
    const previous = {
      model: id,
      input_files: [image],
      prompt: "原提示词",
      parameters: { mode: "first-frame", quality },
    };
    const reuse = form(model, previous);
    await vue.nextTick();
    assert.deepEqual(reuse.input.value.parameters, previous.parameters);
    assert.equal(reuse.ready.value, false);
    reuse.params.value.quality = "标准";
    assert.equal(reuse.ready.value, true);
  }
  const base = form(
    card("video", ["first-frame", "reference"], "seedance-2-5"),
  );
  base.params.value.quality = "flash";
  check(base, [image], "first-frame");
});

test("Seedance 2.5 special recomputes automatic frame mode when resolution changes", () => {
  const model = card("video", ["first-frame", "reference"], "seedance-2-5-special");
  Object.assign(model.defaults, { quality: "标准", resolution: "720p" });
  const page = form(model);
  check(page, [image], "first-frame");
  page.params.value.resolution = "480p";
  assert.equal(page.input.value.parameters.mode, "reference");
  assert.equal(page.ready.value, true);
  for (const extra of [[audio], [video], [video, audio]]) {
    page.setFiles([image, ...extra]);
    assert.match(page.parameterProblem.value, /720p.*Flash/);
    page.params.value.quality = "flash";
    assert.equal(page.ready.value, true);
    page.params.value.quality = "标准";
    assert.equal(page.ready.value, false);
  }
  page.params.value.resolution = "1080p";
  assert.equal(page.ready.value, true);
  assert.match(page.referenceNote.value, /1080p/);
  check(page, [image], "reference");
  page.params.value.resolution = "720p";
  assert.equal(page.referenceNote.value, "");
  assert.equal(page.input.value.parameters.mode, "first-frame");
  page.clearAutoMode();
  page.params.value.resolution = "480p";
  assert.equal(page.input.value.parameters.mode, "first-frame");
  assert.match(page.parameterProblem.value, /首帧.*720p/);
  page.selectParameterMode(true);
  page.parameterJson.value = '{"resolution":"480p"}';
  check(page, [image], "reference");
  assert.equal(page.parameterJson.value, '{"resolution":"480p"}');
  page.parameterJson.value = '{"mode":"first-frame","resolution":"1080p"}';
  assert.match(page.parameterProblem.value, /首帧.*720p/);
});

function many(file, count, start = 10) {
  return Array.from({ length: count }, (_, i) => ({
    ...file,
    file_id: start + i,
  }));
}

test("Flash picker and requests cap each media type without discarding existing files", () => {
  for (const id of [
    "seedance-2-5",
    "seedance-2-5-special",
    "seedance-2-5-promo",
  ]) {
    const model = card("video", ["first-frame", "reference"], id);
    const rules = model.file_inputs;
    rules.max_files = 50;
    rules.roles.forEach((r, i) => (r.max_count = [30, 10, 10][i]));
    const page = form(model);
    const eleven = many(image, 11);
    check(page, eleven, "reference");
    page.params.value.quality = "flash";
    assert.equal(page.ready.value, false);
    assert.deepEqual(page.input.value.input_files, eleven);
    assert.deepEqual(
      page.pickerRules.value.roles.map((r) => r.max_count),
      [10, 5, 5],
    );
    assert.equal(page.pickerRules.value.max_files, 20);
    check(
      page,
      [...many(image, 10), ...many(video, 5, 30), ...many(audio, 5, 40)],
      "reference",
    );
    page.setFiles([image, ...many(video, 6)]);
    assert.equal(page.ready.value, false);
    page.params.value.quality = "标准";
    assert.equal(page.ready.value, true);
    assert.equal(rules.roles[0].max_count, 30);
    page.selectParameterMode(true);
    page.parameterJson.value = '{"quality":"flash","resolution":"1080p"}';
    page.setFiles([image]);
    assert.match(page.parameterProblem.value, /720p/);
  }
});

test("Seedance reference quality, ratio and resolution limits match the selected variant", () => {
  for (const id of ["seedance-2-0-promo", "seedance-2-0-official"]) {
    const page = form(card("video", ["reference"], id));
    for (const quality of ["mini", "fast"]) {
      Object.assign(page.params.value, { quality, resolution: "1080p" });
      page.setFiles([image, video]);
      assert.match(page.parameterProblem.value, /720p/);
      page.params.value.resolution = "720p";
      assert.equal(page.ready.value, true);
    }
    Object.assign(page.params.value, {
      quality: "标准",
      resolution: "1080p",
      aspect_ratio: "adaptive",
    });
    assert.equal(page.ready.value, id === "seedance-2-0-official");
  }
  const page = form(card("video", ["reference"], "seedance-2-0-special"));
  Object.assign(page.params.value, { quality: "标准", resolution: "480p" });
  page.setFiles([image, audio]);
  assert.match(page.parameterProblem.value, /720p/);
  page.params.value.resolution = "720p";
  check(page, [image, video, audio], "reference");
  assert.match(page.referenceNote.value, /快速/);
  Object.assign(page.params.value, { quality: "高清", aspect_ratio: "1:1" });
  assert.equal(page.referenceNote.value, "");
  assert.match(page.parameterProblem.value, /16:9/);
  page.params.value.aspect_ratio = "21:9";
  assert.equal(page.ready.value, true);
});

test("Kling Flash uses reference for two images and keeps extension and sound controls scoped", () => {
  const model = card(
    "video",
    ["first-frame", "first-last", "reference", "keyframes", "extend", "edit"],
    "kling-v4",
  );
  model.defaults.quality = "standard";
  const page = form(model);
  check(page, [image, second], "first-last");
  page.params.value.quality = "flash";
  assert.equal(page.input.value.parameters.mode, "reference");
  assert.equal(page.autoVideoModes.value.includes("first-last"), false);
  page.params.value.resolution = "1080p";
  assert.match(page.parameterProblem.value, /720p/);
  page.params.value.resolution = "720p";
  page.params.value.duration = "21";
  assert.match(page.parameterProblem.value, /20 秒/);
  page.clearAutoMode();
  page.params.value.mode = "edit";
  check(page, [video], "edit");
  page.params.value.duration = "20";
  for (const mode of ["first-last", "keyframes"]) {
    page.params.value.mode = mode;
    page.setFiles([image, second]);
    assert.equal(page.ready.value, false);
  }
  page.params.value.quality = "standard";
  check(page, [image, second], "keyframes");
  page.setFiles([image]);
  assert.equal(page.ready.value, false);
  page.params.value.mode = "extend";
  check(page, [video], "extend");
  page.setFiles([image, video]);
  assert.equal(page.ready.value, false);
  page.params.value.keep_original_audio = true;
  assert.match(page.parameterProblem.value, /保留原声/);
  page.params.value.mode = "reference";
  check(page, [video], "reference");
  page.setFiles([image]);
  assert.match(page.parameterProblem.value, /保留原声/);
});

test("the aggregate cap and single source clip limit are applied to the matching models only", () => {
  for (const [id, limit] of [
    ["kling-v4", 15],
    ["magi-2", 17],
  ]) {
    const model = card("video", ["reference"], id);
    model.file_inputs.max_files = 18;
    model.file_inputs.roles.forEach((r, i) => (r.max_count = [10, 3, 5][i]));
    const page = form(model);
    const all = [
      ...many(image, 10),
      ...many(video, 3, 30),
      ...many(audio, 5, 40),
    ];
    check(page, all.slice(0, limit), "reference");
    page.setFiles(all);
    assert.equal(page.ready.value, false);
    assert.equal(page.pickerRules.value.max_files, limit);
  }
  for (const id of ["seedance-2-0-official", "seedance-2-5"]) {
    const model = card("video", ["reference", "extend"], id);
    model.file_inputs.roles[1].max_count = 2;
    const page = form(model);
    page.clearAutoMode();
    page.params.value.mode = "extend";
    check(page, [video], "extend");
    page.setFiles(many(video, 2));
    assert.equal(page.ready.value, false);
    page.params.value.mode = "reference";
    assert.equal(page.ready.value, true);
  }
});

function fileControls(t, model) {
  const page = form(model);
  const filename = "FileInputs.vue";
  const descriptor = parse(readFileSync(new URL(filename, source), "utf8"), {
    filename,
  }).descriptor;
  const compiled = compileScript(descriptor, { id: filename });
  const script = ts.transpileModule(compiled.content, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;
  const dependencies = {
    vue: { ...vue, onBeforeUnmount: (cleanup) => t.after(cleanup) },
    "./file-inputs": files,
    "./hidata-compat": { hiDataApi: false },
    "./api": {
      api: {
        async upload(_, file) {
          if (file.name === "bad") throw new Error("上传失败");
          return { file_id: Number(file.name), type: "image", name: file.name };
        },
      },
      humanError: (error) => error.message,
    },
  };
  const module = {};
  new Function("require", "exports", script)((id) => dependencies[id], module);
  const fields = module.default.setup(
    {
      app: "app",
      get rules() {
        return page.pickerRules.value;
      },
      get files() {
        return page.files.value;
      },
      get mode() {
        return page.input.value.parameters.mode;
      },
      get autoVideoModes() {
        return page.autoVideoModes.value;
      },
    },
    {
      expose() {},
      emit(event, value) {
        if (event === "update:files") page.setFiles(value);
        if (event === "busy") page.uploading.value = value;
      },
    },
  );
  return {
    page,
    fields,
    async upload(...ids) {
      await fields.upload(
        ids.map((id) => new File(["image"], String(id), { type: "image/png" })),
      );
      await vue.nextTick();
    },
  };
}

test("Muse picker limits extension and director roles without changing the catalog", async (t) => {
  const model = museCard();
  const { page, fields, upload } = fileControls(t, model);
  check(page, [video], "extend");
  await vue.nextTick();
  assert.equal(fields.capacity.value, 2);
  assert.equal(fields.slots.value.length, 1);
  await upload(1);
  assert.equal(fields.slots.value.length, 0);
  assert.deepEqual(page.input.value.input_files, [video, image]);
  page.params.value.mode = "director";
  page.clearAutoMode();
  check(page, [], "director");
  await vue.nextTick();
  assert.equal(fields.capacity.value, 6);
  assert.equal(fields.slots.value.length, 6);
  assert.deepEqual(
    fields.availableRoles.value.map((r) => r.type),
    ["image"],
  );
  assert.equal(model.file_inputs.roles[0].max_count, 9);
  assert.equal(model.file_inputs.max_files, 10);
});

test("a manually chosen Kling first frame can be followed by reference images", async (t) => {
  const model = card(
    "video",
    ["first-frame", "first-last", "reference"],
    "kling-v4",
  );
  model.file_inputs.roles[0].max_count = 10;
  model.file_inputs.max_files = 12;
  const { page, fields, upload } = fileControls(t, model);
  page.params.value.mode = "first-frame";
  page.clearAutoMode();
  await vue.nextTick();
  assert.equal(fields.capacity.value, 10);
  assert.match(fields.hint.value, /参考图/);
  assert.deepEqual(
    fields.availableRoles.value.map((r) => r.type),
    ["image"],
  );
  await upload(1, 2);
  assert.equal(page.ready.value, true);
  assert.equal(page.input.value.parameters.mode, "first-frame");
  assert.deepEqual(page.input.value.input_files, [image, second]);
  assert.equal(fields.slots.value.length, 8);
});

test("the picker keeps adding tail frames and references up to the published limit", async (t) => {
  const { page, fields, upload } = fileControls(
    t,
    card("video", ["first-frame", "first-last", "reference"]),
  );
  await upload(1);
  assert.equal(page.input.value.parameters.mode, "first-frame");
  assert.equal(fields.slots.value.length, 3);
  assert.match(fields.hint.value, /尾帧/);
  await upload(2);
  assert.equal(page.input.value.parameters.mode, "first-last");
  assert.match(fields.hint.value, /参考素材/);
  await upload(3);
  assert.equal(page.input.value.parameters.mode, "reference");
  assert.equal(fields.slots.value.length, 1);
  await upload(4, 5);
  assert.deepEqual(
    page.files.value.map((file) => file.file_id),
    [1, 2, 3],
  );
  assert.match(fields.error.value, /最多/);
});

test("frame-only models and manually selected modes retain hard image limits", async (t) => {
  for (const [modes, manual, count] of [
    [["first-frame"], undefined, 1],
    [["first-frame", "first-last"], undefined, 2],
    [["first-frame", "first-last", "reference"], "first-frame", 1],
    [["first-frame", "first-last", "reference"], "first-last", 2],
  ]) {
    const model = card("video", modes);
    model.file_inputs.roles = model.file_inputs.roles.slice(0, 1);
    const { page, fields, upload } = fileControls(t, model);
    if (manual) {
      page.params.value.mode = manual;
      page.clearAutoMode();
      await vue.nextTick();
    }
    assert.equal(fields.capacity.value, count);
    for (let id = 1; id <= count; id++) await upload(id);
    assert.equal(fields.slots.value.length, 0);
    assert.equal(page.ready.value, true);
  }
});

test("failed batches leave all prior files and their mode unchanged", async (t) => {
  const { page, fields, upload } = fileControls(
    t,
    card("video", ["first-frame", "first-last", "reference"]),
  );
  await upload(1, "bad", 3);
  assert.equal(page.input.value.input_files, undefined);
  assert.equal(page.input.value.parameters.mode, "text-to-video");
  assert.match(fields.error.value, /均未添加/);
  await upload(1);
  await upload(2, "bad");
  assert.deepEqual(page.input.value.input_files, [image]);
  assert.equal(page.input.value.parameters.mode, "first-frame");
  assert.match(fields.error.value, /均未添加/);
});

test("named frames cannot mix with video, while history retains image and video reference roles", async () => {
  const frame = { role: "first_frame", file_id: 10 };
  const ref = { role: "reference_image", file_id: 11 };
  const clip = { role: "reference_video", file_id: 12 };
  const rules = {
    min_files: 0,
    max_files: 10,
    roles: [
      { role: frame.role, type: "image", max_count: 1 },
      { role: ref.role, type: "image", max_count: 3 },
      { role: clip.role, type: "video", max_count: 2 },
    ],
  };
  assert.deepEqual(files.uploadSlots(rules, [frame], rules.roles[2]), []);
  assert.deepEqual(files.uploadSlots(rules, [clip], rules.roles[0]), []);
  const model = {
    id: "doubao-seedance-2-5-260628",
    modality: "video",
    file_inputs: rules,
    parameters: { omni_reference_task_type: {} },
    defaults: {},
  };
  const request = {
    model: model.id,
    prompt: "保持主体",
    input_files: [clip, ref],
    parameters: { omni_reference_task_type: "edit" },
  };
  const page = form(model, request);
  await vue.nextTick();
  assert.deepEqual(page.input.value, request);
  assert.equal(page.ready.value, true);
  page.setFiles([frame, clip]);
  assert.equal(page.ready.value, false);
  page.setFiles([ref]);
  assert.equal(page.ready.value, false);
  assert.match(page.parameterProblem.value, /参考视频/);
});

test("Seedance scalar form and JSON keep explicit false, zero and the same prompt", () => {
  const parameters = {
    resolution: { type: "string", enum: ["480p", "720p"] },
    duration: { type: "integer", enum: [-1, 4, 5] },
    ratio: { type: "string", enum: ["adaptive", "1:1"] },
    generate_audio: { type: "boolean" },
    return_last_frame: { type: "boolean" },
    watermark: { type: "boolean" },
    priority: { type: "integer", minimum: 0, maximum: 9 },
    seed: { type: "integer", minimum: -1 },
    callback_url: { type: "string", format: "uri", maxLength: 2048 },
  };
  const model = {
    id: "doubao-seedance-2-5-260628",
    modality: "video",
    defaults: { resolution: "720p", generate_audio: true, duration: -1 },
    parameters,
    input_schema: { type: "object", properties: parameters, additionalProperties: false },
  };
  const page = form(model);
  const values = {
    resolution: "480p", duration: 4, ratio: "1:1", generate_audio: false,
    return_last_frame: true, watermark: false, priority: 0, seed: 0,
  };
  assert.equal(page.jsonMode.value, false);
  page.prompt.value = "纸船";
  Object.assign(page.params.value, values, { callback_url: "" });
  const expected = { model: model.id, prompt: "纸船", parameters: values };
  assert.deepEqual(page.input.value, expected);
  page.selectParameterMode(true);
  assert.deepEqual(JSON.parse(page.parameterJson.value), values);
  assert.deepEqual(page.input.value, expected);
  page.selectParameterMode(false);
  assert.deepEqual(page.input.value, expected);
  assert.equal(json.requiresParameterJson({ properties: {
    callback_url: { ...parameters.callback_url, oneOf: [{ const: "test" }] },
  } }), true);
});

test("Seedance prices visible defaults, preserves choices across modes and validates JSON", () => {
  const model = {
    id: "doubao-seedance-2-5-260628", modality: "video",
    defaults: { ratio: "adaptive", duration: -1, generate_audio: true, resolution: "720p" },
    parameters: Object.fromEntries(["ratio", "duration", "generate_audio", "resolution",
      "output_format", "return_last_frame", "omni_reference_task_type", "draft", "seed"].map(k => [k, {}])),
    file_inputs: { min_files: 0, max_files: 3, roles: [
      { role: "first_frame", type: "image", max_count: 1 },
      { role: "reference_video", type: "video", max_count: 1 },
    ] },
  };
  const page = form(model);
  const parameters = () => page.input.value.parameters;
  assert.equal(page.seedancePanel.value, true);
  assert.deepEqual(parameters(), { resolution: "720p", duration: 5, ratio: "16:9",
    output_format: "mp4", generate_audio: true, return_last_frame: false });
  page.params.value.ratio = "9:16";
  page.params.value.duration = 6;
  page.setFiles([{ file_id: 11, role: "first_frame" }]);
  assert.equal(parameters().ratio, "adaptive");
  page.setFiles([]);
  assert.equal(parameters().ratio, "9:16");
  page.params.value.omni_reference_task_type = "edit";
  assert.equal(page.ready.value, false);
  page.setFiles([{ file_id: 12, role: "reference_video" }]);
  assert.equal(page.ready.value, true);
  assert.equal(parameters().duration, -1);
  assert.equal(parameters().ratio, "adaptive");
  page.params.value.omni_reference_task_type = "extend";
  assert.equal(parameters().duration, 6);
  page.selectParameterMode(true);
  page.parameterJson.value = JSON.stringify({ ...parameters(), ratio: "1:1" });
  assert.equal(page.ready.value, false);
  assert.equal(parameters().ratio, "1:1");
  page.parameterJson.value = '{"duration":4}';
  assert.equal(page.ready.value, false);
  page.selectParameterMode(false);
  page.setFiles([]);
  page.resetForm();
  page.params.value.draft = true;
  assert.equal(parameters().resolution, "480p");
  page.params.value.draft = false;
  assert.equal(parameters().resolution, "720p");
  page.params.value.draft_task_id = "GT_DRAFT";
  page.params.value.resolution = "1080p";
  assert.deepEqual(parameters(), { resolution: "1080p", output_format: "mp4",
    return_last_frame: false, draft_task_id: "GT_DRAFT" });
});
