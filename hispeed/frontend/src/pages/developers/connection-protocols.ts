import type { Model } from "./api";

export type ConnectionProtocol =
  | "native"
  | "openai_images"
  | "openai_chat"
  | "openai_image_edits"
  | "wavespeed";

export function supportsProtocol(model: Model, protocol: ConnectionProtocol) {
  const declared = model.protocols?.[protocol];
  if (declared) return declared.available === true;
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

/** Media-only playground filtering must not hide explicitly published chat endpoints. */
export function guideModels(catalog: Model[], media: Model[], protocol: ConnectionProtocol) {
  if (protocol === "openai_chat") {
    return catalog.filter((model) =>
      model.modality === "text" &&
      supportsProtocol(model, protocol) &&
      model.protocols?.openai_chat?.stream === true &&
      model.protocols.openai_chat.submit_path === "/chat/completions" &&
      model.protocols.openai_chat.base_path === "/api/open/v1" &&
      model.protocols.openai_chat.model === model.id,
    );
  }
  return media.filter((model) =>
    supportsProtocol(model, protocol) &&
    (protocol !== "wavespeed" || model.protocols?.wavespeed?.sdk_base_path === "/api/compat/wavespeed"),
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
