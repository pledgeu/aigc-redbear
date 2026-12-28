import assert from "node:assert/strict";
import test from "node:test";
import { ref, nextTick } from "vue";
import { registerSourceHooks } from "./support/sourceHooks.ts";
const hooks = registerSourceHooks();
test.after(() => hooks.deregister());
const { createCanvasEdgePresentation } =
  await import("../src/features/canvas/model/edge-presentation.ts");
const { createCanvasNodeQuote } =
  await import("../src/features/canvas/model/node-quote.ts");
const { createCanvasModelParameters } =
  await import("../src/features/canvas/model/model-parameters.ts");

test("diagonal offscreen curves and hidden endpoints do not create clickable ghost paths", () => {
  const nodes = ref<any[]>([
    { id: "a", x: -6000, y: 1500 },
    { id: "b", x: 2500, y: -8500 },
    { id: "c", x: 100, y: 500, data: { hiddenFromCanvas: true } },
    { id: "d", x: 600, y: 500 },
  ]);
  const edges = ref<any[]>([
    { id: "diagonal", source: "a", target: "b" },
    { id: "hidden", source: "c", target: "d" },
  ]);
  const panX = ref(0);
  const view = createCanvasEdgePresentation({
    nodes, edges, zoom: ref(1), panX, panY: ref(0),
    size: ref({ width: 1000, height: 900 }),
    port: (n) => ({ x: n.x, y: n.y }),
  });
  assert.deepEqual(view.visibleEdges.value, []);
  nodes.value[2].data.hiddenFromCanvas = false;
  const visible = view.visibleEdges.value;
  assert.deepEqual(visible.map(v => v.edge.id), ["hidden"]);
  panX.value = 10;
  assert.equal(view.visibleEdges.value, visible);
  nodes.value[1].y = -200;
  assert.deepEqual(view.visibleEdges.value.map(v => v.edge.id), ["diagonal", "hidden"]);
});

test("edge culling retains a crossing curve and reuses geometry during panning", () => {
  const nodes = ref<any[]>([
    { id: "a", x: -1000, y: 50 },
    { id: "b", x: 2000, y: 50 },
    { id: "c", x: 8000, y: 50 },
  ]);
  const edges = ref<any[]>([
    { id: "cross", source: "a", target: "b" },
    { id: "far", source: "b", target: "c" },
  ]);
  let reads = 0;
  const panX = ref(0);
  const view = createCanvasEdgePresentation({
    nodes,
    edges,
    zoom: ref(1),
    panX,
    panY: ref(0),
    size: ref({ width: 1000, height: 900 }),
    port: (n) => {
      reads++;
      return { x: n.x, y: n.y };
    },
  });
  assert.deepEqual(
    view.visibleEdges.value.map((v) => v.edge.id),
    ["cross"],
  );
  const initialReads = reads;
  panX.value = 20;
  assert.equal(view.visibleEdges.value[0]!.edge.id, "cross");
  assert.equal(reads, initialReads);
  nodes.value[1].y = 250;
  assert.match(view.visibleEdges.value[0]!.path, /250/);
  assert.equal(reads, initialReads + 4);
  edges.value = [];
  assert.deepEqual(view.visibleEdges.value, []);
});

test("Vidu keeps the catalog 540p value through normalization", () => {
  const controls = createCanvasModelParameters({
    enabledModels: ref<any[]>([
      {
        code: "vidu-q3-pro-t2v",
        capabilities: { resolutions: ["540p", "720p", "1080p"] },
      },
    ]),
    getVideoReferenceItems: () => [],
    getEffectiveVideoInputUrls: () => [],
    getVideoEffectiveMode: () => "text_to_video",
    normalizeReferences: () => [],
  });
  for (const resolution of ["540p", "720p", "1080p"]) {
    const node: any = {
      type: "video",
      config: { model: "vidu-q3-pro-t2v", resolution },
      inputs: {},
    };
    controls.ensureCompatibleNodeResolution(node);
    assert.equal(node.config.resolution, resolution);
  }
});

test("late quote responses cannot overwrite changed inputs and expired quotes are refreshed", async () => {
  let resolveFirst: any,
    count = 0;
  const quote = (point: number, ms = 60_000) => ({
    quoted_point: point,
    expires_at: new Date(Date.now() + ms).toISOString(),
  });
  const controller = createCanvasNodeQuote(async (payload) => {
    count++;
    if (payload === "first")
      return new Promise((resolve) => {
        resolveFirst = resolve;
      });
    return quote(34);
  });
  const first = controller.load("2k", "first");
  assert.equal(
    await controller.load("1k", "second").then((r) => r.quoted_point),
    34,
  );
  resolveFirst(quote(56));
  await first;
  await nextTick();
  assert.equal(controller.current("1k")?.quoted_point, 34);
  assert.equal(controller.current("2k"), undefined);
  await controller.load("1k", "second");
  assert.equal(count, 2);
  controller.state.value.quote!.expires_at = new Date(
    Date.now() - 1,
  ).toISOString();
  await controller.load("1k", "second");
  assert.equal(count, 3);
  controller.dispose();
});
