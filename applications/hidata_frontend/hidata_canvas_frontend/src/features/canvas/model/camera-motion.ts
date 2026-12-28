export type CameraMotion = {
  id: string;
  name: string;
  category: string;
  prompt: string;
  preview: number;
  image?: string;
};
export const cameraMotions: CameraMotion[] = [
  {
    id: "motion-1",
    name: "固定镜头",
    category: "基础运镜",
    prompt: "锁定机位、焦距与构图，相机全程静止，仅主体和环境自然运动。",
    preview: 1,
  },
  {
    id: "motion-2",
    name: "跟随拍摄",
    category: "基础运镜",
    prompt: "相机平稳跟随主体运动，保持距离与景别，背景产生真实视差。",
    preview: 2,
  },
  {
    id: "motion-3",
    name: "盘旋抬升",
    category: "复合运镜",
    prompt: "相机围绕主体盘旋并缓慢升高，由平视逐渐转为俯视，动作连续。",
    preview: 3,
  },
  {
    id: "motion-4",
    name: "盘旋下降",
    category: "复合运镜",
    prompt: "相机围绕主体盘旋并缓慢下降，由俯视逐渐接近平视，保持主体居中。",
    preview: 4,
  },
  {
    id: "motion-5",
    name: "镜头上摇",
    category: "基础运镜",
    prompt: "机位不移动，相机绕水平轴从下向上摇摄，逐渐展示主体上方空间。",
    preview: 5,
  },
  {
    id: "motion-6",
    name: "镜头下摇",
    category: "基础运镜",
    prompt: "机位不移动，相机绕水平轴从上向下摇摄，逐渐展示主体下方空间。",
    preview: 6,
  },
  {
    id: "motion-7",
    name: "镜头左摇",
    category: "基础运镜",
    prompt: "机位不移动，相机绕垂直轴平稳向左摇摄，展示左侧场景。",
    preview: 7,
  },
  {
    id: "motion-8",
    name: "镜头右摇",
    category: "基础运镜",
    prompt: "机位不移动，相机绕垂直轴平稳向右摇摄，展示右侧场景。",
    preview: 8,
  },
  {
    id: "motion-9",
    name: "镜头上升",
    category: "基础运镜",
    prompt: "相机机位垂直上升，朝向和焦距保持稳定，以真实视差揭示高处空间。",
    preview: 9,
  },
  {
    id: "motion-10",
    name: "镜头下降",
    category: "基础运镜",
    prompt: "相机机位垂直下降，朝向和焦距保持稳定，以真实视差接近地面。",
    preview: 10,
  },
  {
    id: "motion-11",
    name: "镜头左移",
    category: "基础运镜",
    prompt: "相机水平向左移动，朝向不变，前中后景产生自然视差。",
    preview: 11,
  },
  {
    id: "motion-12",
    name: "镜头右移",
    category: "基础运镜",
    prompt: "相机水平向右移动，朝向不变，前中后景产生自然视差。",
    preview: 12,
  },
  {
    id: "motion-13",
    name: "镜头前推",
    category: "基础运镜",
    prompt: "相机沿光轴向主体推进，焦距不变，景别由远至近，产生真实空间视差。",
    preview: 13,
  },
  {
    id: "motion-14",
    name: "镜头后移",
    category: "基础运镜",
    prompt: "相机沿光轴向后移动，焦距不变，景别由近至远，逐渐展示环境。",
    preview: 14,
  },
  {
    id: "motion-15",
    name: "变焦推进",
    category: "变焦与光学",
    prompt:
      "固定相机位置，逐渐增加焦距，画面由广角向长焦收紧，不产生机位移动视差。",
    preview: 15,
  },
  {
    id: "motion-16",
    name: "变焦拉远",
    category: "变焦与光学",
    prompt: "固定相机位置，逐渐减小焦距，画面由长焦向广角展开。",
    preview: 16,
  },
  {
    id: "motion-17",
    name: "柯克变焦",
    category: "变焦与光学",
    prompt:
      "相机后移同时增加焦距，主体画面尺寸保持稳定，背景透视产生明显压缩变化，形成希区柯克变焦效果。",
    preview: 17,
  },
  {
    id: "motion-18",
    name: "环绕拍摄",
    category: "复合运镜",
    prompt:
      "相机沿圆弧围绕主体平稳移动，始终朝向主体，保持主体比例和身份一致。",
    preview: 18,
  },
  {
    id: "motion-19",
    name: "滚筒旋转",
    category: "复合运镜",
    prompt: "相机绕镜头光轴滚转，画面地平线连续旋转，主体保持在画面中心。",
    preview: 19,
  },
  {
    id: "motion-20",
    name: "第一视角",
    category: "视角与风格",
    prompt:
      "采用人物眼睛所在位置的第一人称视角，视线与动作同步，保留轻微自然运动。",
    preview: 20,
  },
  {
    id: "motion-21",
    name: "无人机",
    category: "视角与风格",
    prompt: "无人机低空平稳飞行，掠过环境并向前推进，呈现流畅空间穿行与纵深。",
    preview: 21,
  },
  {
    id: "motion-22",
    name: "高空航拍",
    category: "视角与风格",
    prompt: "从高空鸟瞰场景，相机缓慢前行，展现地形、建筑和整体空间关系。",
    preview: 22,
  },
  {
    id: "motion-23",
    name: "手持拍摄",
    category: "视角与风格",
    prompt:
      "手持相机跟随场景，保留轻微呼吸感与自然晃动，主体清晰，避免无规律剧烈震动。",
    preview: 23,
  },
  {
    id: "motion-24",
    name: "缓慢推进",
    category: "节奏与速度",
    prompt: "以缓慢均匀速度向主体推进，焦距不变，逐步强化主体情绪与细节。",
    preview: 13,
  },
  {
    id: "motion-25",
    name: "快速推进",
    category: "节奏与速度",
    prompt: "相机快速向主体推进，在主体前平稳减速，保持主体清晰与空间连续。",
    preview: 13,
  },
  {
    id: "motion-26",
    name: "快速拉远",
    category: "节奏与速度",
    prompt: "相机由主体近景快速后退至环境全景，逐渐揭示主体所在空间。",
    preview: 14,
  },
  {
    id: "motion-27",
    name: "左侧跟拍",
    category: "基础运镜",
    prompt: "从主体左侧平行跟拍，保持侧面轮廓、拍摄距离和移动速度稳定。",
    preview: 2,
  },
  {
    id: "motion-28",
    name: "右侧跟拍",
    category: "基础运镜",
    prompt: "从主体右侧平行跟拍，保持侧面轮廓、拍摄距离和移动速度稳定。",
    preview: 2,
  },
  {
    id: "motion-29",
    name: "前方倒退跟拍",
    category: "基础运镜",
    prompt:
      "相机在主体前方同步后退，正面跟随前进中的主体，保持面部和景别稳定。",
    preview: 2,
  },
  {
    id: "motion-30",
    name: "背后跟拍",
    category: "基础运镜",
    prompt: "相机从主体背后平稳跟随，展示行进方向和沿途环境，避免穿越身体。",
    preview: 2,
  },
  {
    id: "motion-31",
    name: "低机位跟拍",
    category: "视角与风格",
    prompt: "从接近地面的低机位跟随主体，仰视构图突出主体尺度和运动力量。",
    preview: 20,
  },
  {
    id: "motion-32",
    name: "高机位俯拍",
    category: "视角与风格",
    prompt: "从高机位向下俯拍并缓慢移动，清楚展示主体与地面环境的空间关系。",
    preview: 22,
  },
  {
    id: "motion-33",
    name: "垂直俯拍",
    category: "视角与风格",
    prompt: "相机位于主体正上方，镜头垂直向下，保持几何构图与顶视角。",
    preview: 22,
  },
  {
    id: "motion-34",
    name: "贴地飞行",
    category: "视角与风格",
    prompt: "相机贴近地面向前飞行，地面纹理快速掠过，保持平滑轨迹并避开障碍。",
    preview: 21,
  },
  {
    id: "motion-35",
    name: "穿越镜头",
    category: "复合运镜",
    prompt: "相机沿连续轨迹穿过门窗等开放通道，前后空间自然衔接，不穿透实体。",
    preview: 21,
  },
  {
    id: "motion-36",
    name: "前景遮挡揭示",
    category: "复合运镜",
    prompt: "相机横移，从前景遮挡物后逐渐显露主体，利用真实视差完成揭示。",
    preview: 11,
  },
  {
    id: "motion-37",
    name: "摇臂越顶",
    category: "复合运镜",
    prompt: "相机从低位升起，越过主体上方，逐渐揭示主体身后的场景。",
    preview: 9,
  },
  {
    id: "motion-38",
    name: "半环绕",
    category: "复合运镜",
    prompt: "围绕主体完成约180度的半圆弧运镜，保持主体位置和运动方向连贯。",
    preview: 18,
  },
  {
    id: "motion-39",
    name: "360度环绕",
    category: "复合运镜",
    prompt: "围绕主体完成一周360度水平环绕，首尾空间关系闭合，主体始终清晰。",
    preview: 18,
  },
  {
    id: "motion-40",
    name: "推近并上摇",
    category: "复合运镜",
    prompt: "相机向前推进同时缓慢上摇，由主体局部过渡到面部及上方空间。",
    preview: 5,
  },
  {
    id: "motion-41",
    name: "拉远并抬升",
    category: "复合运镜",
    prompt: "相机后退同时升高，从主体近景展开到高位环境全景。",
    preview: 14,
  },
  {
    id: "motion-42",
    name: "横移并环绕",
    category: "复合运镜",
    prompt: "相机先横向移动再自然衔接圆弧环绕，轨迹连续，无突兀方向切换。",
    preview: 18,
  },
  {
    id: "motion-43",
    name: "甩镜转场",
    category: "节奏与速度",
    prompt: "相机快速水平甩动，形成方向一致的运动模糊，再稳定在目标构图。",
    preview: 7,
  },
  {
    id: "motion-44",
    name: "渐进加速",
    category: "节奏与速度",
    prompt: "相机沿前进轨迹从缓慢逐步加速，速度曲线平滑，保持运动方向一致。",
    preview: 13,
  },
  {
    id: "motion-45",
    name: "渐进减速",
    category: "节奏与速度",
    prompt: "相机沿前进轨迹由快速逐步减速，在目标构图前柔和停稳。",
    preview: 13,
  },
  {
    id: "motion-46",
    name: "长焦压缩",
    category: "变焦与光学",
    prompt: "使用长焦镜头远距离平稳跟拍，突出前后景空间压缩和浅景深。",
    preview: 15,
  },
  {
    id: "motion-47",
    name: "广角逼近",
    category: "变焦与光学",
    prompt: "使用广角镜头近距离推进，强调前景放大、透视张力与环境纵深。",
    preview: 15,
  },
  {
    id: "motion-48",
    name: "焦点转移",
    category: "变焦与光学",
    prompt:
      "机位和焦距保持固定，将焦点从前景主体平滑转移至背景目标，景深变化自然。",
    preview: 1,
  },
];
export function cameraMotionLabel(motion: Pick<CameraMotion, "name">): string {
  const name = motion.name.replace(/[{}]/g, "").trim();
  return name.includes("镜头") ? name : `镜头${name}`;
}
/** Upgrade the previously exposed instruction block to a compact editor token. */
export function compactCameraMotionPrompt(prompt: string): string {
  return String(prompt || "").replace(
    /【运镜要求】([^：\n]+)：[\s\S]*?【运镜结束】/g,
    (_all, name) => `@{指令:运镜:${cameraMotionLabel({ name })}}`,
  );
}
export function applyCameraMotion(
  prompt: string,
  motion: CameraMotion,
): string {
  const clean = compactCameraMotionPrompt(prompt)
    .replace(/@\{指令:运镜:[^{}]+\}/g, "")
    .trim();
  return `@{指令:运镜:${cameraMotionLabel(motion)}}${clean ? "\n" + clean : ""}`;
}
/** Expand only a present tag; deleting the tag also removes its execution effect. */
export function expandCameraMotionPrompt(
  cleanPrompt: string,
  snapshot?: Pick<CameraMotion, "id" | "name" | "prompt">,
): string {
  return cleanPrompt.replace(/【运镜：([^】]+)】/g, (token, label) => {
    const motion =
      snapshot && cameraMotionLabel(snapshot) === label
        ? snapshot
        : cameraMotions.find(
            (item) => cameraMotionLabel(item) === label || item.name === label,
          );
    if (!motion) return token;
    return `【运镜要求】${motion.name}：${motion.prompt} 保持主体身份、场景结构和跨帧连续性，除非另有要求，不增加剪辑切镜。【运镜结束】`;
  });
}
