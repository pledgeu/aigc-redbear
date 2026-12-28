import assert from "node:assert/strict";
import test from "node:test";
import {
  fileInputProblems,
  fileRoleLabel,
  requiredFileGroups,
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
