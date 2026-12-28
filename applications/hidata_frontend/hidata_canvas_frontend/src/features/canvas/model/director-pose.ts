import type { DirectorObject, DirectorPose, Vec3 } from "./director-studio";

export type DirectorJoint =
  | "body"
  | "torso"
  | "head"
  | "leftShoulder"
  | "rightShoulder"
  | "leftElbow"
  | "rightElbow"
  | "leftHip"
  | "rightHip"
  | "leftKnee"
  | "rightKnee";
export type DirectorJoints = Record<DirectorJoint, Vec3>;
export const directorJointControls: {
  id: DirectorJoint;
  label: string;
  axes: { index: number; label: string; limit: number }[];
}[] = [
  {
    id: "body",
    label: "身体重心",
    axes: [
      { index: 0, label: "前后倾", limit: 60 },
      { index: 1, label: "转身", limit: 90 },
      { index: 2, label: "侧倾", limit: 60 },
    ],
  },
  {
    id: "torso",
    label: "躯干",
    axes: [
      { index: 0, label: "前后倾", limit: 90 },
      { index: 1, label: "扭转", limit: 90 },
      { index: 2, label: "侧倾", limit: 60 },
    ],
  },
  {
    id: "head",
    label: "头部",
    axes: [
      { index: 0, label: "点头", limit: 80 },
      { index: 1, label: "转头", limit: 90 },
      { index: 2, label: "歪头", limit: 60 },
    ],
  },
  ...(["left", "right"] as const).flatMap((side) => {
    const label = side === "left" ? "左" : "右";
    return [
      {
        id: `${side}Shoulder` as DirectorJoint,
        label: `${label}肩`,
        axes: [
          { index: 0, label: "前后举", limit: 180 },
          { index: 1, label: "扭转", limit: 120 },
          { index: 2, label: "侧举", limit: 180 },
        ],
      },
      {
        id: `${side}Elbow` as DirectorJoint,
        label: `${label}肘`,
        axes: [{ index: 0, label: "弯曲", limit: 140 }],
      },
      {
        id: `${side}Hip` as DirectorJoint,
        label: `${label}髋`,
        axes: [
          { index: 0, label: "前后抬", limit: 140 },
          { index: 1, label: "扭转", limit: 90 },
          { index: 2, label: "外展", limit: 90 },
        ],
      },
      {
        id: `${side}Knee` as DirectorJoint,
        label: `${label}膝`,
        axes: [{ index: 0, label: "弯曲", limit: 140 }],
      },
    ];
  }),
];
export function readDirectorJoints(value?: unknown): DirectorJoints {
  const raw =
    value && typeof value === "object"
      ? (value as Record<string, unknown>)
      : {};
  return Object.fromEntries(
    directorJointControls.map((joint) => {
      const input = raw[joint.id],
        vector: Vec3 = [0, 0, 0];
      for (const axis of joint.axes) {
        const n = Array.isArray(input) ? input[axis.index] : 0;
        vector[axis.index] =
          typeof n === "number" && Number.isFinite(n)
            ? Math.max(-axis.limit, Math.min(axis.limit, n))
            : 0;
      }
      return [joint.id, vector];
    }),
  ) as DirectorJoints;
}
export type DirectorPosePreset = {
  id: string;
  name: string;
  pose: DirectorPose;
  joints: DirectorJoints;
  mirrored: boolean;
};
export type DirectorPoseValue = Pick<
  DirectorObject,
  "pose" | "joints" | "mirrored"
>;
export function copyDirectorPose(item: DirectorPoseValue): DirectorPoseValue {
  return {
    pose: item.pose,
    joints: readDirectorJoints(item.joints),
    mirrored: item.mirrored === true,
  };
}
