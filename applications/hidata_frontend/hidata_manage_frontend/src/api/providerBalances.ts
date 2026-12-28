import { adminFetch } from "../services/adminAuth";
import { unwrap } from "./admin";

export interface UsageStats {
  call_count: number;
  success_count: number;
  failed_count: number;
  pending_count: number;
  cancelled_count: number;
  success_rate: number | null;
  total_cost_cny: string;
  estimated_cost_cny: string;
  missing_cost_tasks: number;
}
export interface DailyUsage extends UsageStats {
  day: string;
}
export interface ModelPerformance extends UsageStats {
  provider_code: string;
  model_code: string;
  model_name: string;
  model_type: string;
  status: number | null;
  in_catalog: boolean;
  pricing: {
    currency: string;
    strategy: string;
    enabled: boolean;
    prices: Array<{ label: string; amount: string }>;
    unit_characters: number | null;
  };
}
export interface ProviderBalance {
  code: string;
  name: string;
  configured: boolean;
  activity?: UsageStats;
  today_cost_cny?: string;
  balance: string;
  model_count: number;
  cost_30d: string;
  average_30d: string;
  alert_threshold: string;
  days_remaining: number | null;
  warning: boolean;
  call_count_30d: number;
  missing_cost_tasks: number;
  estimated_cost_cny: string;
  alert_email: string;
  enabled: boolean;
  last_synced_at: string | null;
  tracking_started_at: string | null;
  last_alert_at: string | null;
  last_alert_error: string;
}
export interface BalanceReport {
  accounting_version: number;
  analytics_version?: number;
  summary?: UsageStats;
  daily?: DailyUsage[];
  models?: ModelPerformance[];
  activity_start?: string;
  activity_end?: string;
  providers: ProviderBalance[];
  window_start: string;
  window_end: string;
}
export interface ProviderCall {
  task_id: string;
  model_code: string;
  model_name: string;
  provider_request_id: string;
  status: string;
  billable: boolean;
  cost_cny: string | null;
  cost_source: string;
  debited_cny: string;
  occurred_at: string;
}
export interface BalanceMovement {
  id: number;
  kind: string;
  amount: string;
  balance_before: string;
  balance_after: string;
  task_id: string;
  actor: string;
  note: string;
  created_at: string;
}
export interface ModelUsage {
  model_code: string;
  model_name: string;
  call_count: number;
  total_cost_cny: string;
  missing_cost_tasks: number;
}
export interface BalanceDetails {
  items: Array<ProviderCall | BalanceMovement>;
  total: number;
  models: ModelUsage[];
}
const base = "/api/admin/aiproviders";
async function request<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  return unwrap<T>(
    await adminFetch(`${base}${path}`, {
      method,
      ...(body === undefined
        ? {}
        : {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }),
    }),
    "供应商余额操作失败",
  );
}
export const fetchBalances = async () => {
  const result = await request<BalanceReport>("/balances");
  if (result.accounting_version !== 1)
    throw new Error("余额服务尚未升级，请先更新管理后端。");
  return result;
};
export const syncBalances = async () => {
  await fetchBalances();
  return request<BalanceReport>("/balances/settle", "POST");
};
export const saveBalance = async (code: string, body: object) => {
  await fetchBalances();
  return request(`/${encodeURIComponent(code)}/balance`, "PUT", body);
};
export const rechargeBalance = (code: string, body: object) =>
  request(`/${encodeURIComponent(code)}/balance/recharge`, "POST", body);
export const fetchBalanceDetails = (
  code: string,
  kind: string,
  offset: number,
) =>
  request<BalanceDetails>(
    `/${encodeURIComponent(code)}/balance/details?kind=${kind}&offset=${offset}&limit=50`,
  );
export const correctCallCost = (code: string, taskId: string, body: object) =>
  request(
    `/${encodeURIComponent(code)}/balance/calls/${encodeURIComponent(taskId)}`,
    "PUT",
    body,
  );
