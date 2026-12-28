import { Headset, Picture, VideoCamera } from "@element-plus/icons-vue";
import { artwork } from "./artwork";
import type { Model } from "./api";
import { mediaCategory } from "./model-access";

export const mediaLabels: Record<string, string> = {
  image: "图片",
  audio: "音频",
  video: "视频",
  text: "文本",
};
export const taskLabels: Record<string, string> = {
  text_to_image: "文生图",
  image_to_image: "图生图",
  text_to_audio: "文本转音频",
  text_to_video: "文生视频",
  image_to_video: "图生视频",
  text_to_text: "文本",
  video_to_video: "视频处理",
};
export { roleLabels } from "./file-inputs";
export function catalogCategory(model: Model) {
  return mediaCategory(model);
}
export function mediaIcon(modality: string) {
  return modality === "audio"
    ? Headset
    : modality === "video"
      ? VideoCamera
      : Picture;
}
export const isSpeech = (model: Model) =>
  model.modality === "audio" &&
  ("speaker" in model.parameters ||
    "speaker" in model.defaults ||
    "voice" in model.parameters);
export function starterModel(models: Model[], modality = "image") {
  const candidates = models.filter(
    (model) => model.modality === modality && !model.file_inputs?.min_files,
  );
  return (
    candidates.find((model) => {
      const required = model.input_schema?.required;
      return (
        !Array.isArray(required) ||
        required.every((name) => model.defaults[String(name)] !== undefined)
      );
    }) || candidates[0]
  );
}
export function samplePrompt(model: Model, example: number) {
  if (isSpeech(model)) return "欢迎来到 HiSpeed。让我们用声音讲述今天的故事。";
  if (model.modality === "audio")
    return "为海边日落创作一段舒缓的音乐，使用钢琴和弦乐，节奏轻盈。";
  if (model.task_type === "image_to_video")
    return "镜头缓慢向前推进，保留参考画面的主体与色调，呈现自然流畅的运动。";
  if (model.modality === "video")
    return "海边的清晨，镜头沿着海岸线缓慢推进，海浪轻轻拍打礁石。";
  if (model.task_type === "image_to_image")
    return "保留参考图中的主体，将画面改为柔和的日落光线。";
  return (artwork[example] || artwork[0]!).prompt;
}
