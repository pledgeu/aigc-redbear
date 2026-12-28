import type { Model } from "./api";

export const TEXT_MODELS_URL = "https://openhirouter.com";

// Audio recognition and voice cloning may return text or structured data.
export function isTextModel(
  model: Pick<Model, "modality" | "supplier" | "protocols">,
) {
  return (
    model.modality === "text" &&
    model.supplier?.category !== "audio" &&
    !model.protocols?.openai_chat?.available
  );
}
