import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";
import * as vue from "vue";
import { paymentViewState } from "../src/pages/payment/payment-state.ts";

const source = readFileSync(new URL("../src/pages/payment/payment-page.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(
  source.replaceAll("import.meta.env.VITE_HISPEED_HIDATA_AUTH", '"false"'),
  { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } },
);

// Run the production checkout composable with a local API and no gateway access.
async function checkout(t, overrides = {}, status = {}) {
  let mount, unmount;
  const requests = [];
  const plan = { code: "basic", price_amount: "39.00", monthly_points: 3900, currency: "CNY" };
  const order = { order_no: "OD1", amount: "39.00", grant_points: 3900, status: "pending" };
  const payment = { payment_no: "PY1", amount: "39.00", channel: "alipay", status: "pending" };
  const responses = {
    "/api/billing/plans": [plan],
    "/api/orders?limit=10&offset=0": { items: [], total: 0 },
    "/api/orders/payments/channels": { items: ["alipay", "wechat_pay"] },
    "/api/orders/payments/config/status": { environment: "production" },
    "/api/orders": order,
    "/api/orders/OD1": order,
    "/api/orders/OD1/payments": { payment, client_payload: { type: "alipay_form" } },
    ...overrides,
  };
  const deps = {
    vue: { ...vue, onMounted: (fn) => (mount = fn), onBeforeUnmount: (fn) => (unmount = fn) },
    qrcode: {},
    "./payment-state": { paymentViewState },
    "@/shared/config/runtime": { mockEnabled: false, frontendEnvironment: { environment: "production" } },
    "@/shared/api/auth": {
      getCachedUser: () => ({ id: 1 }),
      authFetch: async () => Response.json({ data: { items: [] } }),
    },
    "./payment-api": {
      ORDERS_API: "/api/orders",
      paymentRequest: async (url, init) => {
        requests.push({ url, init });
        const value = responses[url];
        if (!value) throw new Error("Unexpected request " + url);
        return typeof value === "function" ? value() : structuredClone(value);
      },
      paymentStatus: async () => ({
        payment_no: "PY1", order_no: "OD1", payment_status: "pending",
        channel: "alipay", amount: "39.00",
        order_status: "pending", settlement_status: "awaiting_payment", balance: 0,
        ...status,
      }),
    },
  };
  const exports = {};
  new Function("require", "exports", "window", "sessionStorage", outputText)(
    (name) => deps[name], exports, { addEventListener() {}, removeEventListener() {} },
    { getItem: () => null, setItem() {} },
  );
  const page = exports.usePaymentPage();
  t.after(() => unmount());
  await mount();
  page.mode.value = "plan_purchase";
  return { page, requests, plan, unmount, payments: () => requests.filter((r) => r.url.endsWith("/payments")) };
}

test("changed plan price or recharge points require a new confirmation before starting payment", async (t) => {
  for (const [mode, amount, grant_points] of [
    ["plan_purchase", "49.00", 3900],
    ["plan_purchase", "39.00", 3000],
    ["point_recharge", "50.00", 5000],
  ]) {
    const { page, payments } = await checkout(t, {
      "/api/orders": { order_no: "OD1", amount, grant_points, status: "pending" },
    });
    page.mode.value = mode;
    page.rechargePackage.value = "bonus";
    assert.equal(page.ready.value, true);
    await page.startCheckout();
    assert.equal(payments().length, 0);
    assert.match(page.error.value, /确认/);
  }
});

test("retrying a payment does not apply a changed plan price to an older draft", async (t) => {
  const { page, requests, plan, payments } = await checkout(t, {
    "/api/orders/OD1/payments": () => { throw new Error("timeout"); },
  });
  await page.startCheckout();
  assert.equal(payments().length, 1);
  await page.startCheckout();
  assert.equal(payments().length, 2);
  assert.equal(requests.filter((r) => r.url === "/api/orders").length, 1);
  plan.price_amount = "29.00";
  await page.load();
  await page.startCheckout();
  assert.equal(payments().length, 2);
  assert.match(page.error.value, /确认/);
});

test("leaving while the order is being created stops the subsequent gateway request", async (t) => {
  const pending = Promise.withResolvers();
  const { page, unmount, payments } = await checkout(t, { "/api/orders": () => pending.promise });
  const submit = page.startCheckout();
  unmount();
  pending.resolve({ order_no: "OD1", amount: "39.00", grant_points: 3900, status: "pending" });
  await submit;
  assert.equal(payments().length, 0);
});

test("a mismatched payment response never offers the payment button", async (t) => {
  for (const [amount, channel] of [["49.00", "alipay"], ["39.00", "wechat_pay"]]) {
    const { page, payments } = await checkout(t, {
      "/api/orders/OD1/payments": {
        payment: { payment_no: "PY1", amount, channel, status: "pending" },
        client_payload: { type: "alipay_form" },
      },
    });
    await page.startCheckout();
    assert.equal(payments().length, 1);
    assert.equal(page.checkout.value, null);
    assert.match(page.error.value, /支付/);
  }
});

test("a valid checkout opens once and a superseded payment stays closed on a paid order", async (t) => {
  const { page, payments } = await checkout(t);
  await Promise.all([page.startCheckout(), page.startCheckout()]);
  assert.equal(payments().length, 1);
  assert.equal(page.checkoutState.value.payable, true);
  assert.equal(paymentViewState({
    order_status: "paid", payment_status: "pending", settlement_status: "awaiting_payment",
  }).payable, false);
  assert.equal(paymentViewState(null, { status: "refunded" }).payable, false);
});

test("a stale or mismatched order status cannot enable a gateway link", async (t) => {
  for (const status of [
    { order_status: "expired" }, { order_no: "OD2" }, { amount: "50.00" },
    { payment_status: "unknown" }, { settlement_status: undefined },
  ]) {
    const { page } = await checkout(t, {}, status);
    await page.startCheckout();
    assert.equal(page.checkoutState.value.payable, false);
  }
  const status = {};
  const { page } = await checkout(t, {}, status);
  await page.startCheckout();
  assert.equal(page.checkoutState.value.payable, true);
  status.order_no = "OD2";
  await page.refreshStatus();
  assert.equal(page.checkoutState.value.payable, false);
  assert.match(page.checkError.value, /不一致/);
});
