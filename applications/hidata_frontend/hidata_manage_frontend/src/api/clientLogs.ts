import { adminFetch } from "../services/adminAuth";
import { unwrap } from "./admin";

export interface ClientLogRecord {
  id: number;
  received_at: string;
  timestamp: string;
  level: "debug" | "info" | "warn" | "error";
  service: string;
  environment: string;
  event: string;
  request_id: string;
  page_path: string;
  message?: string;
  fields?: Record<string, unknown>;
}

export interface ClientLogSummary {
  total: number;
  errors: number;
  warnings: number;
  services: Array<{ service: string; count: number }>;
  levels: Record<string, number>;
}

export interface ClientLogResponse {
  items: ClientLogRecord[];
  total: number;
  limit: number;
  offset: number;
  summary: ClientLogSummary;
}

export async function fetchClientLogs(params: {
  service?: string;
  level?: string;
  keyword?: string;
  limit?: number;
  offset?: number;
}): Promise<ClientLogResponse> {
  const query = new URLSearchParams({
    service: params.service || "",
    level: params.level || "",
    keyword: params.keyword || "",
    limit: String(params.limit || 50),
    offset: String(params.offset || 0),
  });
  const res = await adminFetch(`/api/admin/logs/client?${query.toString()}`);
  return unwrap<ClientLogResponse>(res, "前端运行日志加载失败");
}
