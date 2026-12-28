import * as THREE from "three";
import { buildDirectorRig } from "./director-rig";
import {
  directorBodies,
  type DirectorObject,
  type Vec3,
} from "./director-studio";

export function buildDirectorObject(item: DirectorObject) {
  if (item.kind === "crowd") {
    const crowd = new THREE.Group();
    const actor = buildDirectorObject({
      ...item,
      kind: "actor",
      dimensions: [1, 1, 1],
    });
    for (let row = 0; row < item.crowd.rows; row++)
      for (let column = 0; column < item.crowd.columns; column++) {
        const person = row === 0 && column === 0 ? actor : actor.clone(true);
        person.position.set(
          (column - (item.crowd.columns - 1) / 2) * item.crowd.spacing,
          0,
          (row - (item.crowd.rows - 1) / 2) * item.crowd.spacing,
        );
        crowd.add(person);
      }
    const root = new THREE.Group();
    crowd.scale.fromArray(item.dimensions);
    root.add(crowd);
    root.userData.id = item.id;
    return root;
  }
  const group = new THREE.Group();
  const material = new THREE.MeshStandardMaterial({
    color: item.color,
    roughness: item.kind === "actor" ? 0.62 : 0.72,
    vertexColors: item.kind === "actor",
  });
  const part = (
    geometry: THREE.BufferGeometry,
    position: Vec3,
    scale: Vec3 = [1, 1, 1],
  ) => {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.fromArray(position);
    mesh.scale.fromArray(scale);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    group.add(mesh);
    return mesh;
  };
  if (item.kind === "actor") {
    group.add(buildDirectorRig(item, material));
  } else if (item.kind === "sphere")
    part(new THREE.SphereGeometry(0.5, 24, 16), [0, 0.5, 0]);
  else if (item.kind === "cylinder")
    part(new THREE.CylinderGeometry(0.45, 0.45, 1, 24), [0, 0.5, 0]);
  else if (item.kind === "wall")
    part(new THREE.BoxGeometry(4, 3, 0.15), [0, 1.5, 0]);
  else part(new THREE.BoxGeometry(1, 1, 1), [0, 0.5, 0]);
  const proportions =
    item.kind === "actor"
      ? directorBodies.find((body) => body.id === item.body)!.proportions
      : [1, 1, 1];
  group.scale.set(
    ...(item.dimensions.map(
      (n, i) =>
        n *
        proportions[i]! *
        (i === 0 && item.kind === "actor" && item.mirrored ? -1 : 1),
    ) as Vec3),
  );
  const root = new THREE.Group();
  root.add(group);
  root.userData.id = item.id;
  return root;
}
