import * as THREE from "three";
import head from "./director-anatomy/head.json";
import hand from "./director-anatomy/hand.json";

export function anatomicalMesh(part: "head" | "hand") {
  const shape = part === "head" ? head : hand;
  const mesh = new THREE.BufferGeometry();
  mesh.setAttribute(
    "position",
    new THREE.Float32BufferAttribute(
      shape.positions.map((value) => value / 100000),
      3,
    ),
  );
  mesh.setIndex(shape.indices);
  mesh.computeVertexNormals();
  return mesh;
}

// Horizontal oval sections. Lifting the sides opens the hip sockets and
// lets the chest plate overlap the waist without hiding its articulation.
type Section = [
  height: number,
  width: number,
  depth: number,
  forward?: number,
  sideLift?: number,
];
export function mannequinShell(sections: Section[], sides = 32) {
  const points: number[] = [],
    indices: number[] = [];
  for (const [height, width, depth, forward = 0, sideLift = 0] of sections) {
    for (let j = 0; j < sides; j++) {
      const angle = (j * 2 * Math.PI) / sides,
        x = Math.sin(angle);
      points.push(
        width * x,
        height + sideLift * x * x,
        forward + depth * Math.cos(angle),
      );
    }
  }
  for (let i = 0; i < sections.length - 1; i++) {
    for (let j = 0; j < sides; j++) {
      const a = i * sides + j,
        b = i * sides + ((j + 1) % sides);
      indices.push(a, b, a + sides, b, b + sides, a + sides);
    }
  }
  // Close both ends so a bent joint also looks solid from underneath.
  for (const row of [0, sections.length - 1]) {
    const [height, , , forward = 0] = sections[row]!;
    const center = points.length / 3,
      base = row * sides;
    points.push(0, height, forward);
    for (let j = 0; j < sides; j++) {
      const a = base + j,
        b = base + ((j + 1) % sides);
      if (row === 0) indices.push(center, b, a);
      else indices.push(center, a, b);
    }
  }
  const shape = new THREE.BufferGeometry();
  shape.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
  shape.setIndex(indices);
  shape.computeVertexNormals();
  return shape;
}
