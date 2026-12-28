import { adminFetch } from "../../../services/adminAuth";
import { unwrap } from "../../../api/admin";
const ADMIN_PREFIX = "/api/admin";
export interface ReferralCompany {
  code: string;
  invite_code?: string;
  account?: string;
  company_name: string;
  recipient_user_id: number;
  landing_url: string;
  promotion_url: string;
  enabled: boolean;
  revision: number;
  user_count: number;
  channel_credentials?: { account: string; temporary_password: string; show_once: boolean };
}
export type ReferralCompanyInput = Pick<
  ReferralCompany,
  "company_name" | "recipient_user_id" | "landing_url" | "enabled"
>;
export interface CommissionPolicy {
  revision: number;
  rates: Record<string, string | number>;
}
export interface CommissionEntry {
  order_no: string;
  order_type: string;
  user_id: number;
  account: string;
  company_code: string;
  company_name: string;
  recipient_user_id: number;
  base_amount: string;
  rate_percent: string;
  amount: string;
  status: string;
  paid_at: string;
}
export interface CommissionPage {
  items: CommissionEntry[];
  total: number;
  pending_amount: string;
  cancelled_amount: string;
}
export async function fetchReferralCompanies() {
  return unwrap<{ items: ReferralCompany[] }>(
    await adminFetch(`${ADMIN_PREFIX}/membership/companies`),
    "推广公司读取失败",
  );
}
export async function saveReferralCompany(
  input: ReferralCompanyInput,
  existing?: ReferralCompany,
) {
  return unwrap<ReferralCompany>(
    await adminFetch(
      `${ADMIN_PREFIX}/membership/companies${existing ? "/" + existing.code : ""}`,
      {
        method: existing ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          company_name: input.company_name,
          recipient_user_id: input.recipient_user_id,
          landing_url: input.landing_url,
          enabled: input.enabled,
          ...(existing ? { revision: existing.revision } : {}),
        }),
      },
    ),
    "推广公司保存失败",
  );
}
export async function fetchCommissionPolicy() {
  return unwrap<CommissionPolicy>(
    await adminFetch(`${ADMIN_PREFIX}/membership/commission-policy`),
    "分成比例读取失败",
  );
}
export async function saveCommissionPolicy(input: CommissionPolicy) {
  return unwrap<CommissionPolicy>(
    await adminFetch(`${ADMIN_PREFIX}/membership/commission-policy`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }),
    "分成比例保存失败",
  );
}
export async function fetchCommissions(
  month: string,
  companyCode: string,
  offset = 0,
) {
  return unwrap<CommissionPage>(
    await adminFetch(
      `${ADMIN_PREFIX}/membership/commissions?${new URLSearchParams({ month, company_code: companyCode, offset: String(offset), limit: "30" })}`,
    ),
    "分成台账读取失败",
  );
}

export async function provisionChannelAccount(input: {
  account?: string;
  password?: string;
  company_name: string;
  landing_url: string;
  enabled: boolean;
}) {
  return unwrap<ReferralCompany>(
    await adminFetch(`${ADMIN_PREFIX}/membership/companies/provision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }),
    "渠道账号开通失败",
  );
}
export async function resetChannelPassword(code: string, password: string) {
  return unwrap<{ user_id: number }>(
    await adminFetch(
      `${ADMIN_PREFIX}/membership/companies/${encodeURIComponent(code)}/reset-password`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      },
    ),
    "渠道密码重置失败",
  );
}
