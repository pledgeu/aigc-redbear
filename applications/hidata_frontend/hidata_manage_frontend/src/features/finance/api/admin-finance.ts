import { adminFetch } from "../../../services/adminAuth";
import { unwrap } from "../../../api/admin";
export { fetchAdminUsers } from "../../../api/admin";
export type { AdminUser, AdminPlan } from "../../../api/admin";
const ADMIN_PREFIX = "/api/admin";
const listUrl = (path: string) => `${ADMIN_PREFIX}${path}`;
export interface ProviderUsageTotals {
  task_count: number;
  success_count: number;
  failed_count: number;
  pending_count: number;
  consumed_points: number;
  total_cost_cny: string;
  settled_cost_cny: string;
  estimated_cost_cny: string;
  missing_cost_tasks: number;
}
export interface ProviderUsageReport {
  items: Array<
    ProviderUsageTotals & { provider_code: string; provider_name: string }
  >;
  totals: ProviderUsageTotals;
  start_date: string;
  end_date: string;
}
export async function fetchProviderUsage(
  startDate = "",
  endDate = "",
): Promise<ProviderUsageReport> {
  const query = new URLSearchParams();
  if (startDate) query.set("start_date", startDate);
  if (endDate) query.set("end_date", endDate);
  return unwrap<ProviderUsageReport>(
    await financeFetch(`${listUrl("/aiproviders/usage")}?${query}`),
    "服务商消耗与成本查询失败",
  );
}

export interface ModuleSale {
  mode: "multiplier" | "fixed";
  multiplier: string;
  billing_unit?: "output" | "second"; unit_price_cny: string | null;
}
export interface ModulePricingRow {
  model_code: string;
  name: string;
  media_type: string;
  module: string;
  revision: number;
  sale: ModuleSale | null;
  source: string;
  cost_config: Record<string, unknown>;
  has_cost_override: boolean;
  cost_basis: string;
  cost_source: string;
  currency: string;
  error: string | null;
  sample: {
    params: Record<string, unknown>;
    cost_cny: string;
    sale_cny: string;
    points: number;
  } | null;
}
export async function fetchModulePricing(module: string, keyword = "") {
  return unwrap<{ modules: Record<string, string>; items: ModulePricingRow[] }>(
    await financeFetch(
      `${ADMIN_PREFIX}/pricing?${new URLSearchParams({ module, keyword })}`,
    ),
    "定价读取失败",
  );
}
export async function saveModulePricing(
  module: string,
  code: string,
  input: {
    revision: number;
    sale: ModuleSale;
    cost_config: Record<string, unknown> | null;
  },
) {
  return unwrap<ModulePricingRow>(
    await financeFetch(
      `${ADMIN_PREFIX}/pricing/${encodeURIComponent(module)}/${encodeURIComponent(code)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
      },
    ),
    "定价保存失败",
  );
}
export interface MembershipTag {
  tier: "none" | "basic" | "advanced" | "team";
  sales_channel: "direct" | "channel";
  channel_code: string;
  channel_name: string;
  seats: number;
  expires_at: string | null;
}
export async function fetchUserMembership(id: number) {
  return unwrap<MembershipTag>(
    await financeFetch(`${ADMIN_PREFIX}/users/${id}/membership`),
    "会员标签读取失败",
  );
}
export async function saveUserMembership(id: number, input: MembershipTag) {
  return unwrap<MembershipTag>(
    await financeFetch(`${ADMIN_PREFIX}/users/${id}/membership`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }),
    "会员标签保存失败",
  );
}
export async function initializeMembershipPlans(
  seats: number,
  updateExisting = false,
) {
  return unwrap<{ created: string[]; updated: string[] }>(
    await financeFetch(`${ADMIN_PREFIX}/membership/plans/initialize`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        team_seats: seats,
        update_existing: updateExisting,
      }),
    }),
    "会员套餐初始化失败",
  );
}
export interface ChannelSummary {
  channel_code: string;
  channel_name: string;
  recharge_amount: string;
  grant_points: number;
  consumed_points: number;
  orders: number;
}
export async function fetchChannelSummary(month: string) {
  return unwrap<{ month: string; items: ChannelSummary[] }>(
    await financeFetch(
      `${ADMIN_PREFIX}/membership/channel-summary?${new URLSearchParams({ month })}`,
    ),
    "渠道汇总读取失败",
  );
}
export async function recordFinanceSettlement(input: {
  user_id: number;
  plan_code: string;
  reference: string;
}) {
  return unwrap<{ order_no: string; amount: string }>(
    await financeFetch(`${ADMIN_PREFIX}/membership/finance-settlement`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }),
    "财务收款登记失败",
  );
}

export interface MembershipDefinition {
  code: string;
  name: string;
  price_amount: string;
  monthly_points: number;
  features: {
    total_points: number;
    duration_months: number;
    membership_tier: string;
    seats: number;
  };
}
export async function fetchMembershipDefinitions() {
  return unwrap<{ plans: MembershipDefinition[] }>(
    await financeFetch(`${ADMIN_PREFIX}/membership/definitions`),
    "会员价格读取失败",
  );
}

import { resolveFrontendEnvironment } from "@hidata/frontend-sdk/environment";
const environment = resolveFrontendEnvironment(
  import.meta.env,
  import.meta.env.MODE,
);
async function financeFetch(
  url: string,
  init?: RequestInit,
): Promise<Response> {
  if (environment.mockEnabled) {
    const { mockFinanceFetch } = await import("../mocks/finance-mock");
    return mockFinanceFetch(url, init);
  }
  return adminFetch(url, init);
}

export async function fetchAdminPlans(
  params: import("../../../api/admin").PageParams,
) {
  return unwrap<
    import("../../../api/admin").Paged<import("../../../api/admin").AdminPlan>
  >(
    await financeFetch(
      `/api/admin/billing/plans?${new URLSearchParams({ offset: String((params.page - 1) * params.pageSize), limit: String(params.pageSize), keyword: params.keyword })}`,
    ),
    "套餐读取失败",
  );
}

function planPayload(input: import("../../../api/admin").PlanInput) {
  return {
    code: input.code,
    name: input.name,
    description: input.description,
    features: input.features,
    monthly_points: input.points,
    price_amount: input.price,
    currency: input.currency || "CNY",
    max_concurrent_tasks: input.max_concurrent_tasks ?? 10,
    max_tasks_per_day: input.max_tasks_per_day ?? null,
  };
}
export async function createPlan(
  input: import("../../../api/admin").PlanInput,
) {
  return unwrap<import("../../../api/admin").AdminPlan>(
    await financeFetch("/api/admin/billing/plans", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(planPayload(input)),
    }),
    "创建套餐失败",
  );
}
export async function updatePlan(
  code: string,
  input: import("../../../api/admin").PlanInput,
) {
  return unwrap<import("../../../api/admin").AdminPlan>(
    await financeFetch(`/api/admin/billing/plans/${encodeURIComponent(code)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(planPayload(input)),
    }),
    "保存套餐失败",
  );
}
export async function deletePlan(code: string) {
  return unwrap(
    await financeFetch(`/api/admin/billing/plans/${encodeURIComponent(code)}`, {
      method: "DELETE",
    }),
    "删除套餐失败",
  );
}
export async function togglePlan(code: string) {
  return unwrap<import("../../../api/admin").AdminPlan>(
    await financeFetch(
      `/api/admin/billing/plans/${encodeURIComponent(code)}/toggle`,
      { method: "PATCH" },
    ),
    "切换套餐状态失败",
  );
}
