import { authFetch } from "./auth";
import { hiModelName, modelParameterNotes } from '@hidata/frontend-sdk/model-display';

export type ModelCapabilities = {
  modes?: string[];
  resolutions?: string[] | null;
  ratios?: string[] | null;
  durations?: number[] | null;
  qualities?: string[] | null;
  max_reference_images?: number;
  max_reference_videos?: number;
  max_reference_audios?: number;
  max_reference_materials?: number | null;
  min_input_video_duration_seconds?: number | null;
  max_input_video_duration_seconds?: number | null;
  min_input_video_pixel_count?: number | null;
  parameters?: string[];
  speaker_type?: "system" | "cloned";
  usage_notes?: string[];
};

export type EnabledModel = {
  id: number;
  code: string;
  name: string;
  model_type: "text" | "image" | "video" | "audio";
  input_types: string[];
  output_types: string[];
  default_params: Record<string, unknown>;
  pricing_config: Record<string, unknown>;
  capabilities: ModelCapabilities;
  provider?: {
    id: number;
    code: string;
    name: string;
    provider_type?: string;
  } | null;
};

export type GenerationPricingPolicy = {
  version: number;
  enabled: boolean;
  point_value_cny: string | number;
  target_margin_rate: string | number;
  usd_cny_rate: string | number;
  minimum_charge_points: number;
  rounding_mode: "ceiling";
  settlement_overage_policy: string;
};

let activeGenerationPricingPolicy: GenerationPricingPolicy | null = null;

export const getActiveGenerationPricingPolicy = () =>
  activeGenerationPricingPolicy;

// Keep legacy provider models executable for saved canvases, but do not
// offer them for new user selections. Bailian's Kling models use the distinct
// kling-v3 / kling-v3-omni codes and remain visible.
export const HIDDEN_MODEL_CODES = new Set(["kling-image-3-0", "kling-3-0"]);

export const isModelVisible = (model: EnabledModel) =>
  !HIDDEN_MODEL_CODES.has(model.code) && model.provider?.code !== "keling";

export const MODEL_CODE_BY_UI_VALUE: Record<string, string> = {
  "Doubao 2.1 Pro": "doubao-seed-2-1-pro",
  "Kimi K3": "kimi-k3",
  "Speech 2.8 HD": "doubao-seed-tts-2-0",
  "Seed ICL 2.0": "doubao-seed-icl-2-0",
  "Seedream5.0 Lite": "doubao-seedream-5-0-lite",
  "GPT image 2": "gpt-image-2-text-to-image",
  "GPT image 2 edit": "gpt-image-2-image-edit",
  "Nano Banana": "nano-banana-text-to-image",
  "Nano Banana edit": "nano-banana-image-edit",
  "Nano Banana 2": "nano-banana-2-text-to-image",
  "Nano Banana 2 edit": "nano-banana-2-image-edit",
  "Nano Banana pro": "nano-banana-pro-text-to-image",
  "Nano Banana pro edit": "nano-banana-pro-image-edit",
  "Grok 2 Image": "grok-2-image",
  "Grok Image": "grok-image",
  "Grok Image Quality": "grok-image-quality",
  "Kling Image 3.0": "kling-image-3-0",
  "Seedance2.0": "doubao-seedance-2-0",
  "Seedance2.0 fast": "doubao-seedance-2-0-fast",
  "Seedance2.0 mini": "doubao-seedance-2-0-mini",
  "Seedance2.5": "doubao-seedance-2-5",
  "SD2.5": "jinchuan-seedance-2-5",
  "移动云 Seedance2.0": "moma-seedance-2-0",
  "Kling 3.0": "kling-3-0",
  "百炼 Kling V3": "kling-v3",
  "百炼 Kling V3 Omni": "kling-v3-omni",
  "Wan 2.2 Animate Mix": "wan2-2-animate-mix",
  "Grok Video": "grok-video",
  "MiniMax H3": "minimax-h3",
  "枭毅 API MiniMax H3": "osprey-minimax-h3",
  "HappyHorse 1.1": "happyhorse-1-1-t2v",
  "HappyHorse 1.1 T2V": "happyhorse-1-1-t2v",
  "HappyHorse 1.1 I2V": "happyhorse-1-1-i2v",
  "HappyHorse 1.1 R2V": "happyhorse-1-1-r2v",
  "HappyHorse 1.0": "happyhorse-1-0-t2v",
  "HappyHorse T2V": "happyhorse-1-0-t2v",
  "HappyHorse I2V": "happyhorse-1-0-i2v",
  "HappyHorse R2V": "happyhorse-1-0-r2v",
  "HappyHorse Video Edit": "happyhorse-1-0-video-edit",
};

const MODEL_PICKER_VALUE_BY_UI_VALUE: Record<string, string> = {
  "GPT image 2 edit": "GPT image 2",
  "Nano Banana edit": "Nano Banana",
  "Nano Banana 2 edit": "Nano Banana 2",
  "Nano Banana pro edit": "Nano Banana pro",
  "HappyHorse 1.1 T2V": "HappyHorse 1.1",
  "HappyHorse 1.1 I2V": "HappyHorse 1.1",
  "HappyHorse 1.1 R2V": "HappyHorse 1.1",
  "HappyHorse T2V": "HappyHorse 1.0",
  "HappyHorse I2V": "HappyHorse 1.0",
  "HappyHorse R2V": "HappyHorse 1.0",
};

const FIXED_MODEL_PICKER_LABELS = new Set([
  "GPT image 2",
  "Nano Banana",
  "Nano Banana 2",
  "Nano Banana pro",
  "HappyHorse 1.1",
  "HappyHorse 1.0",
]);

export const modelPickerValueForUiValue = (value: string) =>
  MODEL_PICKER_VALUE_BY_UI_VALUE[value] || value;

export const uniqueModelPickerValues = (
  values: string[],
  models: EnabledModel[] = [],
) => {
  const uniqueValues = Array.from(
    new Set(values.map(modelPickerValueForUiValue)),
  );
  if (!models.length) return uniqueValues;

  const seenDisplayNames = new Set<string>();
  return uniqueValues.filter((value) => {
    const model = modelByUiValue(models, value);
    const displayName = modelDisplayName(models, value);
    const key = `${model?.model_type || ""}\u0000${displayName}`;
    if (seenDisplayNames.has(key)) return false;
    seenDisplayNames.add(key);
    return true;
  });
};

export const modelCodeForUiValue = (value: string) =>
  MODEL_CODE_BY_UI_VALUE[value] || value;

export const modelByUiValue = (models: EnabledModel[], value: string) => {
  const code = modelCodeForUiValue(value);
  return models.find((model) => model.code === code);
};

export const modelDisplayName = (models: EnabledModel[], value: string) => {
  const pickerValue = modelPickerValueForUiValue(value);
  if (FIXED_MODEL_PICKER_LABELS.has(pickerValue)) return hiModelName(pickerValue);
  return hiModelName(modelByUiValue(models, value)?.name || pickerValue);
};

export const modelCapabilities = (models: EnabledModel[], value: string) =>
  modelByUiValue(models, value)?.capabilities || {};

export type ModelPickerMetadata = {
  badges: string[];
  notes: string[];
};

const normalizeResolutionLabel = (value: string) =>
  value.replace(/k\b/gi, "K").replace(/p\b/gi, "P");

const formatResolutionBadge = (values?: string[] | null) => {
  const resolutions = Array.from(
    new Set((values || []).map(normalizeResolutionLabel)),
  );
  if (!resolutions.length) return "";
  if (resolutions.length === 1) return resolutions[0];
  if (resolutions.length <= 3) return resolutions.join("/");
  return `${resolutions[0]}–${resolutions[resolutions.length - 1]}`;
};

const formatDurationBadge = (values?: number[] | null) => {
  const durations = Array.from(
    new Set((values || []).filter(Number.isFinite)),
  ).sort((left, right) => left - right);
  if (!durations.length) return "";
  if (durations.length === 1) return `${durations[0]}秒`;
  if (durations.length <= 3) return `${durations.join("/")}秒`;
  return `${durations[0]}–${durations[durations.length - 1]}秒`;
};

const modelCandidatesForUiValue = (models: EnabledModel[], value: string) => {
  const direct = modelByUiValue(models, value);
  if (direct) return [direct];
  const pickerValue = modelPickerValueForUiValue(value);
  return models.filter((model) =>
    Object.entries(MODEL_CODE_BY_UI_VALUE).some(
      ([label, code]) =>
        code === model.code &&
        modelPickerValueForUiValue(label) === pickerValue,
    ),
  );
};

export const modelPickerMetadata = (
  models: EnabledModel[],
  value: string,
): ModelPickerMetadata => {
  const candidates = modelCandidatesForUiValue(models, value);
  const capabilities = candidates[0]?.capabilities || {};
  const badges = [
    formatResolutionBadge(capabilities.resolutions),
    formatDurationBadge(capabilities.durations),
    capabilities.parameters?.includes("generate_audio") ? "可生成音频" : "",
  ].filter(Boolean);
  const notes = candidates.flatMap((model) =>
    Array.isArray(model.capabilities.usage_notes)
      ? model.capabilities.usage_notes
      : [],
  );
  const modes = capabilities.modes || [];
  if (
    modes.length === 1 &&
    (modes[0] === "video_to_video" || modes[0] === "video_edit")
  ) {
    notes.push("需要输入视频素材");
  }
  if (modes.length === 1 && modes[0] === "image_edit") {
    notes.push("需要至少1张参考图");
  }
  if (Number.isFinite(capabilities.min_input_video_duration_seconds)) {
    notes.push(
      `输入视频不少于${capabilities.min_input_video_duration_seconds}秒`,
    );
  }
  if (Number.isFinite(capabilities.max_input_video_duration_seconds)) {
    notes.push(
      `输入视频不超过${capabilities.max_input_video_duration_seconds}秒`,
    );
  }
  if (capabilities.speaker_type === "cloned") {
    notes.push("需要已复刻的音色");
  }
  return {
    badges: Array.from(new Set(badges)),
    notes: modelParameterNotes(notes),
  };
};

export const filterModelParameters = (
  models: EnabledModel[],
  value: string,
  parameters: Record<string, any>,
) => {
  const capabilities = modelCapabilities(models, value);
  if (!Array.isArray(capabilities.parameters)) {
    return Object.fromEntries(
      Object.entries(parameters).filter(
        ([, fieldValue]) =>
          fieldValue !== undefined && fieldValue !== null && fieldValue !== "",
      ),
    );
  }
  const supported = new Set(capabilities.parameters || []);
  const capabilityFields = new Set([
    "size",
    "quality",
    "ratio",
    "resolution",
    "duration",
    "generate_audio",
  ]);
  const optionFields: Record<string, keyof ModelCapabilities> = {
    size: "resolutions",
    resolution: "resolutions",
    quality: "qualities",
    ratio: "ratios",
    duration: "durations",
  };

  return Object.fromEntries(
    Object.entries(parameters).filter(([key, fieldValue]) => {
      if (fieldValue === undefined || fieldValue === null || fieldValue === "")
        return false;
      if (capabilityFields.has(key) && !supported.has(key)) return false;
      const optionField = optionFields[key];
      const options = optionField ? capabilities[optionField] : undefined;
      return !Array.isArray(options) || (options as any[]).includes(fieldValue);
    }),
  );
};

export const fetchEnabledModels = async (): Promise<EnabledModel[]> => {
  const [response, policyResponse] = await Promise.all([
    authFetch("/api/ai/models?offset=0&limit=100"),
    authFetch("/api/generation/pricing-policy"),
  ]);
  const [body, policyBody] = await Promise.all([
    response.json().catch(() => ({})),
    policyResponse.json().catch(() => ({})),
  ]);

  if (!response.ok || !Array.isArray(body?.items)) {
    throw new Error(body?.message || "模型目录加载失败");
  }
  if (!policyResponse.ok || !policyBody?.data) {
    throw new Error(policyBody?.message || "定价策略加载失败");
  }

  const items: EnabledModel[] = [...body.items];
  const total = Number(body.total);
  while (items.length < total) {
    const pageResponse = await authFetch(`/api/ai/models?offset=${items.length}&limit=100`);
    const page = await pageResponse.json().catch(() => ({}));
    if (!pageResponse.ok || !Array.isArray(page?.items) || !page.items.length) {
      throw new Error(page?.message || "模型目录加载不完整，请重试");
    }
    items.push(...page.items);
  }

  activeGenerationPricingPolicy = policyBody.data as GenerationPricingPolicy;

  return items.filter(isModelVisible);
};
