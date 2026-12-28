import { resolveFrontendEnvironment } from "@hidata/frontend-sdk/environment";
import type { ReferralCompany, CommissionPolicy } from "../api/referral-api";
const environment = resolveFrontendEnvironment(
  import.meta.env,
  import.meta.env.MODE,
);
const key = "hidata:referral:development:v1";
const zeroRates = Object.fromEntries(
  ["basic", "advanced"].flatMap((t) =>
    ["monthly", "quarterly", "yearly"].map((p) => [`${t}-${p}`, "0"]),
  ),
);
function state(): { companies: ReferralCompany[]; policy: CommissionPolicy } {
  try {
    const s = JSON.parse(localStorage.getItem(key) || "null");
    if (s?.companies && s?.policy) return s;
  } catch {}
  return { companies: [], policy: { revision: 0, rates: zeroRates } };
}
function newInviteCode(companies: ReferralCompany[]) {
  for (let attempt = 0; attempt < 100; attempt++) {
    const values = crypto.getRandomValues(new Uint32Array(3));
    const code = String.fromCharCode(65 + values[0]! % 26, 65 + values[1]! % 26)
      + String(values[2]! % 1000).padStart(3, "0");
    if (!companies.some((item) => [item.code, item.invite_code].includes(code))) return code;
  }
  throw new Error("邀请码生成失败，请稍后重试");
}
export async function referralMock(
  url: string,
  init?: RequestInit,
): Promise<Response> {
  if (!environment.mockEnabled) throw new Error("当前环境禁止推广Mock");
  const target = new URL(url, location.origin),
    data = state();
  const body = init?.body ? JSON.parse(String(init.body)) : {};
  const method = init?.method || "GET";
  let result: unknown;
  if (target.pathname.endsWith("commission-policy")) {
    if (method === "PUT") {
      if (body.revision !== data.policy.revision)
        return new Response(
          JSON.stringify({ success: false, message: "比例已变更，请刷新" }),
          { status: 409 },
        );
      data.policy = { revision: data.policy.revision + 1, rates: body.rates };
    }
    result = data.policy;
  } else if (target.pathname.endsWith("commissions")) {
    result = {
      items: [],
      total: 0,
      pending_amount: "0.00",
      cancelled_amount: "0.00",
    };
  } else if (target.pathname.endsWith("/reset-password")) {
    result = {
      user_id: data.companies.find(
        (c) => c.code === target.pathname.split("/").at(-2),
      )?.recipient_user_id,
    };
  } else if (method === "GET") result = { items: data.companies };
  else if (target.pathname.endsWith("/provision")) {
    const existing = data.companies.find(
      (company) => company.company_name === body.company_name,
    );
    const code = existing?.code || newInviteCode(data.companies);
    const account = body.account || `school_${crypto.randomUUID().replaceAll("-", "").slice(0, 8).toLowerCase()}`;
    const temporary_password = `Hi${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}9!`;
    const company: ReferralCompany & {
      channel_credentials?: { account: string; temporary_password: string; show_once: boolean };
    } = {
      company_name: body.company_name,
      recipient_user_id: existing?.recipient_user_id || Math.floor(Date.now() / 1000),
      landing_url: body.landing_url,
      enabled: body.enabled,
      code,
      invite_code: code,
      revision: (existing?.revision || 0) + 1,
      user_count: existing?.user_count || 0,
      promotion_url: `${body.landing_url.replace(/\/$/, '')}/${encodeURIComponent(code)}`,
      account,
      channel_credentials: { account, temporary_password, show_once: true },
    };
    data.companies = data.companies.filter((item) => item.code !== code);
    data.companies.unshift({ ...company, channel_credentials: undefined });
    result = company;
  }
  else {
    const code =
      method === "PUT"
        ? target.pathname.split("/").at(-1)!
        : newInviteCode(data.companies);
    const previous = data.companies.find((c) => c.code === code);
    if (previous && previous.revision !== body.revision)
      return new Response(
        JSON.stringify({ success: false, message: "公司已变更，请刷新" }),
        { status: 409 },
      );
    const company: ReferralCompany = {
      company_name: body.company_name,
      recipient_user_id:
        body.recipient_user_id || Math.floor(Date.now() / 1000),
      landing_url: body.landing_url,
      enabled: body.enabled,
      code,
      invite_code: previous?.invite_code || code,
      account: previous?.account,
      revision: (previous?.revision || 0) + 1,
      user_count: previous?.user_count || 0,
      promotion_url: `${body.landing_url.replace(/\/$/, '')}/${encodeURIComponent(previous?.invite_code || code)}`,
    };
    data.companies = data.companies.filter((c) => c.code !== code);
    data.companies.unshift(company);
    result = company;
  }
  localStorage.setItem(key, JSON.stringify(data));
  return new Response(
    JSON.stringify({
      success: true,
      data: result,
      message: "本地演示，未写真实数据库",
    }),
    { headers: { "Content-Type": "application/json" } },
  );
}
