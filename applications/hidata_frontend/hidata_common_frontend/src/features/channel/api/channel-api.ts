import { authFetch, getCachedUser } from "@/shared/api/auth";
import { mockEnabled } from "@/shared/config/runtime";
import { workspaceRedirectTarget } from "@/features/auth/model/auth-redirect";
import { ownedMockCompanies } from "../model/mock-group-ownership";
export interface ChannelCompany {
  code: string;
  company_name: string;
  enabled: boolean;
  promotion_url: string;
}
export interface ChannelRow {
  user_id: number;
  account: string;
  payment_no?: string;
  registered_at?: string;
  membership?: string;
  balance?: number;
  currency?: string;
  amount?: string;
  credited_points?: number;
  status?: string;
  username?: string;
  phone_masked?: string;
  account_status?: number;
  role?: string;
  frozen_balance?: number;
  last_login_at?: string;
  joined_at?: string;
}
export interface ChannelReport {
  items?: ChannelRow[];
  total?: number;
  commission_items?: {
    order_no: string;
    account: string;
    amount: string;
    status: string;
  }[];
  pending_commission?: string;
  cancelled_commission?: string;
}
export async function channelApi<T>(path: string, init?: RequestInit): Promise<T> {
  if (!path.startsWith("/api/channel/")) throw new Error("无效渠道接口");
  if (mockEnabled) {
    const url = new URL(path, location.origin);
    let stored: unknown = null;
    try { stored = JSON.parse(localStorage.getItem('hidata:mock:registered-user') || 'null'); } catch { /* Invalid demo data grants no ownership. */ }
    // Invitation attribution never grants ownership of a group.
    const owned = ownedMockCompanies(getCachedUser(), stored);
    if (url.pathname.endsWith('/me')) return { companies: owned } as T;
    const requested = url.pathname.split('/')[3];
    if (!owned.some(item => item.code === requested)) throw new Error('当前账号没有可管理的群组');
    const members = JSON.parse(localStorage.getItem('hidata:mock:channel-members') || '[]');
    const pool = Number(localStorage.getItem('hidata:mock:group-pool') || '1000');
    const memberPath = url.pathname.match(/\/members\/(\d+)$/);
    if (memberPath) {
      const member = members.find((item: ChannelRow) => item.user_id === Number(memberPath[1]));
      if (!member) throw new Error('该用户不是当前群组成员');
      return { ...member, account_status: 1, role: 'user', frozen_balance: 0, total_recharged_points: 0, total_consumed_points: 0, consumed_task_count: 0, recent_transactions: [] } as T;
    }
    if (url.pathname.endsWith('/allocate')) {
      const memberId = Number(url.pathname.split('/').at(-2));
      const amount = Number(JSON.parse(String(init?.body || '{}')).amount || 0);
      const index = members.findIndex((item: ChannelRow) => item.user_id === memberId);
      if (index < 0 || !Number.isSafeInteger(amount) || amount < 1) throw new Error('分配参数无效');
      if (pool < amount) throw new Error('群组积分池余额不足');
      members[index].balance = Number(members[index].balance || 0) + amount;
      localStorage.setItem('hidata:mock:channel-members', JSON.stringify(members));
      localStorage.setItem('hidata:mock:group-pool', String(pool - amount));
      return { user_id: memberId, amount, balance: members[index].balance } as T;
    }
    return (
      url.pathname.endsWith('/overview')
          ? { member_count: members.length, points_pool: pool, allocated_last_7_days: 0, consumed_last_30_days: 0 }
        : url.pathname.endsWith("/members")
          ? {
              items: members.filter((item: ChannelRow) => !url.searchParams.get('keyword') || `${item.account} ${item.username || ''}`.includes(url.searchParams.get('keyword')!)).slice(Number(url.searchParams.get('offset') || 0), Number(url.searchParams.get('offset') || 0) + Number(url.searchParams.get('limit') || 30)),
              total: members.filter((item: ChannelRow) => !url.searchParams.get('keyword') || `${item.account} ${item.username || ''}`.includes(url.searchParams.get('keyword')!)).length,
            }
          : {
              items: [],
              total: 0,
              commission_items: [],
              pending_commission: "0.00",
              cancelled_commission: "0.00",
            }
    ) as T;
  }
  const response = await authFetch(path, { cache: "no-store", ...init, headers: { "Content-Type": "application/json", ...(init?.headers || {}) } });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || !result.success || result.data === undefined)
    throw new Error(result.message || "渠道报表读取失败");
  return result.data;
}


export async function workspaceDestination(target: string): Promise<string> {
  const role = getCachedUser()?.role;
  if (role === "admin" || role === "super_admin") return workspaceRedirectTarget(target, false, role);
  const data = await channelApi<{ companies: ChannelCompany[] }>("/api/channel/me");
  return workspaceRedirectTarget(target, data.companies.length > 0, role);
}
