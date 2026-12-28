import type { Vec3 } from "./director-studio";

export const directorCameraPresets: {
  id: string;
  label: string;
  offset: Vec3;
  lens: number;
  head?: boolean;
  roll?: number;
}[] = [
  { id: "medium", label: "正面中景", offset: [0, 0.1, 3.5], lens: 50 },
  { id: "close", label: "正面特写", offset: [0, 0, 1.4], lens: 65, head: true },
  { id: "wide", label: "正面全景", offset: [0, 0.3, 5], lens: 35 },
  { id: "side", label: "侧面跟拍", offset: [3.5, 0.1, 0], lens: 50 },
  { id: "side-wide", label: "侧面远景", offset: [7, 1, 0], lens: 35 },
  { id: "reverse", label: "背面中景", offset: [0, 0.1, -3.5], lens: 50 },
  { id: "high", label: "俯拍全景", offset: [0, 4, 5], lens: 35 },
  { id: "diagonal", label: "45° 俯拍", offset: [3, 4.2, 3], lens: 50 },
  { id: "low", label: "低角度仰拍", offset: [0, -0.8, 3.5], lens: 50 },
  { id: "low-wide", label: "低角度广角", offset: [1.5, -0.8, 3], lens: 24 },
  {
    id: "shoulder-left",
    label: "过肩镜头（左）",
    offset: [-0.65, 0.35, 2.5],
    lens: 65,
    head: true,
  },
  {
    id: "shoulder-right",
    label: "过肩镜头（右）",
    offset: [0.65, 0.35, 2.5],
    lens: 65,
    head: true,
  },
  { id: "overhead", label: "鸟瞰", offset: [0, 8, 0.01], lens: 35 },
  { id: "dutch", label: "荷兰角", offset: [0, 0.1, 3.5], lens: 50, roll: 15 },
];
