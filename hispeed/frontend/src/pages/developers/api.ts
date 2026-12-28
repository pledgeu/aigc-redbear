import { authFetch, getCachedUser } from "@/shared/api/auth";
import { retainPollingHint, retryAfterMilliseconds } from "./polling";
import { uploadWithTicket } from "./upload-ticket";
import { customerTask, customerCatalog } from "./customer-view";

export type Parameter = {
  type?: string | string[];
  title?: string;
  description?: string;
  enum?: (string | number | boolean)[];
  default?: unknown;
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
  minItems?: number;
  maxItems?: number;
  required?: boolean;
  properties?: Record<string, unknown>;
  items?: unknown;
  oneOf?: unknown[];
  anyOf?: unknown[];
  allOf?: unknown[];
};
export type InputFile = { file_id: number; role: string };
export type FileRules = {
  min_files: number;
  max_files: number;
  required_groups?: string[][];
  roles: {
    role: string;
    type: string;
    required: boolean;
    max_count: number;
    label?: string;
    max_bytes?: number;
  }[];
};
export type UploadedFile = {
  file_id: number;
  type: string;
  mime_type: string;
  name: string;
  size_bytes: number;
  created_at: string;
};
export type LibraryFile = UploadedFile & { source: "upload" | "generation" };
export type Model = {
  id: string;
  name: string;
  description: string;
  task_type: string;
  modality: string;
  file_inputs?: FileRules;
  defaults: Record<string, unknown>;
  parameters: Record<string, Parameter>;
  input_schema?: Record<string, unknown>;
  model_version?: number;
  protocols?: Record<
    string,
    {
      available: boolean;
      base_path: string;
      model: string;
      submit_path: string;
      sdk_base_path?: string;
      defaults?: Record<string, unknown>;
      stream?: boolean;
    }
  >;
  published_at?: string | null;
  pricing_unit: string;
  supplier?: {
    category: string;
  } | null;
};
export type Application = { id: string; name: string; created_at: string };
export type AppKey = {
  id: string;
  name: string;
  prefix: string;
  active: boolean;
  created_at: string;
  last_used_at: string | null;
  request_count?: number;
  charged_points?: number;
  spend_limit_cny?: string | null;
  spent_cny?: string;
  reserved_cny?: string;
  remaining_cny?: string | null;
  budget_currency?: "CNY";
};
export type IssuedKey = AppKey & { secret: string };
export type GenerationInput = {
  model: string;
  prompt: string;
  parameters: Record<string, unknown>;
  input_files?: InputFile[];
  max_points?: number;
};
export type Generation = GenerationInput & {
  archived?: boolean;
  reconciliation_required?: boolean;
  reconciliation_manual_required?: boolean;
  text_outputs?: { content: string }[];
  billing?: {
    settled?: boolean;
    capped_at_quote?: boolean;
  } | null;
  task_id: string;
  task_type?: string;
  status: string;
  source: string;
  quoted_points: number;
  charged_points: number;
  created_at: string;
  finished_at: string | null;
  status_url: string;
  outputs: { file_id: number | string; type: string; url: string }[];
  error: null | { code: string; message: string; retryable: boolean };
};
export type Usage = {
  request_count: number;
  charged_points: number;
  period_days: number;
  top_models: ModelUsage[];
  model_count?: number;
  succeeded_count?: number;
  failed_count?: number;
  active_count?: number;
  timezone?: string;
  start_at?: string;
  end_at?: string;
  models?: ModelUsage[];
  chart_models?: string[];
  daily?: UsageDay[];
};
export type ModelUsage = {
  model: string;
  request_count: number;
  charged_points?: number;
};
export type UsageDay = {
  date: string;
  request_count: number;
  charged_points: number;
  models: ModelUsage[];
};
export type WebhookConfig = {
  url: string | null;
  enabled: boolean;
  version: number;
  updated_at: string | null;
};
export type WebhookChange = WebhookConfig & { secret?: string };
export type Delivery = {
  event_id: string;
  event_type: string;
  task_id: string;
  status:
    | "pending"
    | "delivering"
    | "retrying"
    | "delivered"
    | "failed"
    | "cancelled";
  attempts: number;
  config_version: number;
  http_status: number | null;
  last_error: string | null;
  next_attempt_at: string | null;
  created_at: string;
  delivered_at: string | null;
};
export type Balance = { balance: number; frozen_balance: number };
export type Quote = { quoted_points: number; expires_at: string };
export type History = {
  items: Generation[];
  total: number;
  capabilities?: Record<string, boolean>;
};

export class ApiError extends Error {
  readonly status: number;
  readonly retryAfterMs: number;
  constructor(status: number, message: string, retryAfterMs = 0) {
    super(message);
    this.status = status;
    this.retryAfterMs = retryAfterMs;
  }
}
export const publicBaseUrl = () =>
  new URL("/api/open/v1", window.location.origin).href;
export const displayMessage = (detail: unknown, fallback: string) =>
  typeof detail === "string" &&
  detail &&
  !/\b(?:Bearer\s+\S+|hd_live_|whsec_|sk-)|(?:api[_ -]?key|secret|authorization)\s*[:=]/i.test(
    detail,
  )
    ? detail
    : fallback;
const root = "/api/developers";
const applicationPath = (id: string) =>
  root + "/applications/" + encodeURIComponent(id);
async function request<T>(
  path: string,
  body?: unknown,
  options: {
    headers?: Record<string, string>;
    signal?: AbortSignal;
    method?: "PUT" | "PATCH";
  } = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  const account = getCachedUser();
  if (account) headers.set("X-Hidata-User-Id", String(account.id));
  if (body !== undefined && !(body instanceof FormData))
    headers.set("Content-Type", "application/json");
  const response = await authFetch(path, {
    method: options.method || (body === undefined ? "GET" : "POST"),
    headers,
    cache: "no-store",
    body:
      body instanceof FormData
        ? body
        : body === undefined
          ? undefined
          : JSON.stringify(body),
    signal: options.signal,
  });
  let data = await response.json().catch(() => null);
  if (!response.ok) {
    // Only the application's public error envelope is safe to show. A proxy or
    // framework validation error can echo an entire request in its detail field.
    const detail =
      data?.error?.message || (data?.success === false ? data.message : "");
    const text = displayMessage(detail, "请求失败");
    const requestId =
      data?.error?.request_id || response.headers.get("X-Request-ID") || "";
    const trace = /^[a-f\d-]{8,64}$/i.test(requestId)
      ? "，请求号 " + requestId
      : "";
    const delay = retryAfterMilliseconds(response.headers.get("Retry-After"));
    throw new ApiError(
      response.status,
      text + "（HTTP " + response.status + trace + "）",
      delay,
    );
  }
  if (!data || typeof data !== "object")
    throw new ApiError(
      response.status,
      "服务返回了无法识别的响应，请稍后刷新。",
    );
  if (typeof data.task_id === "string" && typeof data.status === "string")
    data = customerTask(data);
  else if (Array.isArray(data.items)) {
    data.items = path === root + "/models"
      ? customerCatalog(data.items)
      : data.items.map((item: Generation | Model) =>
          "task_id" in item && "status" in item ? customerTask(item) : item,
        );
  }
  if (typeof data.task_id === "string")
    retainPollingHint(data, response.headers.get("Retry-After"));
  return data;
}

// An unreadable 2xx response may still represent a billable submission.
// Throw before the playground clears the original idempotency key.
function checkedTask(task: Generation, expectedId?: string) {
  if (
    typeof task.task_id !== "string" ||
    !task.task_id.trim() ||
    (expectedId !== undefined && task.task_id !== expectedId) ||
    typeof task.status !== "string" ||
    !Object.hasOwn(statuses, task.status) ||
    !Array.isArray(task.outputs)
  )
    throw new Error("无法确认任务信息，请重试。");
  return task;
}

export const api = {
  models: (signal?: AbortSignal) => request<{ items: Model[] }>(root + "/models", undefined, { signal }),
  apps: (signal?: AbortSignal) => request<{ items: Application[] }>(root + "/applications", undefined, { signal }),
  taskContext: (taskId: string, signal?: AbortSignal) =>
    request<{ application_id: string }>(
      root + "/generations/" + encodeURIComponent(taskId) + "/context",
      undefined, { signal },
    ),
  createApp: (name: string) =>
    request<Application>(root + "/applications", { name }),
  keys: (app: string) =>
    request<{
      items: AppKey[];
      capabilities?: {
        edit_keys: boolean;
        spend_limits: boolean;
        currency: string;
      };
    }>(applicationPath(app) + "/keys"),
  issueKey: (app: string, name: string, spendLimit?: string | null) =>
    request<IssuedKey>(applicationPath(app) + "/keys", {
      name,
      ...(spendLimit !== undefined ? { spend_limit_cny: spendLimit } : {}),
    }),
  editKey: (
    app: string,
    id: string,
    body: { name: string; spend_limit_cny: string | null },
  ) =>
    request<AppKey>(
      applicationPath(app) + "/keys/" + encodeURIComponent(id),
      body,
      { method: "PATCH" },
    ),
  rotate: (app: string, id: string) =>
    request<IssuedKey>(
      applicationPath(app) + "/keys/" + encodeURIComponent(id) + "/rotate",
      {},
    ),
  revoke: (app: string, id: string) =>
    request<AppKey>(
      applicationPath(app) + "/keys/" + encodeURIComponent(id) + "/revoke",
      {},
    ),
  webhook: (app: string) =>
    request<WebhookConfig>(applicationPath(app) + "/webhook"),
  setWebhook: (app: string, body: { url: string; enabled: boolean }) =>
    request<WebhookChange>(applicationPath(app) + "/webhook", body, {
      method: "PUT",
    }),
  rotateWebhook: (app: string) =>
    request<WebhookChange>(applicationPath(app) + "/webhook/rotate", {}),
  deliveries: (app: string, offset: number, limit: number) =>
    request<{ items: Delivery[]; total: number }>(
      applicationPath(app) +
        "/webhook/deliveries?" +
        new URLSearchParams({ offset: String(offset), limit: String(limit) }),
    ),
  retryDelivery: (app: string, eventId: string) =>
    request<Delivery>(
      applicationPath(app) +
        "/webhook/deliveries/" +
        encodeURIComponent(eventId) +
        "/retry",
      {},
    ),
  usage: (app: string, days = 30, signal?: AbortSignal) =>
    request<Usage>(applicationPath(app) + "/usage?days=" + days, undefined, { signal }),
  archive: (app: string, id: string, archived: boolean) =>
    request<Generation>(
      applicationPath(app) +
        "/generations/" +
        encodeURIComponent(id) +
        "/archive",
      { archived },
    ),
  entitlement: (signal?: AbortSignal) =>
    request<{
      id: string;
      name: string;
      application_concurrency: number;
      account_concurrency: number;
      submissions_per_minute: number;
      custom_limits?: boolean;
    }>("/api/developers/entitlement", undefined, { signal }),
  balance: async (signal?: AbortSignal) => {
    const response = await request<Balance | { data: Balance }>(
      "/api/billing/points/overview",
      undefined, { signal },
    );
    return "data" in response ? response.data : response;
  },
  files: (
    app: string,
    filter: { offset: number; limit: number; type?: string },
    signal?: AbortSignal,
  ) => {
    const params = new URLSearchParams({
      offset: String(filter.offset),
      limit: String(filter.limit),
    });
    if (filter.type) params.set("type", filter.type);
    return request<{ items: LibraryFile[]; total: number }>(
      applicationPath(app) + "/files?" + params, undefined, { signal },
    );
  },
  file: (app: string, fileId: number, signal: AbortSignal) =>
    request<UploadedFile>(
      applicationPath(app) + "/files/" + fileId,
      undefined,
      { signal },
    ),
  fileUrl: (app: string, fileId: number) =>
    applicationPath(app) + "/files/" + fileId + "/download",
  upload: (app: string, file: File, signal: AbortSignal) =>
    uploadWithTicket(file, signal, {
      createTicket: () =>
        request(
          applicationPath(app) + "/files/uploads",
          {
            filename: file.name,
            size: file.size,
            ...(file.type ? { content_type: file.type } : {}),
          },
          { signal },
        ),
      ticketUnavailable: (error) =>
        error instanceof ApiError && [404, 405, 501].includes(error.status),
      legacyUpload: () => {
        const form = new FormData();
        form.append("file", file);
        return request<UploadedFile>(applicationPath(app) + "/files", form, {
          signal,
        });
      },
      complete: (fileId) =>
        request<UploadedFile>(
          applicationPath(app) + "/files/uploads/" + fileId + "/complete",
          {},
          { signal },
        ),
    }),
  quote: async (app: string, input: GenerationInput, signal?: AbortSignal) => {
    const quote = await request<Quote>(applicationPath(app) + "/quotes", input, { signal });
    // An absent max_points would remove the server-side budget limit.
    if (
      !Number.isSafeInteger(quote.quoted_points) ||
      quote.quoted_points < 0 ||
      typeof quote.expires_at !== "string" ||
      !Number.isFinite(Date.parse(quote.expires_at))
    )
      throw new Error("报价信息无效，请重新获取。");
    return quote;
  },
  submit: async (app: string, input: GenerationInput, key: string) => {
    const result = await request<Generation>(applicationPath(app) + "/generations", input, {
      headers: { "Idempotency-Key": key },
    });
    return checkedTask(result);
  },
  task: async (app: string, id: string, signal?: AbortSignal) => {
    const result = await request<Generation>(
      applicationPath(app) + "/generations/" + encodeURIComponent(id),
      undefined,
      { signal },
    );
    return checkedTask(result, id);
  },
  history: (
    app: string,
    filter: {
      offset: number;
      limit: number;
      model?: string;
      status?: string;
      source?: string;
      task_id?: string;
      archived?: boolean;
    },
    signal?: AbortSignal,
  ) => {
    const params = new URLSearchParams({
      limit: String(filter.limit),
      offset: String(filter.offset),
    });
    if (filter.model) params.set("model", filter.model);
    if (filter.status) params.set("status", filter.status);
    if (filter.source) params.set("source", filter.source);
    if (filter.task_id) params.set("task_id", filter.task_id);
    if (filter.archived !== undefined)
      params.set("archived", String(filter.archived));
    return request<History>(applicationPath(app) + "/generations?" + params, undefined, { signal });
  },
};
export const humanError = (error: unknown) =>
  error instanceof Error ? error.message : "暂时无法读取，请重试。";
export const points = (value?: number | null) =>
  typeof value === "number" ? value.toLocaleString("zh-CN") : "—";
export const dateTime = (date?: string | null) =>
  date ? new Date(date).toLocaleString("zh-CN", { hour12: false }) : "—";
export const statuses: Record<string, string> = {
  queued: "排队中",
  running: "生成中",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
};
export const isTerminal = (status: string) =>
  ["succeeded", "failed", "cancelled"].includes(status);
