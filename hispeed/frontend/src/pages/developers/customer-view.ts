import type { Generation, Model } from "./api";
import { customerModelId, isVisibleModel } from "./model-access.ts";

export function customerDescription(value: string | undefined) {
  return (value || "")
    .replace(/[(（][^()（）]*(?:adapter|厂商|供应商|上游)[^()（）]*[)）]/giu, "")
    .replace(/\b(?:DreamKey|OpenAI|Google|Alibaba|ByteDance|Black Forest Labs|Sand AI|xAI|Meta)\b|字节跳动|阿里云|阿里巴巴|阿里通义|豆包|火山方舟|生数科技|快手/giu, "")
    .replace(/\bGT Image\b/g, "GPT Image").replace(/\bFX(?=[ -])/g, "FLUX").replace(/\bGK(?=[ -])/g, "Grok").replace(/\bGM(?=[ -])/g, "Gemini").replace(/\bVO(?=[ -])/g, "Veo")
    .split(/(?<=[，,。；;\n])/u)
    .filter((part) => !/成本|供应商|上游|倍率|厂商|渠道|线路|官方直连|特价供给|adapter|全网最低价|无限并发/iu.test(part)).join("").trim();
}

/** Remove internal annotations without changing parameter names or enum/default values. */
function customerSchema<T>(value: T): T {
  if (!value || typeof value !== "object" || Array.isArray(value)) return value;
  const result = { ...value } as Record<string, unknown>;
  for (const key of ["description", "title", "label"])
    if (typeof result[key] === "string") result[key] = customerDescription(result[key]);
  for (const key of ["properties", "$defs", "definitions", "patternProperties", "dependentSchemas"]) {
    const children = result[key];
    if (children && typeof children === "object" && !Array.isArray(children))
      result[key] = Object.fromEntries(Object.entries(children).map(([name, schema]) => [name, customerSchema(schema)]));
  }
  for (const key of ["items", "additionalProperties", "contains", "if", "then", "else", "not"])
    if (result[key] && typeof result[key] === "object") result[key] = customerSchema(result[key]);
  for (const key of ["oneOf", "anyOf", "allOf", "prefixItems"])
    if (Array.isArray(result[key])) result[key] = result[key].map(customerSchema);
  return result as T;
}

// Some older catalogs describe a resolution class as a guaranteed pixel size.
// Use the same help in the form, API table and expandable parameter schema.
function modelHelp(id: string): Record<string, string> {
  if (id === "doubao-seedream-5-5")
    return { resolution: "按 2K 档位生成，实际像素尺寸会随宽高比和生成结果变化。" };
  if (id === "muse-video")
    return { resolution: "按 720p 档位生成，实际像素尺寸以成片为准。" };
  if (id === "music" || id === "suno-music")
    return {
      duration: "目标时长为 10 至 360 秒。填写歌词或选择纯音乐后生效，实际时长会随歌词和编曲浮动。",
      sample_rate: "当原始 MP3 的采样率或码率与所选规格不一致时，系统会按所选参数转码。转码不会提升原始音质。",
      bitrate: "设置 MP3 输出码率，单位为比特每秒。",
    };
  return {};
}

/** Explicit customer DTOs also protect pages talking to an older API process. */
export function customerTask(task: Generation): Generation {
  return {
    task_id: task.task_id,
    model: customerModelId(task.model),
    prompt: task.prompt,
    parameters: task.parameters,
    input_files: task.input_files,
    task_type: task.task_type,
    status: task.status,
    source: task.source,
    quoted_points: task.quoted_points,
    charged_points: task.charged_points,
    created_at: task.created_at,
    finished_at: task.finished_at,
    status_url: task.status_url,
    outputs: task.outputs,
    text_outputs: task.text_outputs,
    error: task.error,
    archived: task.archived,
    reconciliation_required: task.reconciliation_required,
    reconciliation_manual_required: task.reconciliation_manual_required,
    billing: task.billing
      ? { settled: task.billing.settled === true, capped_at_quote: task.billing.capped_at_quote === true }
      : null,
  };
}

// Filter before normalizing legacy names, which may contain an edition label.
// Direct links and the chat guide both consume this same catalog.
export function customerCatalog(items: Model[]) {
  return items.filter(isVisibleModel).map(customerModel);
}

export function customerModel(model: Model): Model {
  const parameters = Object.fromEntries(Object.entries(model.parameters).map(([name, rule]) => [name, customerSchema(rule)]));
  const inputSchema = customerSchema(model.input_schema);
  const properties = inputSchema?.properties as Record<string, unknown> | undefined;
  for (const [name, description] of Object.entries(modelHelp(model.id))) {
    if (parameters[name]) parameters[name].description = description;
    const property = properties?.[name];
    if (property && typeof property === "object" && !Array.isArray(property))
      Object.assign(property, { description });
  }
  return {
    id: customerModelId(model.id),
    name: customerModelId(model.id) === 'doubao-seedance-2-5-260628' ? 'Seedance 2.5' : model.name,
    description: customerDescription(model.description),
    task_type: model.task_type,
    modality: model.modality,
    file_inputs: model.file_inputs,
    defaults: model.defaults,
    parameters,
    input_schema: inputSchema,
    model_version: model.model_version,
    protocols: model.protocols && Object.fromEntries(Object.entries(model.protocols).map(([key, value]) => {
      if (typeof value.model !== 'string') return [key, value];
      const before = value.model;
      const prefix = before.startsWith('hispeed/') ? 'hispeed/' : '';
      const after = prefix + customerModelId(before.slice(prefix.length));
      return [key, {...value, model: after, ...(value.submit_path === '/' + before ? {submit_path: '/' + after} : {})}];
    })),
    published_at: model.published_at,
    pricing_unit: model.pricing_unit,
    supplier: model.supplier?.category ? { category: model.supplier.category } : null,
  };
}
