import type { CanvasNodeType } from "@/entities/canvas/model/types";

export type PromptCommandKind = "时间" | "镜头" | "运镜" | "速度";

export type VideoReferenceMode =
  "first_frame" | "first_last" | "omni_reference";

export const imageModelOptions = [
  "Seedream5.0 Lite",
  "Nano Banana",
  "Nano Banana pro",
  "Nano Banana 2",
  "Nano Banana edit",
  "Nano Banana pro edit",
  "Nano Banana 2 edit",
  "GPT image 2",
  "GPT image 2 edit",
  "Grok 2 Image",
  "Grok Image",
  "Grok Image Quality",
];

export const videoModelOptions = [
  "Seedance2.0",
  "Seedance2.0 fast",
  "Seedance2.0 mini",
  "Seedance2.5",
  "移动云 Seedance2.0",
  "百炼 Kling V3",
  "百炼 Kling V3 Omni",
  "Wan 2.2 Animate Mix",
  "Grok Video",
  "MiniMax H3",
  "HappyHorse 1.1 T2V",
  "HappyHorse 1.1 I2V",
  "HappyHorse 1.1 R2V",
  "HappyHorse T2V",
  "HappyHorse I2V",
  "HappyHorse R2V",
  "HappyHorse Video Edit",
];

export const textModelOptions = ["Kimi K3", "Doubao 2.1 Pro"];
export const musicModelOptions = ["Speech 2.8 HD", "Seed ICL 2.0"];
export const defaultTextModel = "Kimi K3";
export const musicEmotionOptions = [
  { label: "无", value: "" },
  { label: "高兴", value: "happy" },
  { label: "悲伤", value: "sad" },
  { label: "愤怒", value: "angry" },
  { label: "害怕", value: "fear" },
  { label: "厌恶", value: "disgust" },
  { label: "惊讶", value: "surprise" },
  { label: "中性", value: "neutral" },
  { label: "低语", value: "whisper" },
];
export const audioOutputFormats = ["mp3", "wav", "pcm", "ogg", "opus"];
export const audioSampleRates = [
  8000, 16000, 22050, 24000, 32000, 44100, 48000,
];
export const audioBitRates = [32000, 64000, 128000, 192000];
export const defaultSystemSpeaker = "zh_female_vv_uranus_bigtts";
export const defaultClonedSpeaker = "S_fHtpgP392";
export const personalMentionFolders = ["收藏", "恋人", "角色"];
export const teamMentionFolders = [
  "角色",
  "场景",
  "道具",
  "风格",
  "音效",
  "Others",
];
export const promptMentionCommands: PromptCommandKind[] = [
  "时间",
  "镜头",
  "运镜",
  "速度",
];
export const promptCommandOptions: Record<
  Exclude<PromptCommandKind, "时间">,
  string[]
> = {
  镜头: ["特写", "近景", "中景", "全景", "大远景", "过肩镜头", "第一人称视角"],
  运镜: [
    "静止",
    "手持",
    "推镜头",
    "拉镜头",
    "向左平摇",
    "向右平摇",
    "向上垂直摇",
    "向下垂直摇",
    "向前推进",
    "向后拉远",
    "向左平移",
    "向右平移",
    "摇臂上升",
    "摇臂下降",
    "跟随镜头",
    "环绕镜头",
    "无人机航拍",
    "360度旋转",
  ],
  速度: ["自动", "慢动作", "逐渐加速", "闪入", "闪出", "子弹时间", "英雄时刻"],
};

export const audioWaveformBars = [
  58, 82, 46, 70, 92, 54, 76, 42, 68, 88, 51, 63, 39, 55, 81, 96, 67, 43, 72,
  90, 48, 62, 85, 57, 74, 45, 69, 93, 52, 78, 41, 66, 87, 59, 73, 44, 64, 91,
  50, 80, 56, 71, 40, 61, 84, 49, 75, 53,
];

export const imageRatios = ["21:9", "2:1", "16:9", "4:3", "1:1", "3:4", "9:16"];
export const videoRatios = ["21:9", "16:9", "4:3", "1:1", "3:4", "9:16"];
export const imageQualities = ["1k", "2k", "4k"];
export const videoResolutions = ["480p", "720p", "1080p", "2k", "4k"];
export const videoDurations = Array.from(
  { length: 12 },
  (_, index) => index + 4,
);
export const imageModes = [
  { label: "图片生成", value: "generate" },
  { label: "图片编辑", value: "edit" },
];
export const videoReferenceModes: Array<{
  label: string;
  value: VideoReferenceMode;
  disabled?: boolean;
}> = [
  { label: "首帧参考", value: "first_frame" },
  { label: "首尾帧", value: "first_last" },
  { label: "全能参考", value: "omni_reference" },
];
export const assetLibraryKinds: Array<{
  key: "all" | "image" | "video" | "audio";
  text: string;
}> = [
  { key: "all", text: "全部" },
  { key: "image", text: "图片" },
  { key: "video", text: "视频" },
  { key: "audio", text: "音频" },
];

export const imageModelCapabilities: Record<
  string,
  { text: boolean; reference: boolean }
> = {
  "Seedream5.0 Lite": { text: true, reference: true },
  "Nano Banana": { text: true, reference: false },
  "Nano Banana pro": { text: true, reference: false },
  "Nano Banana 2": { text: true, reference: false },
  "Nano Banana edit": { text: false, reference: true },
  "Nano Banana pro edit": {
    text: false,
    reference: true,
  },
  "Nano Banana 2 edit": {
    text: false,
    reference: true,
  },
  "GPT image 2": { text: true, reference: false },
  "GPT image 2 edit": {
    text: false,
    reference: true,
  },
  "Grok 2 Image": { text: true, reference: false },
  "Grok Image": { text: true, reference: true },
  "Grok Image Quality": { text: true, reference: true },
};

type VideoCapability = {
  modes: Array<"t2v" | "i2v" | "r2v" | "v2v" | "any">;
  resolutions: string[];
};

export const videoModelCapabilities: Record<string, VideoCapability> = {
  "Seedance2.0": {
    modes: ["t2v", "i2v", "r2v", "v2v"],
    resolutions: ["480p", "720p", "1080p", "4k"],
  },
  "Seedance2.0 fast": {
    modes: ["t2v", "i2v", "r2v", "v2v"],
    resolutions: ["480p", "720p", "1080p", "4k"],
  },
  "Seedance2.0 mini": {
    modes: ["t2v", "i2v", "r2v", "v2v"],
    resolutions: ["480p", "720p", "1080p", "4k"],
  },
  "Seedance2.5": {
    modes: ["t2v", "i2v", "r2v", "v2v"],
    resolutions: ["480p", "720p", "1080p", "4k"],
  },
  "移动云 Seedance2.0": {
    modes: ["t2v", "i2v", "r2v", "v2v"],
    resolutions: ["480p", "720p", "1080p"],
  },
  "百炼 Kling V3": {
    modes: ["t2v", "i2v"],
    resolutions: ["720p", "1080p"],
  },
  "百炼 Kling V3 Omni": {
    modes: ["t2v", "i2v", "r2v", "v2v"],
    resolutions: ["720p", "1080p"],
  },
  "Wan 2.2 Animate Mix": {
    modes: ["v2v"],
    resolutions: ["720p"],
  },
  "Grok Video": {
    modes: ["t2v", "i2v", "r2v"],
    resolutions: ["480p", "720p"],
  },
  "MiniMax H3": {
    modes: ["t2v", "i2v", "r2v", "v2v"],
    resolutions: ["2k"],
  },
  "HappyHorse 1.1 T2V": {
    modes: ["t2v"],
    resolutions: ["720p", "1080p"],
  },
  "HappyHorse 1.1 I2V": {
    modes: ["i2v"],
    resolutions: ["720p", "1080p"],
  },
  "HappyHorse 1.1 R2V": {
    modes: ["r2v"],
    resolutions: ["720p", "1080p"],
  },
  "HappyHorse T2V": {
    modes: ["t2v"],
    resolutions: ["720p", "1080p"],
  },
  "HappyHorse I2V": {
    modes: ["i2v"],
    resolutions: ["720p", "1080p"],
  },
  "HappyHorse R2V": {
    modes: ["r2v"],
    resolutions: ["720p", "1080p"],
  },
  "HappyHorse Video Edit": {
    modes: ["v2v"],
    resolutions: ["720p", "1080p"],
  },
};
export const audioReferenceVideoModels = new Set([
  'token6688-stable-happywan', 'alibailian-happywan', 'alibailian-happywan-prime', 'Hi HappyWan', 'Hi HappyWan 快速版',
  'token6688-stable-seedance-2-0', 'Hi SD2.0', 'token6688-stable-seedance-2-0-fast', 'Hi SD2.0-fast', 'token6688-stable-seedance-2-0-mini', 'Hi SD2.0-mini', 'token6688-stable-seedance-2-0-promo-fast', 'Hi SD2.0 · 按秒 Fast', 'token6688-stable-seedance-2-0-promo-mini', 'Hi SD2.0 · 按秒 Mini', 'token6688-stable-seedance-2-0-special-full', 'Hi SD2.0 · 15秒满血', 'token6688-stable-seedance-2-0-special-fast', 'Hi SD2.0 · 15秒 Fast', 'token6688-stable-seedance-2-0-special-mini', 'Hi SD2.0 · 15秒 Mini', 'token6688-stable-seedance-2-5-special', 'Hi seedance2.5 · 30秒', 'token6688-stable-seedance-2-5-special-flash', 'Hi seedance2.5 · 30秒 Flash',
  "Seedance2.0",
  "Seedance2.0 fast",
  "Seedance2.0 mini",
  "Seedance2.5",
  "移动云 Seedance2.0",
  "MiniMax H3",
]);

export const nodeDefinitions: Record<
  CanvasNodeType,
  {
    name: string;
    icon: string;
    inputs: string[];
    outputs: string[];
    placeholder: string;
  }
> = {
  text: {
    name: "Text",
    icon: "ph-text-align-left",
    inputs: ["input"],
    outputs: ["output", "prompt_desc"],
    placeholder: "输入提示词、分镜描述或要传给下游的文本",
  },
  image: {
    name: "Image",
    icon: "ph-image-square",
    inputs: ["prompt", "reference_images"],
    outputs: ["image_url", "cdn", "reference_images", "output"],
    placeholder:
      "可直接文字生图，或上传图片，输入文字指令对图片进行编辑，如：移除路边小雪堆",
  },
  video: {
    name: "Video",
    icon: "ph-video-camera",
    inputs: ["prompt", "reference_images", "video_url", "audio_url"],
    outputs: ["video_url", "task_id", "output"],
    placeholder: "可直接文字生成视频，或上传图片，输入文字指令让画面动起来",
  },
  music: {
    name: "Music",
    icon: "ph-music-notes",
    inputs: ["prompt", "video_url"],
    outputs: ["audio_url", "output"],
    placeholder: "输入要合成的文字...",
  },
};
