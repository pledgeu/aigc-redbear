import { adminFetch } from "../services/adminAuth";
import { unwrap } from "./admin";

export interface TraceLogRecord {
  id: number;
  timestamp?: string;
  received_at?: string;
  level: string;
  service: string;
  logger: string;
  message: string;
  request_id: string;
  http_method?: string;
  path?: string;
  target_service?: string;
  target_path?: string;
  status_code?: number;
  elapsed_ms?: number;
  attempt?: number;
  mock?: boolean;
}

export interface TraceTimelineResponse {
  request_id: string;
  items: TraceLogRecord[];
  total: number;
  services: Array<{ service: string; count: number }>;
  has_errors: boolean;
}

export async function fetchTraceTimeline(
  requestId: string,
): Promise<TraceTimelineResponse> {
  const response = await adminFetch(
    `/api/admin/logs/trace/${encodeURIComponent(requestId)}`,
  );
  return unwrap<TraceTimelineResponse>(response, "调用链加载失败");
}
