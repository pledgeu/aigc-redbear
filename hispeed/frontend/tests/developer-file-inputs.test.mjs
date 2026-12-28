import assert from "node:assert/strict";
import test from "node:test";
import {
  compatibleFiles,
  fileInputProblems,
  fileRoleLabel,
  historyFiles,
  materialId,
  requiredFileGroups,
  uploadSlots,
} from "../src/pages/developers/file-inputs.ts";

const rules = {
  min_files: 1,
  max_files: 4,
  roles: [
    { role: "input_video", type: "video", required: false, max_count: 1 },
    { role: "reference_video", type: "video", required: false, max_count: 2 },
    { role: "reference_audio", type: "audio", required: false, max_count: 1 },
  ],
  required_groups: [["input_video", "reference_video"]],
};
test("new video roles have clear Chinese names, and published labels take precedence", () => {
  assert.equal(
    fileRoleLabel(
      { roles: [{ role: "supplier_images", label: "images" }] },
      "supplier_images",
    ),
    "参考图片",
  );
  assert.equal(fileRoleLabel(rules, "input_video"), "输入视频");
  assert.equal(fileRoleLabel(rules, "reference_video"), "参考视频");
  assert.equal(
    fileRoleLabel(
      { ...rules, roles: [{ ...rules.roles[0], label: "待编辑视频" }] },
      "input_video",
    ),
    "待编辑视频",
  );
});
test("audio alone cannot satisfy a required video alternative before a quote or submit", () => {
  const files = [{ file_id: 1, role: "reference_audio" }];
  assert.deepEqual(requiredFileGroups(rules, files), [
    { labels: "输入视频 / 参考视频", satisfied: false },
  ]);
  assert.ok(
    fileInputProblems(rules, files).some((message) =>
      message.includes("输入视频 / 参考视频"),
    ),
  );
  assert.deepEqual(
    fileInputProblems(rules, [...files, { file_id: 2, role: "input_video" }]),
    [],
  );
  assert.deepEqual(
    fileInputProblems(rules, [
      ...files,
      { file_id: 2, role: "reference_video" },
    ]),
    [],
  );
});
test("empty, excessive, duplicate, unsupported and overfilled role inputs are rejected", () => {
  assert.ok(fileInputProblems(rules, []).length);
  assert.ok(
    fileInputProblems(rules, [
      { file_id: 1, role: "input_video" },
      { file_id: 2, role: "input_video" },
    ]).length,
  );
  assert.ok(
    fileInputProblems(rules, [
      { file_id: 1, role: "input_video" },
      { file_id: 1, role: "reference_video" },
    ]).length,
  );
  assert.ok(fileInputProblems(rules, [{ file_id: 1, role: "unknown" }]).length);
  assert.ok(
    fileInputProblems(
      rules,
      Array.from({ length: 5 }, (_, i) => ({
        file_id: i,
        role: "reference_video",
      })),
    ).length,
  );
});
test("legacy optional media and text-only schemas keep their existing behavior", () => {
  assert.deepEqual(
    fileInputProblems(
      {
        min_files: 0,
        max_files: 1,
        roles: [{ role: "reference_audio", max_count: 1, required: false }],
      },
      [],
    ),
    [],
  );
  assert.deepEqual(fileInputProblems(undefined, []), []);
  assert.deepEqual(
    fileInputProblems({ min_files: 0, max_files: 0, roles: [] }, []),
    [],
  );
});

test("image edit and video modes require the matching number of real images", () => {
  const modeRules = {
    min_files: 0,
    max_files: 4,
    roles: [
      { role: "supplier_images", type: "image", max_count: 3, required: false },
      { role: "supplier_audios", type: "audio", max_count: 1, required: false },
    ],
  };
  const first = { file_id: 1, role: "supplier_images" };
  const last = { file_id: 2, role: "supplier_images" };
  const audio = { file_id: 3, role: "supplier_audios" };
  assert.ok(fileInputProblems(modeRules, [], "image-edit").length);
  assert.ok(fileInputProblems(modeRules, [audio], "first-frame").length);
  assert.ok(fileInputProblems(modeRules, [first], "first-last").length);
  assert.ok(fileInputProblems(modeRules, [first, last], "first-frame").length);
  assert.deepEqual(fileInputProblems(modeRules, [first], "image-edit"), []);
  assert.deepEqual(fileInputProblems(modeRules, [first], "first-frame"), []);
  assert.deepEqual(
    fileInputProblems(modeRules, [first, last], "first-last"),
    [],
  );
  assert.deepEqual(fileInputProblems(modeRules, [], "text-to-image"), []);
});

test("a model switch keeps only compatible roles and respects frame capacity", () => {
  const first = { role: "first_frame", type: "image", max_count: 1 };
  const last = { role: "last_frame", type: "image", max_count: 1 };
  const ref = { role: "reference_image", type: "image", max_count: 3 };
  const rules = { min_files: 0, max_files: 3, roles: [first, last, ref] };
  const pair = [
    { file_id: 1, role: first.role },
    { file_id: 2, role: last.role },
  ];
  assert.deepEqual(uploadSlots(rules, [], first, "first-last"), [first, last]);
  assert.deepEqual(uploadSlots(rules, [], first, "first-frame"), [first]);
  assert.deepEqual(uploadSlots(rules, [], last), []);
  assert.deepEqual(uploadSlots(rules, pair, ref), []);
  assert.deepEqual(
    compatibleFiles(rules, rules, pair, "first-frame"),
    pair.slice(0, 1),
  );
  assert.deepEqual(compatibleFiles(rules, rules, pair, "first-last"), pair);
  assert.deepEqual(compatibleFiles(rules, undefined, pair), []);
  assert.deepEqual(
    compatibleFiles(
      rules,
      { ...rules, roles: [{ ...first, type: "video" }] },
      pair,
    ),
    [],
  );
  const generic = { role: "supplier_images", type: "image", max_count: 4 };
  const genericRules = { ...rules, roles: [generic] };
  assert.equal(uploadSlots(genericRules, [], generic, "first-last").length, 2);
  assert.equal(uploadSlots(genericRules, [], generic, "first-frame").length, 1);
  assert.equal(
    uploadSlots(genericRules, [], generic, "multi-reference").length,
    3,
  );
});

test("legacy picker drops archived, failed, mismatched or duplicate outputs", () => {
  const row = {
    task_id: "GT1",
    status: "succeeded",
    outputs: [
      { file_id: 7, type: "image" },
      { file_id: "7", type: "image" },
      { file_id: 8, type: "audio" },
      { file_id: "1e2", type: "image" },
      { file_id: 0, type: "image" },
      { file_id: 1.2, type: "image" },
    ],
  };
  const items = historyFiles(
    "a/b",
    [
      row,
      { ...row, task_id: "GT2", archived: true },
      { ...row, task_id: "GT3", status: "failed" },
      { ...row, task_id: "../root" },
    ],
    "image",
  );
  assert.equal(items.length, 1);
  assert.equal(
    items[0].url,
    "/api/developers/applications/a%2Fb/generations/GT1/outputs/7",
  );
});

test("material references accept only identifiers and exact application-local paths", () => {
  const origin = "https://example.org";
  const path = "/api/developers/applications/current/files/123";
  for (const value of [
    "123",
    "asset://123",
    path,
    origin + path + "/download",
    origin + "/api/developers/applications/current/generations/GT1/outputs/123",
  ])
    assert.equal(materialId(value, "current", origin), 123);
  for (const value of [
    "",
    "-1",
    "0",
    "1.5",
    "1e2",
    "9007199254740992",
    "asset://../123",
    path.replace("current", "other"),
    path + "?token=secret",
    path + "/../123",
    "https://other.example" + path,
    "//example.org" + path,
    origin + ".example" + path,
    origin + "@other.example" + path,
    "file:///123",
    "http://127.0.0.1" + path,
  ])
    assert.equal(materialId(value, "current", origin), undefined);
});
