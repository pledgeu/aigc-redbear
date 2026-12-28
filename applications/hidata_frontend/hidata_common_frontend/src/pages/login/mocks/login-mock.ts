import { mockEnabled } from "@/shared/config/runtime";
import type { AuthPayload } from "../api/login-api";
function assertMock() {
  if (!mockEnabled) throw new Error("当前环境禁止登录演示");
}
export async function mockLoginAuth(
  _path: "/login" | "/register",
  body: Record<string, string>,
): Promise<AuthPayload> {
  assertMock();
  if (!body.account || !body.password)
    throw new Error("请完整填写账号信息");
  const referralCode = body.referral_code || '';
  const user = { id: 1001, account: body.account, username: body.account, role: 'user', point: 0, status: 1 };
  localStorage.setItem('hidata:mock:registered-user', JSON.stringify({ ...user, referral_code: referralCode, company_name: '' }));
  return { authenticated: true, user };
}
