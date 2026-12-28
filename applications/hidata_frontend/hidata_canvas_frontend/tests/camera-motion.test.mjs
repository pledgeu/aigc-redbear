import test from "node:test";
import assert from "node:assert/strict";
import {
  cameraMotions,
  applyCameraMotion,
  compactCameraMotionPrompt,
  expandCameraMotionPrompt,
} from "../src/features/canvas/model/camera-motion.ts";
import { cameraMotionPose } from "../src/features/canvas/model/camera-motion-preview.ts";
test("48 motions have finite original preview trajectories", () => {
  assert.equal(cameraMotions.length, 48);
  assert.equal(new Set(cameraMotions.map((m) => m.id)).size, 48);
  for (const m of cameraMotions)
    for (const t of [0, 0.25, 0.5, 0.75, 1]) {
      const p = cameraMotionPose(m.id, t);
      assert.ok(
        [...p.position, ...p.target, p.fov, p.roll].every(Number.isFinite),
      );
    }
});
test("tag replaces previous movement, keeps scene, hides instructions and is idempotent", () => {
  const scene = "机器人沿着海边小路前进。";
  const first = applyCameraMotion(scene, cameraMotions[1]);
  assert.equal(first, "@{指令:运镜:镜头跟随拍摄}\n" + scene);
  assert.ok(!first.includes(cameraMotions[1].prompt));
  const next = applyCameraMotion(first, cameraMotions[13]);
  assert.equal((next.match(/@\{指令:运镜:/g) || []).length, 1);
  assert.ok(next.endsWith(scene));
  assert.equal(applyCameraMotion(next, cameraMotions[13]), next);
});
test("legacy instructions compact to a chip", () => {
  assert.equal(
    compactCameraMotionPrompt(
      "场景。\n【运镜要求】跟随拍摄：详细提示词【运镜结束】",
    ),
    "场景。\n@{指令:运镜:镜头跟随拍摄}",
  );
});
test("execution expands a present tag, supports custom snapshots and respects deletion", () => {
  const custom = {
    id: "custom-1",
    name: "升高后拉远",
    prompt: "相机先垂直升高，再缓慢向后移动。",
  };
  assert.ok(
    expandCameraMotionPrompt("主体。【运镜：镜头跟随拍摄】").includes(
      cameraMotions[1].prompt,
    ),
  );
  assert.ok(
    expandCameraMotionPrompt("主体。【运镜：镜头升高后拉远】", custom).includes(
      custom.prompt,
    ),
  );
  assert.equal(expandCameraMotionPrompt("主体。", custom), "主体。");
});
test("dolly and optical zoom are distinct, fixed camera stays fixed, vertigo preserves scale", () => {
  const p = (id, t) => cameraMotionPose(`motion-${id}`, t);
  assert.deepEqual(p(1, 0).position, p(1, 1).position);
  assert.deepEqual(p(15, 0).position, p(15, 1).position);
  assert.ok(p(15, 1).fov < p(15, 0).fov);
  assert.ok(p(13, 1).position[2] < p(13, 0).position[2]);
  assert.equal(p(13, 0).fov, p(13, 1).fov);
  const size = (p) => 1 / (p.position[2] * Math.tan((p.fov * Math.PI) / 360));
  assert.ok(Math.abs(size(p(17, 0)) - size(p(17, 1))) < 1e-10);
});
test("editor renders only chip while actual run payload expands full instruction", async () => {
  const { createServer } = await import("vite");
  const server = await createServer({
    root: new URL("..", import.meta.url).pathname,
    configFile: false,
    envDir: false,
    appType: "custom",
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true, ws: false },
  });
  try {
    const { createPromptDocumentRenderer, parseCanvasPrompt } =
      await server.ssrLoadModule(
        "/src/features/canvas/model/prompt-document.ts",
      );
    const { buildCanvasRunNodePayload } = await server.ssrLoadModule(
      "/src/features/canvas/model/workflow-payload.ts",
    );
    const motion = cameraMotions[1],
      token = applyCameraMotion("机器人沿海岸行走。", motion);
    const renderer = createPromptDocumentRenderer({
      resolveMentionItem: () => null,
      resolveSkill: () => undefined,
      selectedSkillToken: () => "",
    });
    const html = renderer.promptToEditorHtml(token);
    assert.match(html, /canvas-prompt-command is-motion/);
    assert.match(html, /镜头跟随拍摄/);
    assert.ok(!html.includes(motion.prompt));
    const node = {
      id: "v1",
      type: "video",
      name: "测试",
      inputs: { prompt: token },
      outputs: {},
      config: { model: "doubao-seedance-2-5" },
      data: { cameraMotion: motion },
      status: "idle",
    };
    const inputs = (n) => ({
      ...n.inputs,
      prompt: expandCameraMotionPrompt(
        parseCanvasPrompt(n.inputs.prompt, () => undefined).cleanPrompt,
        n.data.cameraMotion,
      ),
    });
    const ctx = {
      title: "test",
      zoom: 1,
      panX: 0,
      panY: 0,
      nodes: [node],
      edges: [],
      getVideoEffectiveMode: () => "text_to_video",
      buildVideoReferencePayload: () => ({}),
      buildNodeExecutionInputs: inputs,
    };
    assert.ok(
      buildCanvasRunNodePayload(node, ctx).nodes[0].inputs.prompt.includes(
        motion.prompt,
      ),
    );
    node.inputs.prompt = "机器人沿海岸行走。";
    assert.ok(
      !buildCanvasRunNodePayload(node, ctx).nodes[0].inputs.prompt.includes(
        motion.prompt,
      ),
    );
  } finally {
    await server.close();
  }
});
test("generated result nodes preserve custom motion snapshots for reruns", async () => {
  const { createCanvasGenerationResults } =
    await import("../src/features/canvas/model/generation-result-controller.ts");
  const motion = {
    id: "custom-saved",
    name: "海边上升",
    prompt: "从低机位向上抬升，保持机器人居中。",
  };
  const source = {
    id: "source",
    type: "video",
    x: 0,
    y: 0,
    inputs: { prompt: applyCameraMotion("机器人。", motion) },
    outputs: {},
    config: {},
    data: { cameraMotion: motion },
    status: "idle",
  };
  const controller = createCanvasGenerationResults({
    createId: () => "result",
    graph: {
      sizeOf: () => ({ width: 600, height: 300 }),
      createNode: (type, x, y, extra) => ({ type, x, y, ...extra }),
      appendResult() {},
      outgoingTargets: () => [],
      propagate() {},
    },
    editor: {
      isSelected: () => false,
      selectResult() {},
      refresh() {},
      setTextPrompt() {},
    },
    saveLocalState() {},
    lockOutsideMask() {},
  });
  const result = controller.createGeneratedResultNode(source, {
    status: "succeeded",
    video_url: "https://example.test/result.mp4",
  });
  assert.deepEqual(result.data.cameraMotion, motion);
  assert.notEqual(result.data.cameraMotion, motion);
  assert.equal(result.inputs.prompt, source.inputs.prompt);
});
