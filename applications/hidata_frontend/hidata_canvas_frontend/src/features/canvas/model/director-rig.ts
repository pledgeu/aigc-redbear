import * as THREE from "three";
import { anatomicalMesh, mannequinShell } from "./director-anatomy";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import {
  directorBodies,
  type DirectorObject,
  type Vec3,
} from "./director-studio";
import {
  type DirectorJoint,
  type DirectorJoints,
  readDirectorJoints,
} from "./director-pose";

// Pivots form a real hierarchy: moving a shoulder carries the elbow and hand,
// while elbow edits preserve the upper arm. Offsets are relative to the preset.
export function buildDirectorRig(
  item: DirectorObject,
  material: THREE.Material,
) {
  const root = new THREE.Group(),
    joints = readDirectorJoints(item.joints);
  const sitting = item.pose === "sitting",
    crouching = item.pose === "crouching",
    kneeling = item.pose === "kneeling",
    running = item.pose === "running";
  const hip =
    item.pose === "double-kneeling"
      ? 0.48
      : crouching
        ? 0.46
        : kneeling
          ? 0.54
          : sitting
            ? 0.65
            : 0.92;
  const shoulders = hip + 0.445;
  const proportions = directorBodies.find((body) => body.id === item.body)!;
  const part = (
    parent: THREE.Object3D,
    geometry: THREE.BufferGeometry,
    position: Vec3,
    scale: Vec3 = [1, 1, 1],
    name = "",
    shade = 1,
  ) => {
    // All rigid parts share the actor's tint and can still be batched per joint.
    geometry.deleteAttribute("uv");
    if (!geometry.hasAttribute("color")) {
      const rgb = new Float32Array(
        geometry.getAttribute("position").count * 3,
      ).fill(shade);
      geometry.setAttribute("color", new THREE.BufferAttribute(rgb, 3));
    }
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.fromArray(position);
    mesh.scale.fromArray(scale);
    mesh.castShadow = mesh.receiveShadow = true;
    mesh.name = name;
    parent.add(mesh);
    return mesh;
  };
  const pivot = (
    parent: THREE.Object3D,
    position: Vec3,
    joint: DirectorJoint,
    base: Vec3 = [0, 0, 0],
  ) => {
    const node = new THREE.Group();
    node.name = `joint-${joint}`;
    node.userData.directorJoint = joint;
    node.userData.baseAngles = base;
    node.position.fromArray(position);
    node.rotation.set(
      ...(joints[joint].map((n, i) =>
        THREE.MathUtils.degToRad(n + base[i]!),
      ) as Vec3),
    );
    parent.add(node);
    return node;
  };
  const sub = (a: Vec3, b: Vec3): Vec3 => a.map((n, i) => n - b[i]!) as Vec3;
  // Rounded profiles change thickness along each bone while keeping its two IK pivots fixed.
  const segment = (
    parent: THREE.Object3D,
    end: Vec3,
    radius: number,
    lower: boolean,
    leg: boolean,
  ) => {
    const vector = new THREE.Vector3(...end);
    const length = vector.length();
    // Leave a short reveal at each end so the ball stays visible in a bent pose.
    // Each shell narrows around the hinge and has a fuller muscle belly.
    const profile: [number, number, number, number][] = lower
      ? [
          [0.02, 0.49, 0, 0.033],
          [0.08, 0.72, 0, 0.018],
          [0.19, 0.9, -0.06, 0],
          [0.31, 1, -0.105, 0],
          [0.42, 0.99, -0.12, 0],
          [0.57, 0.83, -0.09, 0],
          [0.76, 0.63, -0.05, 0],
          [0.9, 0.56, 0, -0.01],
          [0.958, 0.54, 0, -0.01],
          [0.976, 0.45, 0, -0.01],
        ]
      : [
          [0.045, 0.55, 0, 0.03],
          [0.1, 0.83, 0, 0.025],
          [0.19, 0.98, 0.02, 0.008],
          [0.3, 1.04, 0.04, 0],
          [0.45, 1, 0.05, 0],
          [0.62, 0.89, 0.045, 0],
          [0.8, 0.73, 0.02, 0.009],
          [0.915, 0.62, 0, 0.025],
          [0.959, 0.5, 0, 0.024],
          [0.972, 0.37, 0, 0.022],
        ];
    const shell = mannequinShell(
      profile.map(([t, width, offset, lift]) => [
        t * length,
        width * radius,
        width * radius * (leg ? 1.04 : 0.92),
        offset * radius,
        lift * length,
      ]),
      28,
    );
    const mesh = part(parent, shell, [0, 0, 0]);
    const along = vector.normalize();
    const across = new THREE.Vector3()
      .crossVectors(
        along,
        Math.abs(along.z) > 0.97
          ? new THREE.Vector3(0, 1, 0)
          : new THREE.Vector3(0, 0, 1),
      )
      .normalize();
    mesh.quaternion.setFromRotationMatrix(
      new THREE.Matrix4().makeBasis(
        across,
        along,
        new THREE.Vector3().crossVectors(across, along),
      ),
    );
    const ballRadius = radius * (lower ? 0.67 : 0.87);
    part(
      parent,
      new THREE.SphereGeometry(ballRadius, 20, 16),
      [0, 0, 0],
      [1, 1, 0.96],
      "",
      0.67,
    );
    if (!lower && !leg) {
      // The outer deltoid wraps the shoulder hinge into the upper arm.
      part(
        parent,
        new THREE.SphereGeometry(1, 24, 18),
        along.clone().multiplyScalar(0.022).toArray(),
        [0.079, 0.094, 0.082],
      ).quaternion.copy(mesh.quaternion);
    }
  };
  const chain = (
    parent: THREE.Object3D,
    a: Vec3,
    b: Vec3,
    c: Vec3,
    upper: DirectorJoint,
    lower: DirectorJoint,
    radius: number,
    foot: boolean,
    name: string,
  ) => {
    const first = pivot(parent, a, upper);
    segment(first, sub(b, a), radius, false, foot);
    const second = pivot(first, sub(b, a), lower);
    segment(second, sub(c, b), radius * 0.81, true, foot);
    const tip = new THREE.Group();
    tip.name = `landmark-${name}`;
    tip.position.fromArray(sub(c, b));
    second.add(tip);
    if (foot) {
      part(
        second,
        new THREE.SphereGeometry(1, 20, 16),
        [0, -0.004, 0.051],
        [0.049, 0.072, 0.04],
      );
      part(
        tip,
        new THREE.SphereGeometry(0.044, 20, 14),
        [0, 0, 0],
        [1, 1, 0.91],
        "",
        0.72,
      );
      part(
        tip,
        mannequinShell([
          [-0.08, 0.048, 0.106, 0.055],
          [-0.077, 0.057, 0.12, 0.061],
          [-0.064, 0.061, 0.123, 0.06],
          [-0.046, 0.06, 0.116, 0.055],
          [-0.032, 0.057, 0.098, 0.043],
          [-0.014, 0.05, 0.067, 0.018],
          [0.004, 0.044, 0.054, 0.004],
          [0.017, 0.04, 0.046, 0.002],
        ]),
        [0, 0, 0],
      );
      // Raised instep and a recessed ankle hinge separate the foot from the shin.
      part(
        tip,
        new THREE.SphereGeometry(1, 24, 16),
        [0, -0.025, 0.036],
        [0.055, 0.052, 0.074],
      ).rotation.x = 0.22;
    } else {
      const side = name.startsWith("left") ? -1 : 1;
      tip.quaternion.setFromUnitVectors(
        new THREE.Vector3(0, -1, 0),
        new THREE.Vector3(...sub(c, b)).normalize(),
      );
      part(
        tip,
        new THREE.SphereGeometry(0.031, 18, 14),
        [0, 0.005, 0],
        [0.82, 1, 1],
        "",
        0.78,
      );
      // Mirror the source hand at its wrist. Keep this as a named mesh so the
      // negative scale is handled by the renderer, not baked into triangles.
      part(
        tip,
        anatomicalMesh("hand"),
        [0, 0, 0],
        [side * 1.17, 1, 1.12],
        "director-hand",
      ).rotation.y = side * 0.3;
    }
  };
  const body = pivot(
    root,
    [0, hip, 0],
    "body",
    item.pose === "leaning" ? [0, 0, 12] : [0, 0, 0],
  );
  part(
    body,
    mannequinShell([
      [-0.11, 0.052, 0.066, 0.015, 0.066],
      [-0.087, 0.084, 0.083, 0.012, 0.077],
      [-0.034, 0.146, 0.104, 0.005, 0.054],
      [0.026, 0.168, 0.115, -0.003, 0.025],
      [0.07, 0.168, 0.115, -0.005, 0.014],
      [0.106, 0.151, 0.104, -0.005, 0.005],
      [0.123, 0.125, 0.089],
    ]),
    [0, 0, 0],
  );
  const torso = pivot(
    body,
    [0, 0.12, 0],
    "torso",
    item.pose === "bowing"
      ? [45, 0, 0]
      : item.pose === "phone"
        ? [8, 0, 0]
        : [0, 0, 0],
  );
  const female = item.body === "female";
  part(
    torso,
    mannequinShell([
      [-0.017, 0.107, 0.081],
      [0.008, 0.128, 0.094],
      [0.049, 0.135, 0.097],
      [0.088, 0.125, 0.09],
      [0.128, 0.138, 0.095],
      [0.17, 0.15, 0.103],
    ]),
    [0, 0, 0],
  );
  part(
    torso,
    mannequinShell(
      [
        [0.131, 0.142, 0.093, 0.006, -0.032],
        [0.144, 0.156, 0.104, 0.006, -0.03],
        [0.178, 0.174, 0.113, 0.006, -0.021],
        [0.227, female ? 0.185 : 0.197, 0.128, 0.009, -0.009],
        [0.277, female ? 0.193 : 0.207, 0.133, 0.003],
        [0.314, 0.196, 0.12, -0.003],
        [0.34, 0.171, 0.105, -0.003],
        [0.362, 0.124, 0.087],
        [0.375, 0.074, 0.069],
      ],
      48,
    ),
    [0, 0, 0],
  );
  part(
    torso,
    mannequinShell([
      [0.357, 0.061, 0.063],
      [0.38, 0.067, 0.068],
      [0.412, 0.057, 0.057],
      [0.445, 0.053, 0.056, -0.008],
      [0.46, 0.049, 0.052, -0.009],
    ]),
    [0, 0, 0],
  );
  const head = pivot(
    torso,
    [0, 0.459, 0],
    "head",
    item.pose === "phone"
      ? [25, 0, 0]
      : item.pose === "thinking"
        ? [10, -10, 5]
        : [0, 0, 0],
  );
  part(
    head,
    anatomicalMesh("head"),
    [0, 0.089 * proportions.head, 0.012],
    [proportions.head, proportions.head, proportions.head],
    "director-head-center",
  );
  for (const side of [-1, 1]) {
    const sideName = side === -1 ? "left" : "right";
    const x = side * 0.11,
      walking = item.pose === "walking";
    let knee: Vec3 = sitting
      ? [x, 0.55, 0.4]
      : [x, 0.49, walking ? side * 0.24 : 0.025];
    let foot: Vec3 = sitting
      ? [x, 0.08, 0.44]
      : [x, 0.08, walking ? side * 0.4 : 0.035];
    if (running) {
      knee = [x, side === 1 ? 0.85 : 0.45, side * 0.38];
      foot = [x, side === 1 ? 0.38 : 0.16, -0.3];
    }
    if (crouching) {
      knee = [side * 0.2, 0.32, 0.35];
      foot = [side * 0.18, 0.08, 0.02];
    }
    if (kneeling) {
      knee = [x, side === 1 ? 0.45 : 0.08, side * 0.38];
      foot = [x, 0.08, side === 1 ? 0.4 : -0.65];
    }
    if (item.pose === "fighting") {
      knee = [side * 0.22, 0.45, side * 0.22];
      foot = [side * 0.3, 0.08, side * 0.4];
    }

    if (item.pose === "double-kneeling") {
      knee = [x, 0.08, 0.13];
      foot = [x, 0.08, -0.28];
    }
    if (item.pose === "kicking" && side === 1) {
      knee = [x, 0.72, 0.4];
      foot = [x, 0.72, 0.83];
    }
    chain(
      body,
      [x, 0, 0],
      sub(knee, [0, hip, 0]),
      sub(foot, [0, hip, 0]),
      `${sideName}Hip`,
      `${sideName}Knee`,
      0.107,
      true,
      `${sideName}Foot`,
    );
    const shoulder: Vec3 = [side * 0.22, shoulders, 0];
    let elbow: Vec3 = [side * 0.3, shoulders - 0.26, 0.025],
      hand: Vec3 = [side * 0.32, shoulders - 0.52, 0.05];
    if (item.pose === "arms-up") {
      elbow = [side * 0.38, shoulders + 0.2, 0];
      hand = [side * 0.3, shoulders + 0.48, 0];
    }
    if (item.pose === "pointing" && side === 1) {
      elbow = [0.3, shoulders, 0.25];
      hand = [0.32, shoulders + 0.03, 0.55];
    }
    if (sitting) {
      elbow = [side * 0.27, shoulders - 0.27, 0.12];
      hand = [side * 0.17, shoulders - 0.32, 0.4];
    }
    if (walking) {
      elbow[2] = -side * 0.15;
      hand[2] = -side * 0.27;
    }
    if (item.pose === "t-pose") {
      elbow = [side * 0.48, shoulders, 0];
      hand = [side * 0.75, shoulders, 0];
    }
    if (item.pose === "waving" && side === 1) {
      elbow = [0.48, shoulders + 0.02, 0];
      hand = [0.48, shoulders + 0.32, 0.04];
    }
    if (item.pose === "crossed-arms") {
      elbow = [side * 0.28, shoulders - 0.26, 0.13];
      hand = [-side * 0.18, shoulders - 0.18, 0.23];
    }
    if (running || item.pose === "fighting") {
      elbow = [side * 0.28, shoulders - 0.22, running ? -side * 0.2 : 0.18];
      hand = [side * 0.2, shoulders + 0.04, running ? -side * 0.28 : 0.36];
    }
    if (crouching) {
      elbow = [side * 0.28, shoulders - 0.2, 0.22];
      hand = [side * 0.2, shoulders - 0.35, 0.4];
    }

    if (item.pose === "hands-on-hips") {
      elbow = [side * 0.48, shoulders - 0.18, 0];
      hand = [side * 0.18, hip + 0.12, 0.08];
    }
    if (item.pose === "thinking") {
      elbow = [side * 0.28, shoulders - 0.25, 0.15];
      hand =
        side === 1
          ? [0.05, shoulders + 0.12, 0.22]
          : [0.18, shoulders - 0.2, 0.22];
    }
    if (item.pose === "phone") {
      elbow = [side * 0.25, shoulders - 0.27, 0.12];
      hand = [side * 0.07, shoulders - 0.02, 0.39];
    }
    if (item.pose === "pushing") {
      elbow = [side * 0.3, shoulders - 0.04, 0.28];
      hand = [side * 0.22, shoulders, 0.56];
    }
    if (item.pose === "throwing" && side === 1) {
      elbow = [0.4, shoulders + 0.1, -0.12];
      hand = [0.35, shoulders + 0.37, -0.25];
    }
    if (item.pose === "kicking") {
      elbow = [side * 0.4, shoulders - 0.1, -side * 0.1];
      hand = [side * 0.58, shoulders - 0.28, -side * 0.2];
    }
    if (item.pose === "double-kneeling") {
      elbow = [side * 0.27, shoulders - 0.27, 0.1];
      hand = [side * 0.17, hip + 0.05, 0.23];
    }
    const origin: Vec3 = [0, hip + 0.12, 0];
    chain(
      torso,
      sub(shoulder, origin),
      sub(elbow, origin),
      sub(hand, origin),
      `${sideName}Shoulder`,
      `${sideName}Elbow`,
      0.073,
      false,
      `${sideName}Hand`,
    );
  }
  // Each articulated pivot gets one draw call for its rigid shell, even the
  // individual fingers. Crowd instances then share these merged geometries.
  root.traverse((node) => {
    const shells = node.children.filter(
      (child): child is THREE.Mesh =>
        child instanceof THREE.Mesh && !child.name && !child.children.length,
    );
    if (shells.length < 2) return;
    const geometries = shells.map((mesh) => {
      mesh.updateMatrix();
      return mesh.geometry.clone().applyMatrix4(mesh.matrix);
    });
    const shell = mergeGeometries(geometries);
    geometries.forEach((geometry) => geometry.dispose());
    if (shell) {
      node.remove(...shells);
      shells.forEach((mesh) => mesh.geometry.dispose());
      part(node, shell, [0, 0, 0]);
    }
  });
  return root;
}

// Reuse pivot geometry during animation and IK; only the angles change.
export function applyDirectorJoints(
  root: THREE.Object3D,
  joints: DirectorJoints,
) {
  root.traverse((node) => {
    const joint = node.userData.directorJoint as DirectorJoint | undefined;
    if (!joint) return;
    const base = node.userData.baseAngles as Vec3;
    node.rotation.set(
      ...(joints[joint].map((value, index) =>
        THREE.MathUtils.degToRad(value + base[index]!),
      ) as Vec3),
    );
  });
  root.updateWorldMatrix(true, true);
}
