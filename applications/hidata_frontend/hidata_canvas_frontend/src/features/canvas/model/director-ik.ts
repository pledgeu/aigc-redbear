import * as THREE from "three";
import {
  directorJointControls,
  readDirectorJoints,
  type DirectorJoints,
  type DirectorJoint,
} from "./director-pose";
import { applyDirectorJoints } from "./director-rig";
export const directorEffectors = [
  { id: "leftHand", label: "左手", upper: "leftShoulder", lower: "leftElbow" },
  {
    id: "rightHand",
    label: "右手",
    upper: "rightShoulder",
    lower: "rightElbow",
  },
  { id: "leftFoot", label: "左脚", upper: "leftHip", lower: "leftKnee" },
  { id: "rightFoot", label: "右脚", upper: "rightHip", lower: "rightKnee" },
] as const;
export type DirectorEffector = (typeof directorEffectors)[number]["id"];
/** Bounded coordinate descent on actual world-space pivots, including mirrored/scaled parents. */
export function solveDirectorIK(
  root: THREE.Object3D,
  effector: DirectorEffector,
  target: THREE.Vector3,
  current: DirectorJoints,
) {
  const chain = directorEffectors.find((item) => item.id === effector)!;
  const tip = root.getObjectByName(`landmark-${effector}`);
  if (!tip || !target.toArray().every(Number.isFinite))
    throw new Error("当前对象不支持此 IK 末端");
  const joints = readDirectorJoints(current),
    point = new THREE.Vector3();
  const controls = [chain.lower, chain.upper].flatMap((id) =>
    directorJointControls
      .find((item) => item.id === id)!
      .axes.map((axis) => ({ joint: id as DirectorJoint, ...axis })),
  );
  const evaluate = () => {
    applyDirectorJoints(root, joints);
    return tip.getWorldPosition(point).distanceToSquared(target);
  };
  let best = evaluate();
  // Larger steps escape a straight-limb singularity; finer passes converge without oscillation.
  for (const step of [30, 15, 7, 3, 1, 0.3, 0.1]) {
    for (let pass = 0; pass < 18; pass++) {
      let improved = false;
      for (const control of controls) {
        const original = joints[control.joint][control.index]!,
          candidates = [
            Math.max(-control.limit, original - step),
            Math.min(control.limit, original + step),
          ];
        let value = original;
        for (const candidate of candidates) {
          joints[control.joint][control.index] = candidate;
          const error = evaluate();
          if (error < best - 1e-12) {
            best = error;
            value = candidate;
            improved = true;
          }
        }
        joints[control.joint][control.index] = value;
      }
      if (!improved || best < 1e-7) break;
    }
  }
  applyDirectorJoints(root, joints);
  return {
    joints,
    distance: Math.sqrt(tip.getWorldPosition(point).distanceToSquared(target)),
    position: point.toArray(),
  };
}
