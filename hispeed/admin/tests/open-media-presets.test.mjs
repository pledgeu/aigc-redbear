import test from "node:test";
import assert from "node:assert/strict";
import {
  connectionPreset,
  publicationPreset,
} from "../src/pages/open-platform/media-presets.ts";

test("Token6688 music uses its own fields and a constrained instrumental default", () => {
  const connection = connectionPreset("token6688_v1", "text_to_audio");
  assert.equal(connection.prompt_field, "prompt");
  assert.deepEqual(connection.parameter_map, {
    music_mode: "mode",
    music_style: "style",
    music_title: "title",
    duration: "duration",
  });
  const publication = publicationPreset({
    protocol: "token6688_v1",
    task_type: "text_to_audio",
    parameter_map: connection.parameter_map,
  });
  assert.deepEqual(publication.defaults, {
    music_mode: "instrumental",
    duration: 10,
  });
  assert.deepEqual(publication.parameters.duration.enum, [10]);
  assert.equal("speaker" in publication.parameters, false);
});

test("WaveSpeed voice and video presets keep their published field mapping", () => {
  const voice = connectionPreset("wavespeed_v3", "text_to_audio");
  assert.equal(voice.prompt_field, "text");
  assert.deepEqual(voice.parameter_map, { speaker: "voice_id" });
  assert.deepEqual(
    publicationPreset({
      task_type: "text_to_audio",
      parameter_map: voice.parameter_map,
    }),
    { parameters: { speaker: { type: "string" } }, defaults: {} },
  );
  const video = connectionPreset("wavespeed_v3", "image_to_video");
  assert.equal(video.prompt_field, "prompt");
  assert.deepEqual(
    publicationPreset({
      task_type: "image_to_video",
      parameter_map: video.parameter_map,
    }),
    {
      parameters: { duration: { type: "integer", enum: [5] } },
      defaults: { duration: 5 },
    },
  );
});
