import type { Model } from "./api";

export const TEXT_MODELS_URL = "https://openhirouter.com";
export const mediaCategories = ["image", "video", "audio"] as const;
export type MediaCategory = (typeof mediaCategories)[number];
type CatalogModel = Pick<Model, "modality" | "supplier">;

// Speech recognition and voice cloning have text/structured outputs, but are audio tools.
export function mediaCategory(model: CatalogModel): string {
  return model.supplier?.category === "audio" ? "audio" : model.modality;
}
export function isMediaModel(model: CatalogModel) {
  return mediaCategories.some((category) => category === mediaCategory(model));
}
export function isTextModel(model: CatalogModel) {
  return mediaCategory(model) === "text";
}

export function customerModelId(value: string): string {
  return value === 'dreamkey-seedance-2-5' ? 'doubao-seedance-2-5-260628' : value;
}

// The public catalog has no region field. Only show known domestic families,
// and keep explicitly international editions out even within those families.
const domesticFamilies = [
  /^(?:(?:doubao-)?(?:seedance|seedream)|doubao-(?:seed|tts))(?=$|[-_.\d])/,
  /^(?:wan|happyhorse|(?:alibailian-|token6688-stable-)?happy-?wan)(?=$|[-_.\d])/,
  /^(?:kling|viduq?|magi|pixverse|minimax|hailuo)(?=$|[-_.\d])/,
  /^(?:qwen|deepseek|glm|kimi|mimo|hy4)(?=$|[-_.\d])/,
  /^(?:aliyun-(?:image|video)-superres|video-upscale|video-desubtitle|face-repaint)$/,
  /^(?:speech-2\.8|voice-clone|voice-design)$/,
];
const internationalEdition =
  /海外|境外|国际|(?:^|[^a-z])(?:overseas|international|global|intl)(?:$|[^a-z])/i;

export function isVisibleModel({ id, name }: Pick<Model, "id" | "name">) {
  if (typeof id !== "string") return false;
  if (internationalEdition.test(id) || internationalEdition.test(name)) return false;
  const key = customerModelId(id.toLowerCase().replace(/^hispeed\//, ""));
  return domesticFamilies.some((family) => family.test(key));
}

// Consumption records carry display names only, including older Chinese names.
export function isVisibleBillingModel(name: string) {
  if (!name || internationalEdition.test(name)) return false;
  const label = name.trim().replace(/^Hi\s+/i, "");
  const id = label.replace(/\s+/g, "-");
  return isVisibleModel({ id, name }) ||
    /^(?:豆包|阿里云|通义|混元|可灵|海螺|人脸转绘|视频去字幕|视频超分|自研·视频编辑|MMX\b|已下架模型)/i.test(label);
}

const publicSlugs: Record<string, string> = {
  'doubao-seedance-2-5-260628': 'seedance-2.5',
  'seedance-2-5': 'seedance-2.5-legacy',
  "aliyun-image-superres": "image-upscaler",
  "aliyun-video-superres": "video-upscaler-superres",
  "doubao-tts-2.0": "tts-2.0",
  "token6688-stable-happywan": "happywan",
  "alibailian-happywan": "happywan",
  "alibailian-happywan-prime": "happywan-prime",
  "gpt-image-1.5-all": "gpt-image-1.5",
  "gemini-nano-banana-2.1-image": "nano-banana-2.1",
  "grok-imagine-1-5-7tu-special": "grok-imagine-1.5-pro",
  "grok-imagine-1.5-special": "grok-imagine-1.5-image-to-video",
  "grok-imagine-video-special": "grok-imagine-video-multi-image",
  mj_imagine: "midjourney",
  music: "suno-music",
  viduq3: "vidu-q3",
  viduq4: "vidu-q4",
  "wan2.7-image": "wan-2.7-image",
  "voice-clone": "voice-clone",
};
/** Customer identity only. Requests, favorites and historical records retain model.id. */
export function modelSlug(model: Pick<Model, "id">): string {
  const id = customerModelId(model.id.replace(/^[^/]+\//, ""));
  if (publicSlugs[id]) return publicSlugs[id]!;
  return id
    .replace(/^doubao-seedream-/, "seedream-")
    .replace(/^minimax-hailuo-/, "hailuo-")
    .replace(
      /(seedream|seedance|hailuo|veo|happyhorse|wan)-(\d+)-(\d+)(?=-|$)/g,
      "$1-$2.$3",
    );
}
export function modelPath(model: Pick<Model, "id">) {
  return `hispeed/${modelSlug(model)}`;
}
export function modelTitle(model: Pick<Model, "id">): string {
  return modelSlug(model)
    .split("-")
    .map(
      (part) =>
        ({
          gpt: "GPT",
          flux: "FLUX",
          tts: "TTS",
          qwen: "Qwen",
          wan: "WAN",
          veo: "Veo",
          vidu: "Vidu",
          kling: "Kling",
          seedream: "Seedream",
          seedance: "Seedance",
          minimax: "MiniMax",
          pixverse: "PixVerse",
          happyhorse: "Happy Horse",
          happywan: "HappyWan",
          midjourney: "Midjourney",
          grok: "Grok",
        })[part] || part.charAt(0).toUpperCase() + part.slice(1),
    )
    .join(" ");
}

export function modelTask(model: Model, mode?: unknown): string {
  if (mediaCategory(model) === "image" && mode === "image-edit")
    return "image-to-image";
  if (
    mediaCategory(model) === "video" &&
    ["first-frame", "first-last", "reference"].includes(String(mode))
  )
    return "image-to-video";
  if (model.id === "whisper-1") return "speech-to-text";
  if (model.id === "voice-clone") return "voice-cloning";
  if (/superres|upscale/.test(model.id))
    return `${mediaCategory(model)}-upscale`;
  if (model.file_inputs?.min_files && model.task_type === "text_to_image")
    return "image-to-image";
  if (model.file_inputs?.min_files && model.task_type === "text_to_video") {
    return model.file_inputs.roles.some((role) => role.type === "video")
      ? "video-to-video"
      : "image-to-video";
  }
  return model.task_type.replaceAll("_", "-");
}

export function supportsTask(model: Model, task: string) {
  const wanted = task.replaceAll("_", "-");
  if (modelTask(model) === wanted) return true;
  const modes = model.parameters.mode?.enum ?? [];
  return modes.some((mode) =>
    mode === wanted || modelTask(model, mode) === wanted,
  );
}

export function generatorModel(
  models: Model[],
  category: string,
  requested?: unknown,
) {
  const candidates = models.filter(
    (item) => isMediaModel(item) && mediaCategory(item) === category,
  );
  if (typeof requested === "string") {
    const exact = candidates.find((item) => customerModelId(item.id) === customerModelId(requested));
    if (exact) return exact;
  }
  const preferred: Record<string, string> = {
    image: "doubao-seedream-5-5",
    video: "doubao-seedance-2-5-260628",
    audio: "doubao-tts-2.0",
  };
  return (
    candidates.find((item) => item.id === preferred[category]) ||
    candidates.find((item) => !item.file_inputs?.min_files) ||
    candidates[0]
  );
}
