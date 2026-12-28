import { mockEnabled } from "@/shared/config/runtime";
import type { PaymentPlan } from "../membership-presentation";

type MockPayment = {
  payment_no: string;
  channel: string;
  status: string;
  amount: string;
  created_at: string;
};
type MockOrder = {
  order_no: string;
  subject: string;
  amount: string;
  status: string;
  grant_points: number;
  created_at: string;
  payments: MockPayment[];
};
const timestamp = "2026-10-09T08:00:00Z";
const plans: PaymentPlan[] = [1, 3, 12].flatMap((months) =>
  [
    { tier: "basic", name: "基础会员", price: 39, points: 3900 },
    { tier: "advanced", name: "进阶会员", price: 99, points: 9900 },
    { tier: "team", name: "团队会员", price: 299, points: 29900 },
  ].map((item) => ({
    code: `${item.tier}-${months}`,
    name: item.name,
    monthly_points: item.points,
    price_amount: String(item.price * months),
    currency: "CNY",
    max_concurrent_tasks: 3,
    features: {
      membership_tier: item.tier,
      storage_limit_gb: ({ basic: 10, advanced: 20, team: 30 })[item.tier],
      duration_months: months,
      total_points: item.points * months,
      seats: item.tier === "team" ? 3 : 1,
    },
  })),
);
const tasks = Array.from({ length: 24 }, (_, i) => ({
  task_id: `DEMO-TASK-${i + 1}`,
  title: i % 2 ? "品牌宣传视频" : "商品主视觉设计",
  model_name: i % 2 ? "视频生成演示模型" : "图片生成演示模型",
  status: i === 0 ? "running" : "success",
  cost_point: i === 0 ? 0 : 120,
  quoted_point: 120,
  created_at: timestamp,
}));
let balance = 100000;
const orders: MockOrder[] = [
  {
    order_no: "DEMO-ORDER-1",
    subject: "积分充值",
    amount: "50.00",
    status: "paid",
    grant_points: 5000,
    created_at: timestamp,
    payments: [
      {
        payment_no: "PYDEMO1",
        channel: "alipay",
        status: "success",
        amount: "50.00",
        created_at: timestamp,
      },
    ],
  },
];
const transactions = Array.from({ length: 24 }, (_, i) => ({
  transaction_no: `DEMO-TX-${i + 1}`,
  transaction_type: i === 0 ? "order_grant" : "task_cost",
  change_amount: i === 0 ? 5000 : -120,
  balance_after: balance - i * 120,
  description: i === 0 ? "本地充值演示" : "本地创作消耗演示",
  created_at: timestamp,
}));
const idempotency = new Map<string, MockOrder>();

function assertMock() {
  if (!mockEnabled) throw new Error("当前环境禁止模拟支付");
}
function findPayment(paymentNo: string) {
  const order = orders.find((item) =>
    item.payments.some((payment) => payment.payment_no === paymentNo),
  );
  const payment = order?.payments.find((item) => item.payment_no === paymentNo);
  if (!order || !payment) throw new Error("演示订单已重置，请重新创建演示支付");
  return { order, payment };
}
export function confirmMockPayment(paymentNo: string) {
  assertMock();
  const { order, payment } = findPayment(paymentNo);
  if (payment.status === "success") return;
  payment.status = "success";
  order.status = "paid";
  balance += order.grant_points;
  transactions.unshift({
    transaction_no: `DEMO-TX-${crypto.randomUUID()}`,
    transaction_type: "order_grant",
    change_amount: order.grant_points,
    balance_after: balance,
    description: "本地模拟到账，未创建真实订单",
    created_at: new Date().toISOString(),
  });
}
export async function mockPaymentRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  assertMock();
  const url = new URL(path, "http://mock.local");
  const method = init.method || "GET";
  const paginate = (items: unknown[]) => ({
    items: items.slice(
      Number(url.searchParams.get("offset") || 0),
      Number(url.searchParams.get("offset") || 0) +
        Number(url.searchParams.get("limit") || 20),
    ),
    total: items.length,
  });
  let data: unknown;
  if (method === "GET" && url.pathname === "/api/billing/plans") data = plans;
  else if (method === "GET" && url.pathname === "/api/billing/points/overview")
    data = { balance, frozen_balance: 120, total_consumed: 2760 };
  else if (
    method === "GET" &&
    url.pathname === "/api/billing/points/consumption"
  ) {
    const keyword = url.searchParams.get("keyword") || "";
    data = paginate(
      tasks.filter((item) =>
        `${item.title} ${item.task_id} ${item.model_name}`.includes(keyword),
      ),
    );
  } else if (
    method === "GET" &&
    url.pathname === "/api/billing/point-transactions"
  )
    data = paginate(transactions);
  else if (method === "GET" && url.pathname === "/api/orders/payments/channels")
    data = { items: ["alipay", "wechat_pay"] };
  else if (
    method === "GET" &&
    url.pathname === "/api/orders/payments/config/status"
  )
    data = { mock_enabled: true, sandbox_enabled: false };
  else if (method === "GET" && url.pathname === "/api/orders")
    data = paginate(orders);
  else if (method === "POST" && url.pathname === "/api/orders") {
    const body = JSON.parse(String(init.body));
    const key =
      new Headers(init.headers).get("Idempotency-Key") || crypto.randomUUID();
    const plan = plans.find((item) => item.code === body.plan_code);
    if (body.order_type === "plan_purchase" && !plan)
      throw new Error("请选择演示套餐");
    const amount =
      body.order_type === "plan_purchase"
        ? Number(plan!.price_amount)
        : Number(body.recharge_amount);
    if (!Number.isFinite(amount) || amount < 0.01 || amount > 999999.99)
      throw new Error("充值金额不正确");
    const order = idempotency.get(key) || {
      order_no: `DEMO-${crypto.randomUUID()}`,
      subject: plan?.name || (body.recharge_package === "bonus" ? "积分充值享惠 · 3个月有效" : "积分原价充值 · 2年有效"),
      amount: amount.toFixed(2),
      status: "pending",
      grant_points: plan?.monthly_points || Math.floor(Math.round(amount * 100) * (body.recharge_package === "bonus" ? 12 : 10) / 10),
      created_at: new Date().toISOString(),
      payments: [],
    };
    if (!idempotency.has(key)) {
      orders.unshift(order);
      idempotency.set(key, order);
    }
    data = order;
  } else if (
    method === "POST" &&
    /^\/api\/orders\/[^/]+\/payments$/.test(url.pathname)
  ) {
    const order = orders.find(
      (item) =>
        item.order_no === decodeURIComponent(url.pathname.split("/")[3]!),
    );
    if (!order) throw new Error("演示订单不存在");
    const channel = JSON.parse(String(init.body)).channel;
    if (!["alipay", "wechat_pay"].includes(channel))
      throw new Error("演示渠道不支持");
    const payment = order.payments[0] || {
      payment_no: `PY${crypto.randomUUID().replaceAll("-", "")}`,
      channel,
      amount: order.amount,
      status: "pending",
      created_at: new Date().toISOString(),
    };
    if (!order.payments.length) order.payments.push(payment);
    data = {
      payment,
      client_payload: {
        type: "local_mock",
        code_url: "hidata-local-demo://not-a-real-payment",
      },
    };
  } else if (
    method === "GET" &&
    /^\/api\/orders\/payments\/[^/]+\/status$/.test(url.pathname)
  ) {
    const { order, payment } = findPayment(
      decodeURIComponent(url.pathname.split("/")[4]!),
    );
    data = {
      payment_no: payment.payment_no,
      order_no: order.order_no,
      payment_status: payment.status,
      order_status: order.status,
      settlement_status:
        order.status === "paid" ? "credited" : "awaiting_payment",
      credited_points: order.status === "paid" ? order.grant_points : 0,
      grant_points: order.grant_points,
      balance,
      amount: order.amount,
      channel: payment.channel,
    };
  } else if (method === "GET" && /^\/api\/orders\/[^/]+$/.test(url.pathname)) {
    data = orders.find(
      (item) =>
        item.order_no === decodeURIComponent(url.pathname.split("/")[3]!),
    );
    if (!data) throw new Error("演示订单不存在");
  } else throw new Error("当前演示操作尚未实现，未发送到真实后端");
  return structuredClone(data) as T;
}
