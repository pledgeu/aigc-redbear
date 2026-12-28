type ParameterRule = { enum?: unknown[] };

const choices: Record<string, Record<string, string>> = {
  mode: {
    "text-to-image": "文生图",
    "image-edit": "图生图（编辑）",
    "image-to-image": "图生图",
    "multi-reference": "多图参考",
    "layer-decompose": "图层拆分",
    "text-to-video": "文生视频",
    "first-frame": "图生视频（首帧）",
    "image-to-video": "图生视频（首帧）",
    "first-last": "首尾帧视频",
    keyframes: "多关键帧视频",
    reference: "参考素材生成",
    extend: "视频续写",
    edit: "视频编辑",
    director: "导演模式",
    song: "歌曲（含人声）",
    instrumental: "纯音乐",
  },
  tier: { turbo: "快速", pro: "高质量", mix: "混合" },
};

const sourceFields = new Set([
  "clip_id", "second_clip_id", "continue_at", "continue_clip_id",
  "cover_clip_id", "cover_audio_url", "audio_url", "audio_urls",
  "start_s", "end_s", "source_audio_url", "infill_lyrics", "persona_name",
]);

export function isMusicSourceField(name: string) {
  return sourceFields.has(name);
}

export function optionLabel(name: string, value: unknown) {
  return choices[name]?.[String(value)] || String(value);
}

export function visibleParameters<T>(rules: Record<string, T>) {
  return Object.fromEntries(
    Object.entries(rules).filter(
      ([name]) => name !== "model_variant" || !("tier" in rules),
    ),
  );
}

// Older model schemas publish Muse fields without their mode restrictions.
// Keep the original form values so switching back restores the user's choices.
const musePresets = ["style_preset", "skill_preset", "mute_voice"];
export function unavailableParameters(id: string | undefined, mode: unknown) {
  if (id !== "muse-video") return [];
  if (mode === "extend")
    return [...musePresets, "aspect_ratio", "resolution", "duration"];
  return mode === "director" ? musePresets : [];
}

export function museParameterProblem(
  parameters: Record<string, unknown>,
  defaults: Record<string, unknown>,
  images: number,
) {
  const mode = parameters.mode ?? defaults.mode;
  const duration = String(parameters.duration ?? defaults.duration);
  const ratio = String(parameters.aspect_ratio ?? defaults.aspect_ratio);
  if (mode === "director") {
    if (images > 6) return "导演模式最多支持 6 张参考图片。";
    if (!["10", "20", "30", "60"].includes(duration))
      return "导演模式时长请选择 10、20、30 或 60 秒。";
    if (!["16:9", "9:16", "1:1"].includes(ratio))
      return "导演模式画面比例请选择 16:9、9:16 或 1:1。";
  }
  if (mode === "reference" && images > 4 && duration !== "10")
    return "参考图片超过 4 张时，请选择 10 秒。";
  if (
    mode !== "extend" &&
    (ratio === "3:2" || ratio === "2:3") &&
    (duration !== "10" || (mode !== "text-to-video" && mode !== "reference"))
  )
    return "3:2 和 2:3 仅支持 10 秒的文生视频或参考素材生成。";
  const skills = parameters.skill_preset;
  if (Array.isArray(skills) && skills.includes("none") && skills.length > 1)
    return "关闭技能（none）不能与其他技能同时选择。";
  return "";
}

/** A form has one quality choice. Keep the legacy alias consistent for old
 * production backends; raw JSON remains under the API user's control. */
export function formParameters(
  values: Record<string, unknown>,
  rules: Record<string, ParameterRule>,
) {
  const result = Object.fromEntries(
    Object.entries(values).filter(
      ([, value]) => value !== undefined && value !== "" && value !== null,
    ),
  );
  if (rules.tier && rules.model_variant && result.tier !== undefined) {
    if (rules.model_variant.enum?.includes(result.tier))
      result.model_variant = result.tier;
    else delete result.model_variant;
  }
  return result;
}

export function fieldHelp(name: string, description: string | undefined) {
  if (name === "mode")
    return "选择生成方式；图生图和图生视频需要上传对应图片。";
  if (name === "tier") return "选择生成速度与画质档位，费用以当前报价为准。";
  return description;
}

// These models also advertise image references, but their video field is
// exclusively the source clip for extension.
const extensionSources = new Set([
  "flux-3-video",
  "muse-video",
  "grok-imagine-video",
  "veo-4-omni",
]);

export function videoRequiresExtension(
  id: string,
  choices: unknown[] | undefined,
) {
  return extensionSources.has(id) && choices?.includes("extend");
}

// Older publications contain the union of modes across quality tiers.
export function videoModeProblem(
  id: string,
  quality: unknown,
  mode: unknown,
  resolution: unknown,
) {
  if (mode === "first-frame") {
    if (
      quality === "flash" &&
      (id === "seedance-2-5-promo" || id === "seedance-2-5-special")
    )
      return "Flash 档不支持首帧模式，请切换到参考素材生成。";
    if (quality === "高清" && id === "seedance-2-0-special")
      return "高清档不支持首帧模式，请切换到参考素材生成。";
    if (
      id === "seedance-2-5-special" &&
      quality === "标准" &&
      (resolution === "480p" || resolution === "1080p")
    )
      return "标准档首帧模式仅支持 720p，请更改清晰度或切换到参考素材生成。";
  }
  if (
    id === "kling-v4" &&
    quality === "flash" &&
    (mode === "first-last" || mode === "keyframes")
  )
    return "Flash 档不支持首尾帧和多关键帧，请选择标准档位或参考素材生成。";
  return "";
}

// Choose among the published modes only, without changing explicit choices.
export function suggestedMediaMode(
  mode: unknown,
  choices: unknown[] | undefined,
  {
    images,
    videos,
    audios,
  }: { images: number; videos: number; audios: number },
  modelId: string,
) {
  if (!choices || (!images && !videos && !audios)) return;
  const first = (...modes: string[]) =>
    modes.find((value) => choices.includes(value));
  if (mode === "text-to-image" && images && !videos && !audios)
    return images > 1
      ? first("multi-reference", "image-edit", "image-to-image")
      : first("image-edit", "image-to-image", "multi-reference");
  if (mode !== "text-to-video") return;
  if (videos) {
    if (videoRequiresExtension(modelId, choices)) return "extend";
    if (choices.includes("reference")) return "reference";
    if (videos === 1 && !images && !audios) return first("extend");
    return;
  }
  if (audios && choices.includes("reference")) return "reference";
  if (images === 1) return first("first-frame", "image-to-video", "reference");
  if (images === 2) return first("first-last", "reference");
  return first("reference");
}
