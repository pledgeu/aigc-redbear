import type { Model } from "./api";

export type ConnectionProtocol =
  | "native"
  | "openai_images"
  | "openai_chat"
  | "openai_image_edits"
  | "wavespeed";

export function supportsProtocol(model: Model, protocol: ConnectionProtocol) {
  const declared = model.protocols?.[protocol];
  if (declared) return declared.available;
  if (protocol === "native") return true;
  const files = model.file_inputs;
  return (
    protocol === "openai_images" &&
    model.modality === "image" &&
    model.task_type === "text_to_image" &&
    !files?.min_files &&
    !files?.required_groups?.length &&
    !files?.roles.some((role) => role.required)
  );
}

export function connectionBaseUrl(base: string, protocol: ConnectionProtocol) {
  return protocol === "wavespeed"
    ? new URL("/api/compat/wavespeed", base).href
    : base;
}

export function connectionModelName(id: string, protocol: ConnectionProtocol) {
  return protocol === "wavespeed" ? "hispeed/" + id : id;
}
