/** Parameter projections use the same selected channel schemas as submission. */
type MediaRule = {
  max_items?: number;
  max_items_by_mode?: Record<string, number>;
  max_items_by_quality?: Record<string, number>;
  max_total_duration_sec?: number;
  max_ref_plus_output_sec?: number;
};
export type VideoParameterRules = {
  model: string;
  fixed_quality?: string;
  channels: Record<string, Record<string, string[]>>;
  media: Record<string, MediaRule>;
};
export type VideoParameterState = {
  mode: string;
  resolution?: string;
  duration?: number;
  ratio?: string;
  images: number;
  videos: number;
  audios: number;
  providerOptions?: Record<string, unknown>;
  videoSeconds?: number;
  audioSeconds?: number;
};
const modes: Record<string, string> = {
  text_to_video: "text-to-video",
  first_frame: "first-frame",
  first_last: "first-last",
  omni_reference: "reference",
  reference_to_video: "reference",
  video_extend: "extend",
  video_edit: "edit",
};
const mediaKinds = ["images", "videos", "audios"] as const;
const modeOf = (state: VideoParameterState) => modes[state.mode] || state.mode;
const qualityOf = (rules: VideoParameterRules, resolution?: string) =>
  rules.fixed_quality || (rules.model === "seedance-2-5-special"
    ? resolution === "480p"
      ? "flash"
      : "标准"
    : undefined);
const limit = (
  rules: VideoParameterRules,
  lane: Record<string, string[]>,
  media: string,
  mode: string,
  quality?: string,
) => {
  const rule = rules.media[media] || {};
  return Math.min(
    rule.max_items ?? 0,
    rule.max_items_by_mode?.[mode] ?? Infinity,
    rule.max_items_by_quality?.[quality || ""] ?? Infinity,
    lane[`max_${media}`]
      ? Math.max(...lane[`max_${media}`].map(Number))
      : Infinity,
    media === "images" && mode === "first-frame"
      ? 1
      : media === "images" && mode === "first-last"
        ? 2
        : Infinity,
  );
};
function eligible(
  rules: VideoParameterRules,
  state: VideoParameterState,
  checkCounts = true,
) {
  const mode = modeOf(state),
    quality = qualityOf(rules, state.resolution);
  if (rules.fixed_quality && state.ratio === "adaptive" && !state.images)
    return [];
  const extending = rules.model === "mu-video" && mode === "extend";
  const followsImage =
    mode === "first-frame" &&
    ["viduq4", "seedance-2-5-promo"].includes(rules.model);
  if (
    state.videoSeconds &&
    rules.media.videos?.max_total_duration_sec &&
    state.videoSeconds > rules.media.videos.max_total_duration_sec
  )
    return [];
  if (
    state.audioSeconds &&
    rules.media.audios?.max_total_duration_sec &&
    state.audioSeconds > rules.media.audios.max_total_duration_sec
  )
    return [];
  if (
    state.videoSeconds &&
    state.duration &&
    rules.media.videos?.max_ref_plus_output_sec &&
    state.videoSeconds + state.duration >
      rules.media.videos.max_ref_plus_output_sec
  )
    return [];
  if (rules.model === "mu-video") {
    if (
      mode === "director" &&
      ((state.duration && ![10, 20, 30, 60].includes(state.duration)) ||
        (state.ratio && !["16:9", "9:16", "1:1"].includes(state.ratio)))
    )
      return [];
    if (
      state.ratio &&
      ["3:2", "2:3"].includes(state.ratio) &&
      (state.duration !== 10 || !["text-to-video", "reference"].includes(mode))
    )
      return [];
    if (
      mode === "reference" &&
      state.images > 4 &&
      state.duration &&
      state.duration !== 10
    )
      return [];
    if (extending && state.duration && state.duration !== 20) return [];
  }
  return Object.values(rules.channels).filter((lane) => {
    if (checkCounts && lane.max_ref_materials &&
        state.images + state.videos + state.audios > Math.max(...lane.max_ref_materials.map(Number)))
      return false;
    if (
      state.videoSeconds &&
      state.duration &&
      lane.ref_video_over_output_sec &&
      state.videoSeconds >
        state.duration + Number(lane.ref_video_over_output_sec[0])
    )
      return false;
    if (
      lane.ref_media_total_duration_sec &&
      (state.videoSeconds || 0) + (state.audioSeconds || 0) >
        Number(lane.ref_media_total_duration_sec[0])
    )
      return false;
    const values = {
      ...normalizeVideoProviderOptions(
        rules,
        state.mode,
        state.providerOptions || {},
      ),
      mode,
      resolution: extending ? undefined : state.resolution,
      duration: state.duration,
      aspect_ratio: extending || followsImage ? undefined : state.ratio,
      quality,
    };
    if (
      Object.entries(values).some(
        ([field, value]) =>
          value !== undefined &&
          value !== "" &&
          lane[field] &&
          (Array.isArray(value) ? value : [value]).some(
            (item) => !lane[field].includes(String(item)),
          ),
      )
    )
      return false;
    return (
      !checkCounts ||
      mediaKinds.every(
        (media) => state[media] <= limit(rules, lane, media, mode, quality),
      )
    );
  });
}
export function videoParameterChoices(
  rules: VideoParameterRules | undefined,
  state: VideoParameterState,
) {
  if (!rules) return undefined;
  const union = (field: string) => [
    ...new Set(
      Object.values(rules.channels).flatMap((lane) => lane[field] || []),
    ),
  ];
  const mode = modeOf(state);
  const followsVideo = rules.model === "mu-video" && mode === "extend";
  const followsImage =
    mode === "first-frame" &&
    ["viduq4", "seedance-2-5-promo"].includes(rules.model);
  const base = {
    ...state,
    resolution: undefined,
    duration: undefined,
    ratio: undefined,
  };
  const resolutions = followsVideo
    ? []
    : union("resolution").filter(
        (resolution) => eligible(rules, { ...base, resolution }).length,
      );
  const resolution = resolutions.includes(state.resolution || "")
    ? state.resolution
    : resolutions[0];
  const durations = union("duration")
    .map(Number)
    .sort((a, b) => a - b)
    .filter(
      (duration) => eligible(rules, { ...base, resolution, duration }).length,
    );
  const duration = durations.includes(state.duration || 0)
    ? state.duration
    : durations[0];
  const ratios =
    followsImage || followsVideo
      ? []
      : union("aspect_ratio").filter(
          (ratio) =>
            eligible(rules, { ...base, resolution, duration, ratio }).length,
        );
  const lanes = eligible(rules, { ...base, resolution, duration }, false);
  const limits = Object.fromEntries(
    mediaKinds.map((media) => [
      media,
      Math.max(
        0,
        ...lanes.map((lane) =>
          Math.min(
            limit(rules, lane, media, mode, qualityOf(rules, resolution)),
            lane.max_ref_materials
              ? Math.max(0, Math.max(...lane.max_ref_materials.map(Number)) -
                  mediaKinds.filter((kind) => kind !== media).reduce((sum, kind) => sum + state[kind], 0))
              : Infinity,
          ),
        ),
      ),
    ]),
  ) as Record<(typeof mediaKinds)[number], number>;
  return { resolutions, durations, ratios, limits };
}

/** Lane quality follows resolution; stale options must not override visible controls. */
export function normalizeVideoProviderOptions(
  rules: VideoParameterRules | undefined,
  mode: string,
  options: Record<string, unknown>,
) {
  if (!rules) return options;
  if (
    rules.model !== "mu-video" ||
    ["director", "video_extend", "extend"].includes(mode)
  )
    return {};
  return Object.fromEntries(
    Object.entries(options).filter(([field, value]) => {
      if (!["style_preset", "skill_preset", "mute_voice"].includes(field))
        return false;
      if (field === "mute_voice") return typeof value === "boolean";
      const allowed = new Set(
        Object.values(rules.channels).flatMap((lane) => lane[field] || []),
      );
      if (field === "style_preset") return allowed.has(String(value));
      return (
        Array.isArray(value) &&
        value.length > 0 &&
        value.length <= 16 &&
        new Set(value).size === value.length &&
        value.every((item) => allowed.has(String(item))) &&
        !(value.length > 1 && value.includes("none"))
      );
    }),
  );
}
