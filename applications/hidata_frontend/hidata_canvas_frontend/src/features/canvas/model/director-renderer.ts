import { applyDirectorJoints } from "./director-rig";
import {
  directorJointControls,
  readDirectorJoints,
  type DirectorJoint,
  type DirectorJoints,
} from "./director-pose";
import {
  directorEffectors,
  solveDirectorIK,
  type DirectorEffector,
} from "./director-ik";
import {
  sampleDirectorAnimation,
  type DirectorFrame,
} from "./director-animation";
import {
  recordDirectorCanvas,
  encodeDirectorMp4,
  type DirectorVideoFormat,
} from "./director-video";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { TransformControls } from "three/addons/controls/TransformControls.js";
import {
  directorAspect,
  type DirectorCamera,
  type DirectorScene,
  type Vec3,
} from "./director-studio";

import { buildDirectorObject } from "./director-geometry";

import {
  loadDirectorModel,
  disposeDirectorObject as disposeObject,
} from "./director-model";
export type DirectorTransform = {
  id: string;
  position: Vec3;
  rotation: Vec3;
  scale: number;
};

export function createDirectorRenderer(
  host: HTMLElement,
  monitor: HTMLElement,
  compass: HTMLCanvasElement,
  callbacks: {
    select: (id: string, additive: boolean, isolate: boolean) => void;
    choosePose: (joint: DirectorJoint | DirectorEffector) => void;
    chooseShot: (id: string) => void;
    transform: (items: DirectorTransform[]) => void;
    ik: (
      id: string,
      joints: DirectorJoints,
      distance: number,
      position: Vec3,
    ) => void;
    readModel: (url: string) => Promise<Blob>;
    modelStatus: (message: string) => void;
    error: (message: string) => void;
    readImage: (url: string) => Promise<Blob>;
    assetStatus: (message: string) => void;
  },
) {
  const scene = new THREE.Scene(),
    objects = new THREE.Group(),
    helpers = new THREE.Group(),
    selectionPivot = new THREE.Group();
  const ikHandle = new THREE.Mesh(
    new THREE.SphereGeometry(0.055, 12, 8),
    new THREE.MeshBasicMaterial({ color: "#f2c575", depthTest: false }),
  );
  ikHandle.visible = false;
  ikHandle.renderOrder = 100;
  helpers.add(ikHandle);
  const poseHandles = new THREE.Group();
  helpers.add(poseHandles);
  let poseEditing = false;
  for (const entry of [...directorJointControls, ...directorEffectors]) {
    const marker = new THREE.Mesh(
      new THREE.SphereGeometry(1, 12, 8),
      new THREE.MeshBasicMaterial({
        color: "#60dbe4",
        depthTest: false,
        depthWrite: false,
      }),
    );
    marker.userData.poseTarget = entry.id;
    marker.renderOrder = 101;
    poseHandles.add(marker);
  }
  const updatePoseHandles = () => {
    const root = allObjects().find((item) => item.userData.id === selected[0]);
    const item = lastScene?.objects.find((item) => item.id === selected[0]);
    poseHandles.visible =
      poseEditing &&
      !cameraView &&
      selected.length === 1 &&
      item?.kind === "actor" &&
      !item.locked &&
      !!root?.visible;
    if (!poseHandles.visible || !root) return;
    root.updateWorldMatrix(true, true);
    for (const marker of poseHandles.children) {
      const id = marker.userData.poseTarget;
      const joint =
        root.getObjectByName(`landmark-${id}`) ||
        root.getObjectByName(`joint-${id}`);
      marker.visible = !!joint;
      if (!joint) continue;
      marker.position.copy(joint.getWorldPosition(new THREE.Vector3()));
      // Keep the controls readable at every zoom level (about 7 CSS pixels).
      const distance = marker.position.distanceTo(editorCamera.position);
      marker.scale.setScalar(
        Math.max(
          0.012,
          (distance *
            Math.tan(THREE.MathUtils.degToRad(editorCamera.fov / 2)) *
            14) /
            Math.max(1, host.clientHeight),
        ),
      );
      (
        marker as THREE.Mesh<THREE.SphereGeometry, THREE.MeshBasicMaterial>
      ).material.color.set(id === ikEffector ? "#f2c575" : "#60dbe4");
    }
  };
  let ikEffector: DirectorEffector | "" = "",
    ikState:
      | { id: string; joints: DirectorJoints; distance: number; position: Vec3 }
      | undefined;
  let editMode: "translate" | "rotate" | "scale" = "translate";
  const pathLine = new THREE.Line(
    new THREE.BufferGeometry(),
    new THREE.LineBasicMaterial({ color: "#73cedd", depthTest: false }),
  );
  pathLine.visible = false;
  pathLine.renderOrder = 99;
  helpers.add(pathLine);
  let pathTarget: string | null = null;
  const editorCamera = new THREE.PerspectiveCamera(45, 1, 0.05, 500);
  const studioDirection = new THREE.Vector3(0.045, 0.045, 1).normalize();
  editorCamera.position.copy(studioDirection).multiplyScalar(7);
  editorCamera.position.y += 1;
  const shotCamera = new THREE.PerspectiveCamera(45, 16 / 9, 0.05, 500);
  let renderer: THREE.WebGLRenderer, preview: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true });
    try {
      preview = new THREE.WebGLRenderer({
        antialias: true,
        preserveDrawingBuffer: true,
      });
    } catch (error) {
      renderer.dispose();
      renderer.forceContextLoss();
      throw error;
    }
  } catch {
    throw new Error(
      "3D 片场初始化失败，请开启浏览器硬件加速后重试。已有片场数据仍会保留。",
    );
  }
  for (const target of [renderer, preview]) {
    target.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    target.shadowMap.enabled = true;
    target.shadowMap.type = THREE.PCFShadowMap;
    target.toneMapping = THREE.ACESFilmicToneMapping;
  }
  host.append(renderer.domElement);
  monitor.append(preview.domElement);
  const orbit = new OrbitControls(editorCamera, renderer.domElement);
  orbit.target.set(0, 1, 0);
  orbit.minDistance = 0.3;
  orbit.maxDistance = 100;
  orbit.maxPolarAngle = Math.PI * 0.49;
  orbit.update();
  const transform = new TransformControls(editorCamera, renderer.domElement);
  transform.setSize(0.48);
  helpers.add(transform.getHelper());
  // Pixel derivatives keep the editing grid fine at every zoom and fade it at the horizon.
  const grid = new THREE.Mesh(
    new THREE.PlaneGeometry(200, 200),
    new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      uniforms: { lineColor: { value: new THREE.Color("#456188") } },
      vertexShader: `
      varying vec2 worldXZ;
      void main() {
        vec4 world = modelMatrix * vec4(position, 1.);
        worldXZ = world.xz;
        gl_Position = projectionMatrix * viewMatrix * world;
      }`,
      fragmentShader: `
      varying vec2 worldXZ;
      uniform vec3 lineColor;
      void main() {
        vec2 pixel = max(fwidth(worldXZ), vec2(.0001));
        vec2 dist = abs(fract(worldXZ + .5) - .5) / pixel;
        float line = 1. - smoothstep(.0, 1., min(dist.x, dist.y));
        float fade = 1. - smoothstep(5., 32., distance(worldXZ, cameraPosition.xz));
        gl_FragColor = vec4(lineColor, line * fade * .40);
        #include <colorspace_fragment>
      }`,
    }),
  );
  grid.rotation.x = -Math.PI / 2;
  grid.position.y = 0.004;
  helpers.add(grid);
  const frustumCamera = shotCamera.clone();
  frustumCamera.far = 2.5;
  let cameraGuide = false;
  const cameraHelper = new THREE.CameraHelper(frustumCamera);
  helpers.add(cameraHelper);
  const savedCameraMarkers = new THREE.Group();
  helpers.add(savedCameraMarkers);
  let cameraMarkerSignature = "";
  const syncCameraMarkers = (data: DirectorScene) => {
    const signature = JSON.stringify(
      data.shots.map((shot) => [shot.id, shot.camera]),
    );
    if (signature === cameraMarkerSignature) return;
    cameraMarkerSignature = signature;
    disposeObject(savedCameraMarkers);
    savedCameraMarkers.clear();
    for (const shot of data.shots) {
      const marker = new THREE.Group();
      marker.userData.shotId = shot.id;
      marker.position.fromArray(shot.camera.position);
      const camera = new THREE.PerspectiveCamera();
      camera.position.copy(marker.position);
      camera.lookAt(new THREE.Vector3(...shot.camera.target));
      camera.rotateZ(THREE.MathUtils.degToRad(shot.camera.roll || 0));
      marker.quaternion.copy(camera.quaternion);
      const material = new THREE.MeshStandardMaterial({
        color: "#e4ae55",
        roughness: 0.65,
      });
      const body = new THREE.Mesh(
        new THREE.BoxGeometry(0.32, 0.23, 0.2),
        material,
      );
      const lens = new THREE.Mesh(
        new THREE.CylinderGeometry(0.09, 0.06, 0.16, 12),
        material,
      );
      lens.rotation.x = Math.PI / 2;
      lens.position.z = -0.16;
      const top = new THREE.Mesh(
        new THREE.BoxGeometry(0.14, 0.07, 0.12),
        material,
      );
      top.position.y = 0.15;
      marker.add(body, lens, top);
      savedCameraMarkers.add(marker);
    }
  };
  const selection = new THREE.BoxHelper(objects, 0x83a8dd);
  selection.visible = false;
  helpers.add(selection);
  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(200, 200),
    new THREE.MeshStandardMaterial({ color: "#576066", roughness: 1 }),
  );
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  const ambient = new THREE.HemisphereLight(0xe2edff, 0x55535b, 2);
  const key = new THREE.DirectionalLight(0xffe4bf, 3.5);
  key.position.set(-4, 8, 5);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.camera.left = key.shadow.camera.bottom = -15;
  key.shadow.camera.right = key.shadow.camera.top = 15;
  key.shadow.normalBias = 0.016;
  key.shadow.radius = 2.5;
  const rim = new THREE.DirectionalLight(0xa7cced, 2);
  rim.position.set(4, 3, -5);
  scene.add(objects, selectionPivot, helpers, ground, ambient, key, rim);
  let selected: string[] = [],
    cameraView = false,
    disposed = false,
    lost = false,
    pending = 0,
    ratio = 16 / 9;
  const signatures = new Map<string, string>();
  let panoramaUrl = "",
    panoramaRevision = 0,
    panoramaTexture: THREE.Texture | undefined;
  let panoramaPending: Promise<void> = Promise.resolve(),
    panoramaError = "";
  let backgroundColor = "#090a0e";
  const studioSky = new THREE.Color("#090a0e");
  const studioFloor = new THREE.Color("#151922");
  const selectionLabel = document.createElement("span");
  selectionLabel.className = "director-selection-label";
  selectionLabel.hidden = true;
  host.append(selectionLabel);
  const anchor = new THREE.Vector3();
  const bounds = new THREE.Box3();
  const orientation = compass.getContext("2d");
  const axes = [
    { vector: new THREE.Vector3(1, 0, 0), color: "#f07177", label: "X" },
    { vector: new THREE.Vector3(0, 1, 0), color: "#60c9a3", label: "Y" },
    { vector: new THREE.Vector3(0, 0, 1), color: "#759bfa", label: "Z" },
  ];
  const drawCompass = () => {
    if (!orientation || cameraView) return;
    const ctx = orientation;
    ctx.clearRect(0, 0, compass.width, compass.height);
    ctx.save();
    ctx.scale(compass.width / 64, compass.height / 64);
    ctx.translate(32, 32);
    ctx.font = "bold 7px system-ui";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const inverse = editorCamera.quaternion.clone().invert();
    const ends = axes
      .flatMap((axis) =>
        [-1, 1].map((sign) => ({
          ...axis,
          sign,
          point: axis.vector
            .clone()
            .multiplyScalar(sign)
            .applyQuaternion(inverse),
        })),
      )
      .sort((a, b) => a.point.z - b.point.z);
    for (const { point, color, label, sign } of ends) {
      const x = point.x * 22,
        y = -point.y * 22;
      ctx.strokeStyle = ctx.fillStyle = sign > 0 ? color : "#454955";
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.lineTo(x, y);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(x, y, sign > 0 ? 5.5 : 3.3, 0, Math.PI * 2);
      ctx.fill();
      if (sign > 0) {
        ctx.fillStyle = "#13151a";
        ctx.fillText(label, x, y);
      }
    }
    ctx.restore();
  };
  const loadPanorama = (url: string) => {
    if (url === panoramaUrl) return;
    panoramaUrl = url;
    const revision = ++panoramaRevision;
    panoramaTexture?.dispose();
    panoramaTexture = undefined;
    scene.background = new THREE.Color(backgroundColor);
    panoramaError = "";
    callbacks.assetStatus(url ? "正在加载全景背景…" : "");
    panoramaPending = (async () => {
      if (!url) return;
      let objectUrl = "";
      try {
        const blob = await callbacks.readImage(url);
        if (disposed || revision !== panoramaRevision) return;
        objectUrl = URL.createObjectURL(blob);
        const texture = await new THREE.TextureLoader().loadAsync(objectUrl);
        if (disposed || revision !== panoramaRevision) {
          texture.dispose();
          return;
        }
        const image = texture.image as HTMLImageElement;
        if (
          Math.abs(image.width / image.height - 2) > 0.05 ||
          image.width > 8192
        ) {
          texture.dispose();
          throw new Error("请使用宽高比 2:1、宽度不超过 8192 的全景图");
        }
        texture.mapping = THREE.EquirectangularReflectionMapping;
        texture.colorSpace = THREE.SRGBColorSpace;
        panoramaTexture = texture;
        scene.background = texture;
        callbacks.assetStatus("");
        draw();
      } catch {
        if (disposed || revision !== panoramaRevision) return;
        panoramaError = "全景背景加载失败，请重新上传或移除背景后再导出。";
        callbacks.assetStatus(panoramaError);
      } finally {
        if (objectUrl) URL.revokeObjectURL(objectUrl);
      }
    })();
  };
  const render = () => {
    pending = 0;
    if (disposed || lost) return;
    updatePoseHandles();
    const item =
      selected.length === 1
        ? lastScene?.objects.find((item) => item.id === selected[0])
        : undefined;
    const target = transform.object;
    selection.visible =
      !cameraView &&
      !poseEditing &&
      !!target?.visible &&
      item?.kind !== "actor";
    if (selection.visible && target) selection.setFromObject(target);
    selectionLabel.hidden = true;
    if (!cameraView && !poseEditing && item?.visible && target?.visible) {
      bounds.setFromObject(target);
      bounds.getCenter(anchor);
      anchor.y = bounds.max.y;
      anchor.project(editorCamera);
      if (
        Math.abs(anchor.x) < 1 &&
        Math.abs(anchor.y) < 1 &&
        Math.abs(anchor.z) < 1
      ) {
        selectionLabel.hidden = false;
        selectionLabel.textContent = item.name;
        selectionLabel.style.left = `${(anchor.x + 1) * 50}%`;
        selectionLabel.style.top = `${(1 - anchor.y) * 50}%`;
        selectionLabel.style.setProperty("--actor-color", item.color);
      }
    }
    drawCompass();
    frustumCamera.position.copy(shotCamera.position);
    frustumCamera.quaternion.copy(shotCamera.quaternion);
    frustumCamera.fov = shotCamera.fov;
    frustumCamera.aspect = shotCamera.aspect;
    frustumCamera.updateProjectionMatrix();
    frustumCamera.updateMatrixWorld();
    cameraHelper.update();
    cameraHelper.visible = cameraGuide;
    savedCameraMarkers.visible = cameraGuide;
    helpers.visible = !cameraView;
    const width = host.clientWidth,
      height = host.clientHeight;
    renderer.setViewport(0, 0, width, height);
    renderer.setScissorTest(false);
    renderer.setClearColor("#101519", 1);
    renderer.clear();
    if (cameraView) {
      const w = Math.min(width, height * ratio),
        h = w / ratio;
      renderer.setViewport((width - w) / 2, (height - h) / 2, w, h);
      renderer.setScissor((width - w) / 2, (height - h) / 2, w, h);
      renderer.setScissorTest(true);
    }
    // Older scenes used this grey for the stock environment. Give their editor
    // the studio backdrop while keeping the saved camera and captures faithful.
    const legacyStage =
      !cameraView && !panoramaTexture && backgroundColor === "#343d43";
    const shotBackground = scene.background;
    const shotGround = ground.material.color.clone();
    if (legacyStage) {
      scene.background = studioSky;
      ground.material.color.copy(studioFloor);
    }
    renderer.render(scene, cameraView ? shotCamera : editorCamera);
    scene.background = shotBackground;
    ground.material.color.copy(shotGround);
    renderer.setScissorTest(false);
    helpers.visible = false;
    if (monitor.clientWidth > 0) preview.render(scene, shotCamera);
    helpers.visible = true;
  };
  const draw = () => {
    if (!pending && !disposed) pending = requestAnimationFrame(render);
  };
  const resize = () => {
    const width = Math.max(1, host.clientWidth),
      height = Math.max(1, host.clientHeight);
    renderer.setSize(width, height);
    editorCamera.aspect = width / height;
    editorCamera.updateProjectionMatrix();
    const previewWidth = Math.max(1, monitor.clientWidth);
    preview.setSize(previewWidth, previewWidth / ratio);
    draw();
  };
  const setCamera = (camera: DirectorCamera) => {
    shotCamera.position.fromArray(camera.position);
    shotCamera.lookAt(new THREE.Vector3(...camera.target));
    shotCamera.rotateZ(THREE.MathUtils.degToRad(camera.roll || 0));
    shotCamera.aspect = ratio;
    shotCamera.setFocalLength(camera.lens);
    shotCamera.updateProjectionMatrix();
    draw();
  };
  const allObjects = () => [...objects.children, ...selectionPivot.children];
  const frameObjects = (members: THREE.Object3D[], padding = 1.15) => {
    if (!members.length) return;
    const bounds = new THREE.Box3();
    for (const member of members) bounds.expandByObject(member);
    if (bounds.isEmpty()) return;
    const sphere = bounds.getBoundingSphere(new THREE.Sphere());
    const vertical = THREE.MathUtils.degToRad(editorCamera.fov) / 2;
    const halfFov = Math.min(
      vertical,
      Math.atan(Math.tan(vertical) * editorCamera.aspect),
    );
    const distance = Math.max(1, (sphere.radius / Math.sin(halfFov)) * padding);
    const direction = editorCamera.position
      .clone()
      .sub(orbit.target)
      .normalize();
    orbit.target.copy(sphere.center);
    editorCamera.position
      .copy(sphere.center)
      .addScaledVector(direction, Math.min(100, distance));
    orbit.update();
    draw();
  };
  const releaseSelection = () => {
    transform.detach();
    ikHandle.visible = false;
    for (const child of [...selectionPivot.children]) objects.attach(child);
    selectionPivot.position.set(0, 0, 0);
    selectionPivot.rotation.set(0, 0, 0);
    selectionPivot.scale.setScalar(1);
    selectionPivot.updateMatrixWorld(true);
  };
  const select = (ids: string[]) => {
    releaseSelection();
    selected = ids;
    const members = objects.children.filter((child) =>
      ids.includes(child.userData.id),
    );
    if (
      !cameraView &&
      members.length &&
      !members.some((child) => child.userData.locked)
    ) {
      const item = lastScene?.objects.find(
        (item) => item.id === members[0]?.userData.id,
      );
      const tip =
        ikEffector && members.length === 1 && item?.kind === "actor"
          ? members[0]!.getObjectByName(`landmark-${ikEffector}`)
          : undefined;
      if (tip && item) {
        ikHandle.position.copy(tip.getWorldPosition(new THREE.Vector3()));
        ikHandle.visible = true;
        ikState = {
          id: item.id,
          joints: readDirectorJoints(item.joints),
          distance: 0,
          position: ikHandle.position.toArray(),
        };
        transform.setMode("translate");
        transform.attach(ikHandle);
      } else if (members.length === 1) {
        transform.setMode(editMode);
        transform.attach(members[0]!);
      } else {
        const center = new THREE.Vector3();
        members.forEach((item) => center.add(item.position));
        center.divideScalar(members.length);
        selectionPivot.position.copy(center);
        selectionPivot.updateMatrixWorld(true);
        members.forEach((item) => selectionPivot.attach(item));
        transform.setMode(editMode);
        transform.attach(selectionPivot);
      }
    }
    draw();
  };
  let lastScene: DirectorScene;
  const modelJobs = new Map<
    string,
    {
      root: THREE.Object3D;
      promise: Promise<void>;
      loading: boolean;
      error: string;
    }
  >();
  const reportModels = () => {
    const errors = [...modelJobs.values()].filter((job) => job.error).length;
    const loading = [...modelJobs.values()].filter((job) => job.loading).length;
    callbacks.modelStatus(
      errors
        ? `${errors} 个模型加载失败，请重试或移除后再导出`
        : loading
          ? `正在加载 ${loading} 个模型…`
          : "",
    );
  };
  const startModel = (root: THREE.Object3D, url: string) => {
    const job = { root, promise: Promise.resolve(), loading: true, error: "" };
    modelJobs.set(root.userData.id, job);
    job.promise = (async () => {
      try {
        if (!url) throw new Error("模型地址不可用");
        const blob = await callbacks.readModel(url);
        if (disposed || modelJobs.get(root.userData.id) !== job) return;
        const model = await loadDirectorModel(await blob.arrayBuffer());
        if (disposed || modelJobs.get(root.userData.id) !== job) {
          disposeObject(model);
          return;
        }
        disposeObject(root);
        root.clear();
        const content = new THREE.Group();
        content.add(model);
        root.add(content);
        content.scale.fromArray(
          lastScene.objects.find((item) => item.id === root.userData.id)
            ?.dimensions || [1, 1, 1],
        );
        root.userData.modelReady = true;
      } catch (error) {
        if (modelJobs.get(root.userData.id) === job)
          job.error = error instanceof Error ? error.message : "模型加载失败";
      } finally {
        job.loading = false;
        if (!disposed) {
          reportModels();
          draw();
        }
      }
    })();
    reportModels();
  };
  const updatePath = (data: DirectorScene) => {
    const track = data.animation.tracks.find(
      (track) => track.target === pathTarget,
    );
    pathLine.visible = !!track && track.keys.length > 1;
    if (!pathLine.visible) return;
    const points = [];
    for (let i = 0; i <= 80; i++) {
      const frame = sampleDirectorAnimation(
        data,
        (data.animation.duration * i) / 80,
      );
      const position = pathTarget
        ? frame.objects.find((item) => item.id === pathTarget)?.value.position
        : frame.camera.position;
      if (position) points.push(new THREE.Vector3(...position));
    }
    pathLine.geometry.dispose();
    pathLine.geometry = new THREE.BufferGeometry().setFromPoints(points);
  };
  const sync = (data: DirectorScene) => {
    releaseSelection();
    lastScene = data;
    syncCameraMarkers(data);
    ratio = directorAspect(data.ratio, data.autoAspect);
    backgroundColor = data.background;
    loadPanorama(data.panorama.url);
    if (!panoramaTexture) scene.background = new THREE.Color(data.background);
    scene.backgroundRotation.y = THREE.MathUtils.degToRad(data.panorama.yaw);
    scene.backgroundIntensity = data.panorama.intensity;
    grid.visible = ground.visible = data.groundVisible;
    (ground.material as THREE.MeshStandardMaterial).color
      .set(data.background)
      .multiplyScalar(1.3);
    if (data.background === "#090a0e") ground.material.color.copy(studioFloor);
    const sunset = data.lighting === "sunset",
      night = data.lighting === "night";
    ambient.intensity = night ? 0.6 : 1.35;
    key.intensity = night ? 1.4 : 2.8;
    key.color.set(sunset ? "#ffb16c" : night ? "#91b6ff" : "#f5f7ff");
    key.position.set(-4, sunset ? 2 : 5, 5);
    rim.intensity = night ? 3 : 1.5;
    for (const child of [...objects.children]) {
      if (!data.objects.some((item) => item.id === child.userData.id)) {
        transform.detach();
        objects.remove(child);
        disposeObject(child);
        signatures.delete(child.userData.id);
        modelJobs.delete(child.userData.id);
      }
    }
    for (const item of data.objects) {
      const signature =
        item.kind === "model"
          ? `model:${item.modelUrl}`
          : JSON.stringify([
              item.kind,
              item.pose,
              item.color,
              item.body,
              item.dimensions,
              item.crowd,
              item.mirrored,
            ]);
      let object = objects.children.find(
        (child) => child.userData.id === item.id,
      );
      if (!object || signatures.get(item.id) !== signature) {
        if (object) {
          transform.detach();
          objects.remove(object);
          disposeObject(object);
        }
        modelJobs.delete(item.id);
        object = buildDirectorObject(
          item.kind === "model" ? { ...item, kind: "box" } : item,
        );
        if (item.kind === "model") {
          object.traverse((child) => {
            const mesh = child as THREE.Mesh;
            if (mesh.isMesh)
              (mesh.material as THREE.MeshStandardMaterial).wireframe = true;
          });
        }
        object.userData.rigPose = `${item.pose}:${item.mirrored}`;
        objects.add(object);
        signatures.set(item.id, signature);
        if (item.kind === "model") startModel(object, item.modelUrl);
      }
      if (item.kind === "model" && object.userData.modelReady)
        object.children[0]?.scale.fromArray(item.dimensions);
      if (item.kind === "actor" || item.kind === "crowd")
        applyDirectorJoints(object, item.joints);
      object.position.fromArray(item.position);
      object.rotation.set(
        ...([item.rotationX, item.rotation, item.rotationZ].map(
          THREE.MathUtils.degToRad,
        ) as Vec3),
      );
      object.scale.setScalar(item.scale);
      object.visible = item.visible;
      object.userData.locked = item.locked;
    }
    reportModels();
    updatePath(data);
    setCamera(data.camera);
    select(selected);
    resize();
  };
  const applyFrame = (frame: DirectorFrame) => {
    releaseSelection();
    for (const update of frame.objects) {
      let object = objects.children.find(
        (child) => child.userData.id === update.id,
      );
      if (!object) continue;
      const pose = update.value.pose;
      if (pose) {
        const base = lastScene.objects.find((item) => item.id === update.id);
        const signature = `${pose.pose}:${pose.mirrored}`;
        if (base && object.userData.rigPose !== signature) {
          objects.remove(object);
          disposeObject(object);
          object = buildDirectorObject({ ...base, ...pose });
          object.visible = base.visible;
          object.userData.locked = base.locked;
          object.userData.rigPose = signature;
          objects.add(object);
          signatures.delete(update.id);
        }
        applyDirectorJoints(object, pose.joints);
      }
      object.position.fromArray(update.value.position);
      object.rotation.set(
        ...(update.value.rotation.map(THREE.MathUtils.degToRad) as Vec3),
      );
      object.scale.setScalar(update.value.scale);
    }
    setCamera(frame.camera);
  };
  const readyAssets = async () => {
    await panoramaPending;
    const jobs = [...modelJobs.values()].filter((job) => job.root.visible);
    await Promise.all(jobs.map((job) => job.promise));
    if (jobs.some((job) => job.error || !job.root.userData.modelReady))
      throw new Error("模型尚未成功加载，请重试或移除后再导出");
    if (panoramaError) throw new Error(panoramaError);
    if (lost || disposed) throw new Error("3D 预览不可用，请重新打开导演台");
  };
  const solveIK = (commit: boolean) => {
    const root = allObjects().find((item) => item.userData.id === ikState?.id);
    if (!root || !ikState || !ikEffector) return;
    const result = solveDirectorIK(
      root,
      ikEffector,
      ikHandle.position,
      ikState.joints,
    );
    Object.assign(ikState, result);
    draw();
    if (commit)
      callbacks.ik(ikState.id, result.joints, result.distance, result.position);
  };
  orbit.addEventListener("change", draw);
  transform.addEventListener("change", draw);
  transform.addEventListener("objectChange", () => {
    const object = transform.object;
    if (object === ikHandle) {
      solveIK(false);
      return;
    }
    if (object && transform.mode === "scale") {
      const value =
        transform.axis === "Y"
          ? object.scale.y
          : transform.axis === "Z"
            ? object.scale.z
            : object.scale.x;
      object.scale.setScalar(Math.max(0.1, Math.min(10, value)));
    }
  });
  transform.addEventListener("dragging-changed", (event) => {
    orbit.enabled = !event.value && !cameraView;
  });
  transform.addEventListener("mouseUp", () => {
    if (!transform.object) return;
    if (transform.object === ikHandle) {
      solveIK(true);
      return;
    }
    const members =
      transform.object === selectionPivot
        ? [...selectionPivot.children]
        : [transform.object];
    callbacks.transform(
      members.map((object) => {
        object.updateWorldMatrix(true, false);
        const position = new THREE.Vector3(),
          quaternion = new THREE.Quaternion(),
          scale = new THREE.Vector3();
        object.matrixWorld.decompose(position, quaternion, scale);
        const rotation = new THREE.Euler().setFromQuaternion(quaternion, "XYZ");
        return {
          id: object.userData.id,
          position: position.toArray(),
          rotation: [rotation.x, rotation.y, rotation.z].map(
            THREE.MathUtils.radToDeg,
          ) as Vec3,
          scale: scale.x,
        };
      }),
    );
  });
  let down: [number, number] = [0, 0],
    handleDrag = false;
  const pointerDown = (event: PointerEvent) => {
    down = [event.clientX, event.clientY];
    handleDrag = transform.axis !== null;
  };
  const pointerUp = (event: PointerEvent) => {
    if (
      cameraView ||
      handleDrag ||
      event.button !== 0 ||
      Math.hypot(event.clientX - down[0], event.clientY - down[1]) > 4
    )
      return;
    const rect = renderer.domElement.getBoundingClientRect(),
      ray = new THREE.Raycaster();
    ray.setFromCamera(
      new THREE.Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        (-(event.clientY - rect.top) / rect.height) * 2 + 1,
      ),
      editorCamera,
    );
    if (savedCameraMarkers.visible) {
      let marker: THREE.Object3D | null | undefined = ray.intersectObjects(
        savedCameraMarkers.children,
        true,
      )[0]?.object;
      while (marker && marker.parent !== savedCameraMarkers)
        marker = marker.parent;
      if (marker) {
        callbacks.chooseShot(marker.userData.shotId);
        return;
      }
    }
    if (poseHandles.visible) {
      const marker = ray.intersectObjects(
        poseHandles.children.filter((item) => item.visible),
        false,
      )[0]?.object;
      if (marker) {
        callbacks.choosePose(marker.userData.poseTarget);
        return;
      }
    }
    let hit: THREE.Object3D | undefined = ray.intersectObjects(
      allObjects().filter((child) => child.visible),
      true,
    )[0]?.object;
    while (hit && hit.parent !== objects && hit.parent !== selectionPivot)
      hit = hit.parent || undefined;
    callbacks.select(
      hit?.userData.id || "",
      event.shiftKey || event.metaKey || event.ctrlKey,
      event.altKey,
    );
  };
  renderer.domElement.addEventListener("pointerdown", pointerDown);
  renderer.domElement.addEventListener("pointerup", pointerUp);
  const onLost = (event: Event) => {
    event.preventDefault();
    lost = true;
    callbacks.error(
      "3D 显示连接中断，请关闭并重新打开导演台。片场数据已保留。",
    );
  };
  for (const target of [renderer, preview])
    target.domElement.addEventListener("webglcontextlost", onLost);
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  observer.observe(monitor);
  return {
    sync,
    select,
    setCamera,
    focusTarget(id: string, head = false): Vec3 | undefined {
      const object = allObjects().find((child) => child.userData.id === id);
      if (!object) return;
      object.updateWorldMatrix(true, true);
      const target = object.getObjectByName("director-head-center");
      const center = new THREE.Box3()
        .setFromObject(object)
        .getCenter(new THREE.Vector3());
      if (target) {
        const face = target.getWorldPosition(new THREE.Vector3());
        if (head) return face.toArray();
        center.y += (face.y - center.y) * 0.4;
      }
      return center.toArray();
    },
    selectionTarget(): Vec3 | undefined {
      const bounds = new THREE.Box3();
      allObjects()
        .filter((child) => selected.includes(child.userData.id))
        .forEach((child) => bounds.expandByObject(child));
      return bounds.isEmpty()
        ? undefined
        : bounds.getCenter(new THREE.Vector3()).toArray();
    },
    groundOffset(id: string) {
      const object = allObjects().find((child) => child.userData.id === id);
      return object ? new THREE.Box3().setFromObject(object).min.y : 0;
    },
    mode(mode: "translate" | "rotate" | "scale") {
      editMode = mode;
      ikEffector = "";
      select(selected);
      transform.setMode(mode);
      transform.showX = true;
      transform.showY = true;
      transform.showZ = true;
      draw();
    },
    snap(enabled: boolean) {
      transform.setTranslationSnap(enabled ? 0.25 : null);
      transform.setRotationSnap(enabled ? Math.PI / 12 : null);
      transform.setScaleSnap(enabled ? 0.1 : null);
    },
    focus() {
      frameObjects(
        allObjects().filter(
          (child) => selected.includes(child.userData.id) && child.visible,
        ),
      );
    },
    poseControls(visible: boolean) {
      poseEditing = visible;
      if (!visible) {
        ikEffector = "";
        select(selected);
      }
      draw();
    },
    cameraGuide(visible: boolean) {
      cameraGuide = visible;
      draw();
    },
    frameAll() {
      frameObjects(
        allObjects().filter((child) => child.visible),
        1.65,
      );
    },
    view(camera: boolean) {
      cameraView = camera;
      orbit.enabled = !camera;
      select(selected);
      draw();
    },
    editorCamera(): DirectorCamera {
      return {
        position: editorCamera.position.toArray(),
        target: orbit.target.toArray(),
        lens: Math.max(
          14,
          Math.min(
            135,
            (0.5 * (35 / Math.max(ratio, 1))) /
              Math.tan(THREE.MathUtils.degToRad(editorCamera.fov / 2)),
          ),
        ),
      };
    },
    viewFrom(direction: "front" | "top" | "perspective") {
      if (direction === "perspective") {
        editorCamera.position
          .copy(orbit.target)
          .addScaledVector(studioDirection, 7);
        frameObjects(
          allObjects().filter((child) => child.visible),
          1.65,
        );
        orbit.update();
        draw();
        return;
      }
      editorCamera.position.set(
        ...((direction === "top" ? [0, 12, 0.01] : [0, 2, 10]) as Vec3),
      );
      orbit.target.set(0, 1, 0);
      orbit.update();
      draw();
    },
    async capture(camera?: DirectorCamera, longEdge = 1920): Promise<Blob> {
      await readyAssets();
      const captureCamera = shotCamera.clone();
      if (camera) {
        captureCamera.position.fromArray(camera.position);
        captureCamera.lookAt(new THREE.Vector3(...camera.target));
        captureCamera.rotateZ(THREE.MathUtils.degToRad(camera.roll || 0));
        captureCamera.setFocalLength(camera.lens);
        captureCamera.updateProjectionMatrix();
      }
      helpers.visible = false;
      const size = preview.getSize(new THREE.Vector2()),
        pixelRatio = preview.getPixelRatio();
      let blob: Promise<Blob>;
      try {
        preview.setPixelRatio(1);
        preview.setSize(
          ratio >= 1 ? longEdge : Math.round(longEdge * ratio),
          ratio >= 1 ? Math.round(longEdge / ratio) : longEdge,
          false,
        );
        preview.render(scene, captureCamera);
        blob = new Promise((resolve, reject) =>
          preview.domElement.toBlob(
            (value) =>
              value ? resolve(value) : reject(new Error("取景图导出失败")),
            "image/png",
          ),
        );
      } finally {
        preview.setPixelRatio(pixelRatio);
        preview.setSize(size.x, size.y);
        helpers.visible = true;
        draw();
      }
      return blob!;
    },
    applyFrame,
    path(target: string | null) {
      pathTarget = target;
      if (lastScene) updatePath(lastScene);
      draw();
    },
    ik(effector: DirectorEffector | "") {
      ikEffector = effector;
      select(selected);
      return ikHandle.visible ? ikHandle.position.toArray() : undefined;
    },
    moveIK(position: Vec3) {
      if (
        !position.every((n) => Number.isFinite(n) && Math.abs(n) <= 100) ||
        !ikHandle.visible
      )
        throw new Error("IK 目标位置需在 ±100 内");
      ikHandle.position.fromArray(position);
      solveIK(true);
    },
    async recordAnimation(
      data: DirectorScene,
      signal: AbortSignal,
      progress: (time: number) => void,
      format: DirectorVideoFormat = "webm",
    ) {
      if (signal.aborted) throw new Error("已取消录制");
      let abortReady: () => void = () => {};
      try {
        await Promise.race([
          readyAssets(),
          new Promise<never>((_, reject) => {
            abortReady = () => reject(new Error("已取消录制"));
            signal.addEventListener("abort", abortReady, { once: true });
          }),
        ]);
      } finally {
        signal.removeEventListener("abort", abortReady);
      }
      if (signal.aborted) throw new Error("已取消录制");
      const output = new THREE.WebGLRenderer({
        antialias: true,
        preserveDrawingBuffer: true,
      });
      const aspect = directorAspect(data.ratio, data.autoAspect);
      output.setPixelRatio(1);
      output.setSize(
        aspect >= 1 ? 1280 : Math.round(640 * aspect) * 2,
        aspect >= 1 ? Math.round(640 / aspect) * 2 : 1280,
        false,
      );
      output.shadowMap.enabled = true;
      output.shadowMap.type = THREE.PCFShadowMap;
      output.toneMapping = THREE.ACESFilmicToneMapping;
      try {
        return await (
          format === "mp4" ? encodeDirectorMp4 : recordDirectorCanvas
        )(output.domElement, {
          duration: data.animation.duration,
          signal,
          progress,
          render: (time) => {
            if (lost || disposed || output.getContext().isContextLost())
              throw new Error("3D 预览已关闭或中断");
            applyFrame(sampleDirectorAnimation(data, time));
            helpers.visible = false;
            try {
              output.render(scene, shotCamera);
            } finally {
              helpers.visible = true;
            }
          },
        });
      } finally {
        output.dispose();
        output.forceContextLoss();
        if (!disposed) {
          sync(data);
          select(selected);
        }
      }
    },
    retryModels() {
      for (const [id, job] of modelJobs)
        if (job.error) {
          signatures.delete(id);
          modelJobs.delete(id);
        }
      if (lastScene) sync(lastScene);
    },
    dispose() {
      disposed = true;
      panoramaRevision++;
      modelJobs.clear();
      panoramaTexture?.dispose();
      cancelAnimationFrame(pending);
      observer.disconnect();
      selectionLabel.remove();
      orbit.dispose();
      transform.dispose();
      renderer.domElement.removeEventListener("pointerdown", pointerDown);
      renderer.domElement.removeEventListener("pointerup", pointerUp);
      disposeObject(scene);
      key.shadow.dispose();
      for (const target of [renderer, preview]) {
        target.domElement.removeEventListener("webglcontextlost", onLost);
        target.dispose();
        target.forceContextLoss();
        target.domElement.remove();
      }
    },
  };
}
export type DirectorRenderer = ReturnType<typeof createDirectorRenderer>;
