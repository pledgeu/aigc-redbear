import { adminFetch } from "../../services/adminAuth";
import { unwrap } from "../../api/admin";

export interface ImageConnection {
  id: string;
  label: string;
  base_url: string;
  upstream_model: string;
  protocol: string;
  enabled?: boolean;
  secret_ref?: string | null;
  credential_configured?: boolean;
}
export interface EligibleModel {
  model_code: string;
  name: string;
  task_type: string;
  modality: string;
  parameters: Record<
    string,
    { type: string; enum?: unknown[]; default?: unknown }
  >;
  defaults: Record<string, unknown>;
}
export interface Publication {
  task_type?: string;
  public_id: string;
  display_name: string;
  description: string;
  model_code: string;
  connection_id: string | null;
  media_connection_id?: string | null;
  enabled: boolean;
  hidden?: boolean;
  retail_multiplier?: string;
  retail_price_source?: "default" | "model";
  default_retail_multiplier?: string;
  created_at: string;
  active_version?: number;
  parameters?: Record<string, unknown>;
  defaults?: Record<string, unknown>;
  input_schema?: Record<string, unknown>;
}
export interface PublicationVersion {
  version: number;
  created_at: string;
  model_code: string;
  task_type: string;
  connection_id: string | null;
  media_connection_id: string | null;
  display_name: string;
  description: string;
  parameters: Record<string, unknown>;
  defaults: Record<string, unknown>;
  input_schema: Record<string, unknown>;
  provider_pricing_rule: Record<string, unknown> | null;
  retail_multiplier?: string | null;
  effective_retail_multiplier?: string;
}
const prefix = "/api/admin/open-platform";
export async function call<T>(
  path: string,
  body?: unknown,
  method = "POST",
): Promise<T> {
  const response = await adminFetch(
    `${prefix}${path}`,
    body === undefined
      ? { method: "GET" }
      : {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  return unwrap<T>(response, "HiSpeed 请求失败，请稍后重试");
}
