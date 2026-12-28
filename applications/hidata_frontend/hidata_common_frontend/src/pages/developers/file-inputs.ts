import type { FileRules, InputFile } from "./api";

export const roleLabels: Record<string, string> = {
  first_frame: "首帧",
  last_frame: "尾帧",
  reference_image: "参考图",
  reference_audio: "参考音频",
  input_video: "输入视频",
  reference_video: "参考视频",
};

export function fileRoleLabel(rules: FileRules | undefined, role: string) {
  return (
    rules?.roles.find((item) => item.role === role)?.label ||
    roleLabels[role] ||
    role
  );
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
  rules: FileRules | undefined,
  files: InputFile[],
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
      errors.push(`${label}最多支持 ${role.max_count} 个。`);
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
  return errors;
}
