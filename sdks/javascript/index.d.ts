/// <reference types="node" />

export type MediaType = 'image' | 'audio' | 'video';
export type GenerationStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export interface InputFile { file_id: number; role: 'reference_image' | 'first_frame' | 'last_frame' | 'reference_audio' }
export interface GenerationInput {
  model: string;
  prompt: string;
  parameters?: Record<string, string | number | boolean>;
  input_files?: InputFile[];
  max_points?: number;
}
export interface Output { file_id: number; type: MediaType; url: string }
export interface Generation {
  task_id: string;
  model: string;
  status: GenerationStatus;
  outputs: Output[];
  status_url: string;
  quoted_points: number;
  charged_points: number;
  error: { code: string; message: string; retryable: boolean } | null;
  [key: string]: unknown;
}
export interface PublicModel {
  id: string;
  name: string;
  description: string;
  modality: MediaType;
  task_type: string;
  defaults: Record<string, unknown>;
  parameters: Record<string, unknown>;
  file_inputs: { min_files: number; max_files: number; roles: { role: InputFile['role']; type: MediaType; required: boolean; max_count: number }[] };
  [key: string]: unknown;
}
export interface UploadedFile { file_id: number; type: MediaType; mime_type: string; size_bytes: number; name: string; created_at: string }
export interface WebhookEvent {
  event_id: string;
  type: 'generation.succeeded' | 'generation.failed' | 'generation.cancelled';
  created_at: string;
  data: { task_id: string; model: string; status: GenerationStatus; quoted_points: number; charged_points: number; outputs: Output[] };
  [key: string]: unknown;
}
export interface RequestOptions { signal?: AbortSignal }
export interface VerifyOptions { toleranceSeconds?: number; now?: number }
export type WebhookHeaders = Headers | Record<string, string | string[] | undefined>;
export class ApiError extends Error { statusCode: number; code: string; requestId?: string; retryAfterMs?: number; retryable: boolean; idempotencyKey?: string }
export class GenerationError extends Error { task: Generation }
export class TimeoutError extends Error { idempotencyKey?: string }
export class ProtocolError extends Error { idempotencyKey?: string }
export class HiDataClient {
  constructor(config: { apiKey: string; baseUrl: string; timeoutMs?: number; maxRetries?: number });
  readonly baseUrl: string;
  readonly timeoutMs: number;
  readonly maxRetries: number;
  models(options?: RequestOptions): Promise<{ items: PublicModel[] }>;
  getModel(id: string, options?: RequestOptions): Promise<PublicModel>;
  quote(input: GenerationInput, options?: RequestOptions): Promise<{ quoted_points: number; expires_at: string }>;
  generate(input: GenerationInput, options?: { idempotencyKey?: string; signal?: AbortSignal }): Promise<Generation>;
  getGeneration(id: string, options?: RequestOptions): Promise<Generation>;
  listGenerations(filters?: { limit?: number; offset?: number; model?: string; status?: GenerationStatus; signal?: AbortSignal }): Promise<{ items: Generation[]; total: number }>;
  uploadFile(pathOrBlob: string | Blob, options?: { mimeType?: string; filename?: string; signal?: AbortSignal }): Promise<UploadedFile>;
  wait(taskOrId: Generation | string, options?: { timeoutMs?: number; pollIntervalMs?: number; signal?: AbortSignal }): Promise<Generation>;
  downloadOutput(outputOrUrl: Output | string, destination: string, options?: RequestOptions): Promise<string>;
  verifyWebhook(rawBody: Uint8Array, headers: WebhookHeaders, secret: string | string[], options?: VerifyOptions): WebhookEvent;
}
export function verifyWebhook(rawBody: Uint8Array, headers: WebhookHeaders, secret: string | string[], options?: VerifyOptions): WebhookEvent;
