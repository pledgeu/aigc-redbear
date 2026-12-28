import test, { after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";
let moduleServer;
function modules() {
  return (moduleServer ||= createServer({
    configFile: false,
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true },
    appType: "custom",
  }));
}
after(async () => {
  if (moduleServer) await (await moduleServer).close();
});
import {
  newDirectorScene,
  readDirectorScene,
  directorPrompt,
} from "../src/features/canvas/model/director-studio.ts";
import { createCanvasPersistence } from "../src/features/canvas/model/workflow-persistence.ts";

test("scene round trip bounds imported data and keeps identity references aligned", () => {
  const scene = newDirectorScene();
  scene.objects.forEach((item) => {
    item.referenceUrl = "/identity.png";
  });
  assert.deepEqual(readDirectorScene(JSON.parse(JSON.stringify(scene))), scene);
  const persistence = createCanvasPersistence((value) => String(value || ""));
  assert.deepEqual(
    readDirectorScene(persistence.compactPersistedValue(scene)),
    scene,
  );
  assert.deepEqual(
    persistence.compactPersistedValue([0, false, "blob:removed", 2]),
    [0, false, 2],
  );
  assert.equal(directorPrompt(scene).match(/参考图 2 对应/g).length, 2);
  scene.objects[0].position = [Infinity, -999, "invalid"];
  scene.objects[0].scale = -1;
  scene.objects[0].referenceUrl = "javascript:alert(1)";
  scene.objects[1].id = scene.objects[0].id;
  const clean = readDirectorScene(scene);
  assert.deepEqual(clean.objects[0].position, [-2, -100, 0]);
  assert.equal(clean.objects[0].scale, 0.1);
  assert.equal(clean.objects[0].referenceUrl, "");
  assert.notEqual(clean.objects[0].id, clean.objects[1].id);
});

test("capture prepares durable canvas nodes and refuses upload completion in another canvas", async () => {
  const server = await modules();
  {
    const { createDirectorController } = await server.ssrLoadModule(
      "/src/features/canvas/model/director-controller.ts",
    );
    let nodes = [],
      allowed = true,
      finishUpload,
      selected = "";
    const controller = createDirectorController({
      nodes: () => nodes,
      active: () => allowed,
      createNode: (type, x, y, extra) => ({
        id: crypto.randomUUID(),
        type,
        x,
        y,
        status: "idle",
        config: {},
        ...extra,
      }),
      upload: () =>
        new Promise((resolve) => {
          finishUpload = resolve;
        }),
      save() {},
      async flush() {},
      center: () => ({ x: 10, y: 20 }),
      select: (id) => {
        selected = id;
      },
    });
    const scene = newDirectorScene();
    scene.objects[0].referenceUrl = "/actor.png";
    const job = controller.publish(new File(["png"], "frame.png"), scene, true);
    finishUpload({ url: "/frame.png" });
    await job;
    assert.equal(nodes.length, 3);
    assert.equal(nodes[0].data.hiddenFromCanvas, true);
    assert.equal(nodes[1].status, "succeeded");
    assert.equal(nodes[2].status, "idle");
    assert.deepEqual(nodes[2].inputs.reference_images, [
      "/frame.png",
      "/actor.png",
    ]);
    assert.equal(selected, nodes[2].id);
    scene.objects[0].name = "changed after snapshot";
    assert.notEqual(
      nodes[0].data.directorStudio.objects[0].name,
      scene.objects[0].name,
    );
    const stale = controller.publish(
      new File(["png"], "frame.png"),
      scene,
      false,
    );
    nodes = [];
    finishUpload({ url: "/stale.png" });
    await assert.rejects(stale, /画布已切换/);
    assert.equal(nodes.length, 0);
    allowed = false;
    assert.throws(() => controller.save(scene), /不可编辑/);
  }
});

test("expanded staging migrates old scenes, bounds crowd cost and renders distinct body proportions", async () => {
  const { newDirectorObject, directorActorCount } =
    await import("../src/features/canvas/model/director-studio.ts");
  const old = newDirectorScene();
  delete old.panorama;
  delete old.groundVisible;
  delete old.objects[0].body;
  delete old.objects[0].dimensions;
  const migrated = readDirectorScene(old);
  assert.equal(migrated.objects[0].body, "standard");
  assert.deepEqual(migrated.objects[0].dimensions, [1, 1, 1]);
  assert.deepEqual(migrated.panorama, { url: "", yaw: 0, intensity: 1 });
  assert.equal(migrated.groundVisible, true);
  migrated.objects = Array.from({ length: 80 }, (_, i) => ({
    ...newDirectorObject("crowd", i),
    crowd: { rows: 999, columns: 999, spacing: -1 },
  }));
  migrated.panorama = {
    url: "data:text/html,unsafe",
    yaw: Infinity,
    intensity: 99,
  };
  const clean = readDirectorScene(migrated);
  assert.equal(directorActorCount(clean.objects), 144);
  assert.equal(clean.objects[0].crowd.spacing, 0.4);
  assert.equal(clean.panorama.url, "");
  assert.equal(clean.panorama.intensity, 3);
  assert.deepEqual(readDirectorScene(clean), clean);
  const server = await modules();
  {
    const { buildDirectorObject } = await server.ssrLoadModule(
      "/src/features/canvas/model/director-geometry.ts",
    );
    const { Box3, Vector3 } = await import("three");
    const actor = newDirectorObject("actor", 0);
    const bounds = (item) =>
      new Box3()
        .setFromObject(buildDirectorObject(item))
        .getSize(new Vector3());
    const standard = bounds(actor),
      child = bounds({ ...actor, body: "child" });
    assert(child.y < standard.y * 0.8);
    const stretched = bounds({ ...actor, dimensions: [2, 1, 1] });
    assert(Math.abs(stretched.x - standard.x * 2) < 1e-6);
    const crowd = buildDirectorObject({
      ...actor,
      kind: "crowd",
      crowd: { rows: 2, columns: 3, spacing: 1.2 },
    });
    assert.equal(crowd.children[0].children.length, 6);
    const running = bounds({ ...actor, pose: "running" });
    assert(running.z > standard.z);
  }
});

test("joint offsets and saved poses survive migration and do not alias copied characters", async () => {
  const { readDirectorJoints, copyDirectorPose } =
    await import("../src/features/canvas/model/director-pose.ts");
  const scene = newDirectorScene();
  delete scene.objects[0].joints;
  delete scene.objects[0].rotationX;
  delete scene.objects[0].rotationZ;
  delete scene.posePresets;
  const migrated = readDirectorScene(scene);
  assert.deepEqual(migrated.objects[0].joints, readDirectorJoints());
  assert.equal(migrated.objects[0].rotation, 25);
  assert.equal(migrated.objects[0].rotationX, 0);
  const actor = migrated.objects[0];
  actor.pose = "thinking";
  actor.joints.head = [15, -30, 0];
  actor.mirrored = true;
  actor.rotationX = 45;
  const pose = copyDirectorPose(actor);
  migrated.posePresets.push({ id: "pose-1", name: "思考回头", ...pose });
  const persistence = createCanvasPersistence((value) => String(value || ""));
  assert.deepEqual(
    readDirectorScene(persistence.compactPersistedValue(migrated)),
    migrated,
  );
  actor.joints.head[0] = 80;
  assert.equal(pose.joints.head[0], 15);
  const bounded = readDirectorJoints({
    head: [Infinity, -1000, "bad"],
    leftElbow: [999, 90, 90],
    unknown: [1, 2, 3],
  });
  assert.deepEqual(bounded.head, [0, -90, 0]);
  assert.deepEqual(bounded.leftElbow, [140, 0, 0]);
  assert.equal(bounded.unknown, undefined);
});

test("articulated pivots preserve segments and carry descendants; all presets have finite geometry", async () => {
  const server = await modules();
  {
    const { buildDirectorObject } = await server.ssrLoadModule(
      "/src/features/canvas/model/director-geometry.ts",
    );
    const { directorPoses } =
      await import("../src/features/canvas/model/director-studio.ts");
    const { Vector3, Box3 } = await import("three");
    const actor = newDirectorScene().objects[0];
    const location = (root, name) => {
      root.updateMatrixWorld(true);
      return root.getObjectByName(name).getWorldPosition(new Vector3());
    };
    const original = buildDirectorObject(actor);
    actor.joints.rightShoulder[0] = -70;
    const raised = buildDirectorObject(actor);
    const distance = (root, a, b) =>
      location(root, a).distanceTo(location(root, b));
    assert(
      Math.abs(
        distance(original, "joint-rightShoulder", "joint-rightElbow") -
          distance(raised, "joint-rightShoulder", "joint-rightElbow"),
      ) < 1e-8,
    );
    assert(
      Math.abs(
        distance(original, "joint-rightElbow", "landmark-rightHand") -
          distance(raised, "joint-rightElbow", "landmark-rightHand"),
      ) < 1e-8,
    );
    assert(
      location(original, "landmark-rightHand").distanceTo(
        location(raised, "landmark-rightHand"),
      ) > 0.3,
    );
    assert(
      location(original, "landmark-leftHand").distanceTo(
        location(raised, "landmark-leftHand"),
      ) < 1e-8,
    );
    actor.joints.rightElbow[0] = -45;
    const bent = buildDirectorObject(actor);
    assert(
      location(raised, "joint-rightElbow").distanceTo(
        location(bent, "joint-rightElbow"),
      ) < 1e-8,
    );
    actor.joints.torso[2] = 30;
    const leaned = buildDirectorObject(actor);
    assert(
      location(bent, "director-head-center").distanceTo(
        location(leaned, "director-head-center"),
      ) > 0.1,
    );
    assert(
      location(bent, "landmark-leftFoot").distanceTo(
        location(leaned, "landmark-leftFoot"),
      ) < 1e-8,
    );
    actor.mirrored = true;
    const mirrored = buildDirectorObject(actor);
    assert(
      Math.abs(
        location(leaned, "landmark-rightHand").x +
          location(mirrored, "landmark-rightHand").x,
      ) < 1e-8,
    );
    for (const pose of directorPoses) {
      const bounds = new Box3().setFromObject(
        buildDirectorObject({ ...actor, pose: pose.id }),
      );
      assert(
        [...bounds.min.toArray(), ...bounds.max.toArray()].every(
          Number.isFinite,
        ),
        pose.id,
      );
      assert(!bounds.isEmpty(), pose.id);
    }
  }
});

test("selection groups persist, copy independently and clean up after ungroup/delete", async () => {
  const { directorSelection, groupDirectorObjects, duplicateDirectorObjects } =
    await import("../src/features/canvas/model/director-selection.ts");
  const scene = newDirectorScene(),
    ids = scene.objects.map((item) => item.id);
  assert.deepEqual(directorSelection(scene, [ids[0]], ids[1], true), ids);
  const before = scene.objects.map((item) => [...item.position]);
  const group = groupDirectorObjects(scene, ids);
  assert.deepEqual(directorSelection(scene, [], ids[0]), ids);
  assert.deepEqual(directorSelection(scene, [], ids[0], false, true), [ids[0]]);
  assert.deepEqual(readDirectorScene(scene), scene);
  const copies = duplicateDirectorObjects(scene, ids);
  assert.equal(copies.length, 2);
  assert.notEqual(scene.objects[2].groupId, group);
  assert.equal(scene.objects[2].groupId, scene.objects[3].groupId);
  assert.deepEqual(
    scene.objects.slice(0, 2).map((item) => item.position),
    before,
  );
  scene.objects = scene.objects.filter((item) => item.id !== ids[0]);
  const normalized = readDirectorScene(scene);
  assert.equal(normalized.objects[0].groupId, "");
  assert.equal(normalized.groups.length, 1);
  normalized.objects[0].locked = true;
  assert.throws(
    () =>
      groupDirectorObjects(
        normalized,
        normalized.objects.map((item) => item.id),
      ),
    /锁定/,
  );
});

test("self-contained GLB loads normalized geometry and rejects remote resources/cycles", async () => {
  const server = await modules();
  const { inspectDirectorGlb, loadDirectorModel, disposeDirectorObject } =
    await server.ssrLoadModule("/src/features/canvas/model/director-model.ts");
  const { Box3, Vector3 } = await import("three");
  const data = new Float32Array([-1, 0, 0, 1, 0, 0, 0, 2, 0]);
  const document = {
    asset: { version: "2.0" },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes: [{ mesh: 0 }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
    buffers: [{ byteLength: data.byteLength }],
    bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: data.byteLength }],
    accessors: [
      {
        bufferView: 0,
        componentType: 5126,
        count: 3,
        type: "VEC3",
        min: [-1, 0, 0],
        max: [1, 2, 0],
      },
    ],
  };
  const make = (json) => {
    let text = JSON.stringify(json);
    text += " ".repeat((4 - (text.length % 4)) % 4);
    const bytes = new TextEncoder().encode(text),
      buffer = new ArrayBuffer(28 + bytes.length + data.byteLength),
      view = new DataView(buffer);
    [0x46546c67, 2, buffer.byteLength, bytes.length, 0x4e4f534a].forEach(
      (n, i) => view.setUint32(i * 4, n, true),
    );
    new Uint8Array(buffer, 20, bytes.length).set(bytes);
    view.setUint32(20 + bytes.length, data.byteLength, true);
    view.setUint32(24 + bytes.length, 0x004e4942, true);
    new Uint8Array(buffer, 28 + bytes.length).set(new Uint8Array(data.buffer));
    return buffer;
  };
  const model = await loadDirectorModel(make(document));
  const bounds = new Box3().setFromObject(model);
  assert(Math.abs(bounds.min.y) < 1e-8);
  assert.equal(bounds.getSize(new Vector3()).y, 2);
  disposeDirectorObject(model);
  assert.throws(
    () =>
      inspectDirectorGlb(
        make({
          ...document,
          buffers: [{ uri: "https://example.com/a.bin", byteLength: 36 }],
        }),
      ),
    /外部资源/,
  );
  assert.throws(
    () => inspectDirectorGlb(make({ ...document, nodes: [{ children: [0] }] })),
    /循环/,
  );
  assert.throws(
    () =>
      inspectDirectorGlb(
        make({ ...document, extensionsUsed: ["KHR_draco_mesh_compression"] }),
      ),
    /压缩/,
  );
  const old = newDirectorScene();
  delete old.groups;
  old.objects.forEach((item) => {
    delete item.groupId;
    delete item.modelUrl;
  });
  assert.equal(readDirectorScene(old).objects[0].groupId, "");
});

test("animation round trip, interpolation, holds and orphan cleanup do not mutate staging", async () => {
  const { setDirectorKey, sampleDirectorAnimation } =
    await import("../src/features/canvas/model/director-animation.ts");
  const scene = newDirectorScene(),
    actor = scene.objects[0];
  actor.rotation = 350;
  setDirectorKey(scene, actor.id, 0, "linear");
  setDirectorKey(scene, "", 0, "linear");
  actor.position = [9, 0, 0];
  actor.rotation = 10;
  scene.camera.lens = 80;
  setDirectorKey(scene, actor.id, 4);
  setDirectorKey(scene, "", 4);
  const source = JSON.stringify(scene);
  const middle = sampleDirectorAnimation(scene, 2);
  assert.equal(middle.objects[0].value.position[0], 4);
  assert.equal(middle.objects[0].value.rotation[1], 0);
  assert.equal(middle.camera.lens, 60);
  assert.equal(JSON.stringify(scene), source);
  assert.deepEqual(readDirectorScene(JSON.parse(source)), scene);
  scene.animation.tracks[0].keys[0].ease = "hold";
  assert.equal(
    sampleDirectorAnimation(scene, 3.9).objects[0].value.position[0],
    -1,
  );
  assert.equal(
    sampleDirectorAnimation(scene, 4).objects[0].value.position[0],
    9,
  );
  assert.equal(
    sampleDirectorAnimation(scene, 60).objects[0].value.position[0],
    9,
  );
  actor.locked = true;
  assert.throws(() => setDirectorKey(scene, actor.id, 2), /未锁定/);
  scene.objects.shift();
  assert.equal(readDirectorScene(scene).animation.tracks.length, 1);
  const invalid = newDirectorScene();
  invalid.animation = {
    duration: Infinity,
    tracks: [
      {
        target: "",
        keys: [
          { time: NaN, value: {} },
          {
            time: 2,
            value: { lens: 999, position: [999, 0, 0] },
            ease: "invalid",
          },
          { time: 2, value: { lens: 20 }, ease: "hold" },
          { time: 99, value: {} },
        ],
      },
      { target: "missing", keys: [{ time: 0, value: {} }] },
    ],
  };
  const clean = readDirectorScene(invalid);
  assert.equal(clean.animation.duration, 6);
  assert.equal(clean.animation.tracks.length, 1);
  assert.equal(clean.animation.tracks[0].keys.length, 1);
  assert.equal(clean.animation.tracks[0].keys[0].value.lens, 20);
});

test("preview video creates a durable video node and uses canvas ownership guard", async () => {
  const { createDirectorController } = await (
    await modules()
  ).ssrLoadModule("/src/features/canvas/model/director-controller.ts");
  let nodes = [],
    finish;
  const io = {
    nodes: () => nodes,
    active: () => true,
    createNode: (type, x, y, extra) => ({
      id: crypto.randomUUID(),
      type,
      x,
      y,
      ...extra,
    }),
    upload: () => new Promise((resolve) => (finish = resolve)),
    save() {},
    async flush() {},
    center: () => ({ x: 0, y: 0 }),
    select() {},
  };
  const controller = createDirectorController(io),
    scene = newDirectorScene();
  const file = new File(["webm"], "preview.webm", { type: "video/webm" });
  const task = controller.publish(file, scene, false);
  finish({ url: "/video.webm" });
  await task;
  assert.equal(nodes[1].type, "video");
  assert.equal(nodes[1].outputs.video_url, "/video.webm");
  assert.equal(nodes[1].data.directorSceneSnapshot.animation.duration, 6);
  const mp4 = controller.publish(
    new File(["mp4"], "preview.mp4", { type: "video/mp4" }),
    scene,
    false,
  );
  finish({ url: "/video.mp4" });
  await mp4;
  assert.equal(nodes[2].type, "video");
  assert.equal(nodes[2].outputs.video_url, "/video.mp4");
  const stale = controller.publish(file, scene, false);
  nodes = [];
  finish({ url: "/stale.webm" });
  await assert.rejects(stale, /画布已切换/);
  assert.equal(nodes.length, 0);
});

test("joint keys and Bezier controls persist and share deterministic sampling", async () => {
  const { setDirectorKey, sampleDirectorAnimation, directorPathPoint } =
    await import("../src/features/canvas/model/director-animation.ts");
  const scene = newDirectorScene(),
    actor = scene.objects[0];
  setDirectorKey(scene, actor.id, 0, "linear");
  actor.position = [3, 0, 0];
  actor.joints.rightShoulder[0] = 90;
  actor.joints.rightElbow[0] = -60;
  setDirectorKey(scene, actor.id, 2);
  const key = scene.animation.tracks[0].keys[0];
  key.path = { out: [1, 0, 2], in: [-1, 0, 2] };
  const clean = readDirectorScene(scene),
    frame = sampleDirectorAnimation(clean, 1).objects[0].value;
  assert.deepEqual(frame.position, [1, 0, 1.5]);
  assert.equal(frame.pose.joints.rightShoulder[0], 45);
  assert.equal(frame.pose.joints.rightElbow[0], -30);
  assert.deepEqual(readDirectorScene(JSON.parse(JSON.stringify(clean))), clean);
  assert.deepEqual(
    directorPathPoint([-1, 0, 0], [3, 0, 0], 0, key.path),
    [-1, 0, 0],
  );
  assert.deepEqual(
    directorPathPoint([-1, 0, 0], [3, 0, 0], 1, key.path),
    [3, 0, 0],
  );
  setDirectorKey(scene, actor.id, 0);
  assert.deepEqual(scene.animation.tracks[0].keys[0].path, key.path);
  const next = clean.animation.tracks[0].keys[1];
  next.value.pose.pose = "sitting";
  assert.equal(
    sampleDirectorAnimation(clean, 1).objects[0].value.pose.pose,
    "standing",
  );
  assert.equal(
    sampleDirectorAnimation(clean, 2).objects[0].value.pose.pose,
    "sitting",
  );
});

test("IK reaches hand/foot targets, preserves limb lengths and bounds unreachable targets", async () => {
  const server = await modules();
  const THREE = await import("three");
  const { buildDirectorObject } = await server.ssrLoadModule(
    "/src/features/canvas/model/director-geometry.ts",
  );
  const { applyDirectorJoints } = await server.ssrLoadModule(
    "/src/features/canvas/model/director-rig.ts",
  );
  const { solveDirectorIK, directorEffectors } = await server.ssrLoadModule(
    "/src/features/canvas/model/director-ik.ts",
  );
  const { readDirectorJoints, directorJointControls } =
    await import("../src/features/canvas/model/director-pose.ts");
  const { disposeDirectorObject } = await server.ssrLoadModule(
    "/src/features/canvas/model/director-model.ts",
  );
  for (const effector of directorEffectors) {
    const actor = newDirectorScene().objects[0];
    actor.mirrored = true;
    const root = buildDirectorObject(actor);
    root.position.set(2, 0, -1);
    root.rotation.y = 0.5;
    root.scale.setScalar(1.3);
    const desired = readDirectorJoints();
    desired[effector.upper] = [-25, 15, 20];
    desired[effector.lower] = [-45, 0, 0];
    applyDirectorJoints(root, desired);
    const point = (name) =>
      root.getObjectByName(name).getWorldPosition(new THREE.Vector3());
    const target = point(`landmark-${effector.id}`);
    const length = point(`joint-${effector.upper}`).distanceTo(
      point(`joint-${effector.lower}`),
    );
    applyDirectorJoints(root, readDirectorJoints());
    const result = solveDirectorIK(
      root,
      effector.id,
      target,
      readDirectorJoints(),
    );
    assert.ok(result.distance < 0.025, `${effector.id}: ${result.distance}`);
    assert.ok(
      Math.abs(
        length -
          point(`joint-${effector.upper}`).distanceTo(
            point(`joint-${effector.lower}`),
          ),
      ) < 1e-8,
    );
    const unreachable = solveDirectorIK(
      root,
      effector.id,
      new THREE.Vector3(100, 100, 100),
      result.joints,
    );
    assert.ok(Number.isFinite(unreachable.distance));
    for (const control of directorJointControls)
      for (const axis of control.axes)
        assert.ok(
          Math.abs(unreachable.joints[control.id][axis.index]) <= axis.limit,
        );
    disposeDirectorObject(root);
  }
});

test("new framing and body choices survive save/reload and Dutch angle animation", async () => {
  const { directorAspect } =
    await import("../src/features/canvas/model/director-studio.ts");
  const { setDirectorKey, sampleDirectorAnimation } =
    await import("../src/features/canvas/model/director-animation.ts");
  const scene = newDirectorScene();
  scene.ratio = "auto";
  scene.autoAspect = 1.25;
  scene.objects[0].body = "female";
  scene.objects[1].body = "teen";
  scene.camera.roll = -15;
  setDirectorKey(scene, "", 0, "linear");
  scene.camera.roll = 15;
  setDirectorKey(scene, "", 2, "linear");
  const restored = readDirectorScene(JSON.parse(JSON.stringify(scene)));
  assert.equal(directorAspect(restored.ratio, restored.autoAspect), 1.25);
  assert.deepEqual(
    restored.objects.map((item) => item.body),
    ["female", "teen"],
  );
  assert.equal(sampleDirectorAnimation(restored, 1).camera.roll, 0);
  for (const ratio of ["21:9", "4:3", "3:4", "2.35:1"])
    assert.equal(readDirectorScene({ ...scene, ratio }).ratio, ratio);
  assert.equal(
    readDirectorScene({ ...scene, camera: { ...scene.camera, roll: 999 } })
      .camera.roll,
    45,
  );
});
