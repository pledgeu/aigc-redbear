import { mockEnabled } from "@/shared/config/runtime";
import { authFetch, fetchCurrentUser } from "@/shared/api/auth";

export const ORDERS_API = "/api/orders";
export type Settlement = {
  payment_no: string;
  order_no: string;
  payment_status: string;
  order_status: string;
  settlement_status:
    | "credited"
    | "scheduled"
    | "pending_credit"
    | "awaiting_payment"
    | "refunded";
  credited_points: number;
  grant_points: number;
  balance: number;
  amount: string;
  channel: string;
  last_checked_at?: string;
  sync_error?: string;
};
export async function paymentRequest<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  if (mockEnabled) {
    const { mockPaymentRequest } = await import("./mocks/payment-mock");
    return mockPaymentRequest<T>(path, init);
  }
  const response = await authFetch(path, init);
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload === null || payload?.success === false)
    throw new Error(
      payload?.message || payload?.detail || "暂时无法连接支付服务，请稍后重试",
    );
  return (payload?.data ?? payload) as T;
}
export async function paymentStatus(
  paymentNo: string,
  reconcile = false,
): Promise<Settlement> {
  if (mockEnabled && reconcile) {
    const { confirmMockPayment } = await import("./mocks/payment-mock");
    confirmMockPayment(paymentNo);
  }
  const base = `${ORDERS_API}/payments/${encodeURIComponent(paymentNo)}`;
  const result = reconcile && !mockEnabled
    ? await paymentRequest<Settlement>(`${base}/sync`, { method: "POST" })
    : await paymentRequest<Settlement>(`${base}/status`, { cache: "no-store" });
  if (result.payment_no !== paymentNo)
    throw new Error("支付编号不匹配，请从支付订单重新核实");
  if (result.settlement_status === "credited") {
    if (!mockEnabled)
      await fetchCurrentUser({ force: true }).catch(() => undefined);
    window.dispatchEvent(new Event("hidata:points-updated"));
  }
  return result;
}
export const channelLabel = (channel: string) =>
  ({ alipay: "支付宝", wechat_pay: "微信支付" })[channel] || "其他支付";
export const money = (amount: string | number) =>
  Number(amount || 0).toFixed(2);
export const dateLabel = (date: string) =>
  new Date(date).toLocaleString("zh-CN", { hour12: false });
