import type { FileRules, Generation, InputFile, UploadedFile } from "./api";

export type FileRole = FileRules["roles"][number];
export type PickerRules = FileRules & { firstFrameReferences?: boolean };
export type FilePreview = Pick<UploadedFile, "type" | "name"> & { url: string };
export type PickerItem = FilePreview & {
  file_id: number;
  size_bytes?: number;
  source: "upload" | "generation";
};

export const mediaTypes: Record<string, string> = {
  image: "图片",
  video: "视频",
  audio: "音频",
};

export const acceptedTypes: Record<string, string> = {
  image: "image/png,image/jpeg,image/webp,image/gif",
  audio: "audio/mpeg,audio/wav,audio/x-wav,audio/ogg,audio/mp4",
  video: "video/mp4,video/webm,video/quicktime",
};

export function sizeLabel(bytes: number) {
  const mib = 1024 ** 2;
  if (bytes < mib) return `${Math.ceil(bytes / 1024)} KiB`;
  // Some models allow strictly less than 30 MiB.
  if ((bytes + 1) % mib === 0) return `< ${(bytes + 1) / mib} MiB`;
  return `${Number((bytes / mib).toFixed(2))} MiB`;
}

export function validFileId(id: unknown): id is number {
  return typeof id === "number" && Number.isSafeInteger(id) && id > 0;
}

// Resolve only a numeric identifier. The UI always re-authorizes the file
// through the current application's API and never follows a pasted address.
export function materialId(input: string, app: string, origin: string) {
  if (!app) return;
  const value = input.trim();
  const path = value.startsWith(origin + "/")
    ? value.slice(origin.length)
    : value;
  const prefix =
    "/api/developers/applications/" + encodeURIComponent(app) + "/";
  const resource = path.startsWith(prefix) ? path.slice(prefix.length) : "";
  const raw =
    /^(?:asset:\/\/)?([1-9]\d*)$/.exec(value)?.[1] ??
    /^files\/([1-9]\d*)(?:\/download)?$/.exec(resource)?.[1] ??
    /^generations\/[\w:-]+\/outputs\/([1-9]\d*)$/.exec(resource)?.[1];
  const id = Number(raw);
  return validFileId(id) ? id : undefined;
}

// An older console has no application file index. Only use authorized, successful
// history outputs with a known media type. Never reuse opaque upstream URLs.
export function historyFiles(app: string, items: Generation[], type: string) {
  const results = new Map<number, PickerItem>();
  for (const task of items) {
    if (
      task.status !== "succeeded" ||
      task.archived ||
      !/^[\w:-]+$/.test(task.task_id)
    )
      continue;
    for (const output of task.outputs) {
      const id = Number(output.file_id);
      if (
        !validFileId(id) ||
        String(id) !== String(output.file_id) ||
        output.type !== type
      )
        continue;
      results.set(id, {
        file_id: id,
        name: "生成结果 #" + id,
        source: "generation",
        type,
        url: `/api/developers/applications/${encodeURIComponent(app)}/generations/${encodeURIComponent(task.task_id)}/outputs/${id}`,
      });
    }
  }
  return [...results.values()];
}

export const roleLabels: Record<string, string> = {
  images: "参考图片",
  first_frame: "首帧",
  last_frame: "尾帧",
  reference_image: "参考图",
  reference_audio: "参考音频",
  input_video: "输入视频",
  reference_video: "参考视频",
  supplier_images: "参考图片",
  supplier_image: "输入图片",
  supplier_videos: "参考视频",
  supplier_audios: "参考音频",
};

export function fileRoleLabel(rules: FileRules | undefined, role: string) {
  const published = rules?.roles.find((item) => item.role === role)?.label;
  return (
    (published && published !== role
      ? roleLabels[published] || published
      : "") ||
    roleLabels[role] ||
    role
  );
}

export function frameCount(mode: unknown) {
  if (mode === "first-last") return 2;
  if (mode === "first-frame" || mode === "image-to-video") return 1;
  return 0;
}

export function imageInputs(rules: FileRules, files: InputFile[]) {
  return files.filter((file) =>
    rules.roles.some((r) => r.type === "image" && r.role === file.role),
  );
}

export function mediaCounts(rules: FileRules, files: InputFile[]) {
  const types = new Map(rules.roles.map((rule) => [rule.role, rule.type]));
  const counts = { images: 0, videos: 0, audios: 0 };
  for (const file of files) {
    const type = types.get(file.role);
    if (type === "image") counts.images++;
    if (type === "video") counts.videos++;
    if (type === "audio") counts.audios++;
  }
  return counts;
}

// Published video models differ on whether audio needs a visual reference.
const audioNeedsVisual = new Set([
  "wan-3-0",
  "minimax-h3",
  "seedance-2-0-promo",
  "seedance-2-0-special",
]);
const audioNeedsImage = new Set([
  "seedance-2-0-official",
  "seedance-2-5-special",
]);
const seedance25 = new Set([
  "seedance-2-5",
  "seedance-2-5-promo",
  "seedance-2-5-special",
]);
const separateFrameAudio = new Set([
  ...audioNeedsVisual,
  ...audioNeedsImage,
  ...seedance25,
  "wan-3-0-special",
  "magi-2",
  "magi-2-special",
  "kling-v4",
]);

/** Intersect the published upper bounds with the selected mode and tier.
 * Keep every existing file visible so changing quality never silently drops it. */
export function videoPickerRules(
  rules: FileRules,
  model: string,
  mode: unknown,
  quality: unknown,
  automatic: boolean,
): PickerRules {
  let limits: Record<string, number> = {};
  let max = rules.max_files;
  const kling = model === "kling-v4";
  if (seedance25.has(model) && quality === "flash")
    limits = { image: 10, video: 5, audio: 5 };
  if (
    mode === "extend" &&
    (model === "seedance-2-0-official" || model === "seedance-2-5")
  )
    limits.video = 1;
  if (model === "muse-video") {
    if (mode === "extend") limits = { image: 1, video: 1 };
    if (mode === "director") limits = { image: 6, video: 0 };
  }
  if (kling) {
    max = Math.min(max, 15);
    if (quality === "flash") limits.audio = 0;
    if (mode === "extend") limits = { image: 0, video: 1, audio: 0 };
    if (!automatic && (frameCount(mode) || mode === "keyframes"))
      limits = { image: mode === "first-last" ? 2 : 10, video: 0, audio: 0 };
  }
  if (model === "magi-2") max = Math.min(max, 17);
  if (!kling && !Object.keys(limits).length && max === rules.max_files)
    return rules;
  const roles = rules.roles.map((role) => ({
    ...role,
    max_count: Math.min(role.max_count, limits[role.type] ?? role.max_count),
  }));
  const capacity = roles.reduce((sum, role) => sum + role.max_count, 0);
  return {
    ...rules,
    roles,
    max_files: Math.min(max, capacity),
    firstFrameReferences: kling && mode === "first-frame",
  };
}

export function videoReferenceProblem(
  model: string,
  parameters: Record<string, unknown>,
  { images, videos, audios }: ReturnType<typeof mediaCounts>,
) {
  const {
    mode,
    quality,
    resolution,
    duration,
    aspect_ratio: ratio,
  } = parameters;
  if (model === "kling-v4") {
    if (mode === "keyframes" && (images < 2 || images > 10 || videos || audios))
      return "多关键帧模式仅支持按时间顺序排列的 2 到 10 张图片。";
    if (
      parameters.keep_original_audio === true &&
      (mode !== "reference" || !videos)
    )
      return "保留原声需要选择参考素材生成，并添加参考视频。";
  }
  if (!images && !videos && !audios) return "";
  if (model === "kling-v4" && quality === "flash") {
    if (resolution && resolution !== "720p")
      return "可灵 4.0 的 Flash 档仅支持 720p。";
    if (
      mode !== "edit" &&
      duration != null &&
      ((typeof duration !== "string" && typeof duration !== "number") ||
        !/^([3-9]|1\d|20)$/.test(String(duration)))
    )
      return "可灵 4.0 的 Flash 档支持 3 到 20 秒。";
  }
  if (
    model === "wan-3-0-special" &&
    (audios || videos) &&
    resolution === "480p"
  )
    return "使用参考视频或音频时，请选择 720p 或 1080p。";
  if (model === "seedance-2-0-special") {
    if (
      quality === "高清" &&
      ratio &&
      ratio !== "16:9" &&
      ratio !== "9:16" &&
      ratio !== "21:9"
    )
      return "高清档使用参考素材时，请选择 16:9、9:16 或 21:9。";
    if (quality === "标准" && audios && resolution === "480p")
      return "标准档使用参考音频时，请选择 720p。";
  }
  if (
    model === "seedance-2-0-promo" &&
    quality === "标准" &&
    ratio === "adaptive"
  )
    return "标准档使用参考素材时，请指定画面比例。";
  if (
    model === "seedance-2-5-special" &&
    mode === "reference" &&
    quality === "标准" &&
    resolution === "480p" &&
    (videos || audios)
  )
    return "标准档 480p 仅支持参考图片，使用视频或音频请选择 720p 或 Flash 档。";
  if (
    resolution &&
    resolution !== "480p" &&
    resolution !== "720p" &&
    ((seedance25.has(model) && quality === "flash") ||
      ((model === "seedance-2-0-promo" || model === "seedance-2-0-official") &&
        (quality === "mini" || quality === "fast")))
  )
    return "当前档位仅支持 480p 或 720p。";
  if (!audios || !separateFrameAudio.has(model)) return "";
  if (frameCount(mode))
    return "首尾帧不能与参考音频混用，请切换到参考素材生成或移除音频。";
  if (mode === "reference" && !images) {
    if (audioNeedsImage.has(model))
      return "参考素材生成使用音频时，请同时添加至少一张主图。";
    if (audioNeedsVisual.has(model) && !videos)
      return "参考音频需要搭配至少一张图片或一段视频。";
  }
  if (model === "kling-v4" && (mode !== "reference" || quality === "flash"))
    return "使用参考音频时，请选择参考素材生成和标准档位。";
  if (seedance25.has(model) && quality === "flash" && audios > 5)
    return "Flash 档最多支持 5 段参考音频。";
  return "";
}

// Return the sequence of roles assigned by a single selection. Some models
// encode both frames in one ordered list, others publish two distinct roles.
export function uploadSlots(
  rules: PickerRules,
  files: InputFile[],
  role: FileRole,
  mode?: unknown,
): FileRole[] {
  const names = new Set(files.map((file) => file.role));
  const frame = ["first_frame", "last_frame"].includes(role.role);
  const hasFrame = names.has("first_frame") || names.has("last_frame");
  if (
    (frame &&
      (names.has("reference_image") || mediaCounts(rules, files).videos)) ||
    (hasFrame && (role.role === "reference_image" || role.type === "video")) ||
    (role.role === "last_frame" && !names.has("first_frame"))
  )
    return [];
  const frames = frameCount(mode);
  const room = rules.max_files - files.length;
  let count =
    role.max_count - files.filter((file) => file.role === role.role).length;
  if (
    frames &&
    role.type === "image" &&
    !(mode === "first-frame" && rules.firstFrameReferences)
  ) {
    if (
      role.role === "reference_image" &&
      rules.roles.some((r) => r.role === "first_frame")
    )
      return [];
    count = Math.min(count, frames - imageInputs(rules, files).length);
  }
  if (count <= 0 || room <= 0) return [];
  const slots = Array<FileRole>(Math.min(count, room)).fill(role);
  if (
    role.role === "first_frame" &&
    frames !== 1 &&
    !names.has("last_frame") &&
    room > 1
  ) {
    const last = rules.roles.find(
      (r) => r.role === "last_frame" && r.type === "image" && r.max_count > 0,
    );
    if (last) slots.push(last);
  }
  return slots;
}

export function compatibleFiles(
  previousRules: FileRules | undefined,
  rules: FileRules | undefined,
  files: InputFile[],
  mode?: unknown,
) {
  const kept: InputFile[] = [];
  if (!previousRules || !rules) return kept;
  for (const { file_id, role } of files) {
    const previous = previousRules.roles.find((r) => r.role === role);
    const target = rules.roles.find(
      (r) => r.role === role && r.type === previous?.type,
    );
    if (
      !target ||
      !validFileId(file_id) ||
      kept.some((file) => file.file_id === file_id)
    )
      continue;
    if (uploadSlots(rules, kept, target, mode).length)
      kept.push({ file_id, role });
  }
  return kept;
}

export function requiredFileGroups(
  rules: FileRules | undefined,
  files: InputFile[],
) {
  return (rules?.required_groups || []).map((roles) => ({
    labels: roles.map((role) => fileRoleLabel(rules, role)).join(" / "),
    satisfied: files.some((file) => roles.includes(file.role)),
  }));
}

/** The same checks gate quotes and submission; uploads alone cannot satisfy a
 * different role or a mandatory alternative group. Server validation remains authoritative. */
export function fileInputProblems(
  rules: PickerRules | undefined,
  files: InputFile[],
  mode?: unknown,
): string[] {
  if (!rules)
    return files.length ? ["此模型未声明输入素材，请重新选择模型。"] : [];
  const errors: string[] = [];
  if (files.length < rules.min_files)
    errors.push(`至少需要 ${rules.min_files} 个输入素材。`);
  if (files.length > rules.max_files)
    errors.push(`最多支持 ${rules.max_files} 个输入素材。`);
  if (new Set(files.map((file) => file.file_id)).size !== files.length)
    errors.push("同一素材不能重复添加。");
  if (
    files.some((file) => !rules.roles.some((role) => role.role === file.role))
  )
    errors.push("包含模型不支持的素材用途。");
  for (const role of rules.roles) {
    const count = files.filter((file) => file.role === role.role).length;
    const label = fileRoleLabel(rules, role.role);
    if (role.required && !count) errors.push(`请添加${label}。`);
    if (count > role.max_count)
      errors.push(
        role.max_count === 0
          ? `当前生成方式或档位不支持${label}。`
          : `${label}最多支持 ${role.max_count} 个。`,
      );
  }
  for (const group of requiredFileGroups(rules, files))
    if (!group.satisfied) errors.push(`至少提供一项：${group.labels}。`);
  const roles = new Set(files.map((file) => file.role));
  if (roles.has("last_frame") && !roles.has("first_frame"))
    errors.push("添加尾帧时必须同时提供首帧。");
  if (
    roles.has("reference_image") &&
    (roles.has("first_frame") || roles.has("last_frame"))
  )
    errors.push("请选择参考图模式或首尾帧模式。");
  const { images, videos } = mediaCounts(rules, files);
  if (files.length && (mode === "text-to-image" || mode === "text-to-video"))
    errors.push(
      "纯文本生成不使用素材，请切换到支持这些素材的生成方式或移除素材。",
    );
  if (
    videos &&
    (frameCount(mode) || roles.has("first_frame") || roles.has("last_frame"))
  )
    errors.push("首尾帧不能与视频混用，请切换到参考生成模式或移除视频。");
  if (
    (mode === "edit" || mode === "extend") &&
    !videos &&
    rules.roles.some((role) => role.type === "video")
  )
    errors.push("视频编辑和续写需要输入视频。");
  if (
    [
      "image-edit",
      "image-to-image",
      "multi-reference",
      "layer-decompose",
    ].includes(String(mode)) &&
    !images
  )
    errors.push("当前图生图模式至少需要一张输入图片。");
  if (
    ["first-frame", "image-to-video"].includes(String(mode)) &&
    (!images ||
      (images > 1 && !(mode === "first-frame" && rules.firstFrameReferences)))
  )
    errors.push("当前图生视频模式需要一张首帧图片。");
  if (mode === "first-last" && images !== 2)
    errors.push("首尾帧模式需要两张图片，按首帧、尾帧顺序上传。");
  if (mode === "reference" && !files.length)
    errors.push("参考生成模式至少需要一个输入素材。");
  return errors;
}
