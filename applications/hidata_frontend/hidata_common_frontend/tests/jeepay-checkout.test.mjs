import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import * as vue from "vue";
import ts from "typescript";
import { compileScript, parse } from "@vue/compiler-sfc";
import { renderToString } from "vue/server-renderer";
import { paymentViewState } from "../src/pages/payment/payment-state.ts";

const read = file => readFileSync(new URL("../src/" + file, import.meta.url), "utf8");
const page = parse(read("pages/payment/PaymentPage.vue")).descriptor;
const script = compileScript(page, { id: "wallet", inlineTemplate: true }).content;
const config = { provider: "jeepay", environment: "production", mock_enabled: false,
  sandbox_enabled: false, recharge_only: true, membership_schedule_supported: false };
const payment = { payment_no: "PY01", channel: "alipay", status: "processing", amount: "0.29" };
const order = { order_no: "O01", amount: "0.29", grant_points: 29, status: "pending" };
const status = { ...payment, ...order, balance: 100, credited_points: 0, payment_status: "processing",
  order_status: "pending", settlement_status: "awaiting_payment" };
const result = { payment, client_payload: { type: "jeepay_qr", code_url: "https://qr.alipay.com/test" } };

async function wallet({ enabled = true, saved = "null", overrides = {} } = {}) {
  let mount, tick, events = 0, state;
  const calls = [], codes = [];
  const data = {
    "/api/orders/payments/channels": { items: ["alipay", "wechat_pay", "unsupported"] },
    "/api/orders/payments/config/status": config,
    "/api/orders?limit=10&offset=0": { items: [], total: 0 },
    "/api/orders": order,
    "/api/orders/O01": { ...order, payments: [payment] },
    "/api/orders/O01/payments": result,
    "/api/orders/payments/PY01/status": status,
    "/api/orders/payments/PY01/sync": status,
    ...overrides,
  };
  const modules = {
    vue: { ...vue, onMounted: fn => { mount = fn; }, onBeforeUnmount() {} },
    "vue-router": { useRoute: () => ({ query: { tab: "recharge", mode: "plan_purchase" } }),
      useRouter: () => ({}), RouterLink: { template: "<a><slot /></a>" } },
    "@/shared/config/runtime": { frontendEnvironment: { environment: "production" }, mockEnabled: false },
    "@/shared/lib/use-home-theme": { useHomeTheme: () => "dark" },
    "@hidata/frontend-sdk/environment": { paymentsEnabled: enabled },
    "@/entities/payment/membership-presentation": {},
    "./payment-state": { paymentViewState },
    qrcode: { __esModule: true, default: { async toDataURL(code) { codes.push(code); return "data:image/png;base64,AA=="; } } },
    "@/shared/api/auth": {
      getCachedUser: () => ({ id: 12 }), async fetchCurrentUser() {},
      async authFetch(path, init = {}) {
        calls.push([path, init.method || "GET", JSON.parse(init.body || "null"), init.headers]);
        return { ok: path in data, json: async () => data[path] };
      },
    },
  };
  const env = {
    window: { addEventListener() {}, removeEventListener() {}, dispatchEvent() { events++; } },
    sessionStorage: { getItem: () => saved, setItem(key, value) { saved = value; } },
    setTimeout: (callback, ms) => { assert.equal(ms, 5000); tick = callback; return 1; },
    clearTimeout() { tick = null; },
  };
  const load = source => {
    const output = {};
    const code = ts.transpileModule(source, {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
    }).outputText;
    new Function("require", "exports", ...Object.keys(env), code)(name => {
      if (name.endsWith(".svg")) return { __esModule: true, default: name };
      if (name.endsWith(".vue")) return { __esModule: true, default: { render: () => null } };
      assert.ok(name in modules, name);
      return modules[name];
    }, output, ...Object.values(env));
    return output;
  };
  modules["@/entities/payment/payment-api"] = load(read("entities/payment/payment-api.ts"));
  const { usePaymentPage } = load(read("pages/payment/payment-page.ts"));
  modules["./payment-page"] = { usePaymentPage: () => (state ??= usePaymentPage()) };
  const component = load(script).default;
  const render = () => renderToString(vue.createSSRApp(component));
  await render();
  await mount();
  return { state, calls, codes, render, data, saved: () => saved, tick: () => tick(), events: () => events };
}

test("disabled checkout never contacts payment endpoints", async () => {
  const { state, calls, render } = await wallet({ enabled: false });
  assert.match(await render(), /积分与用量/);
  assert.equal(state.ready.value, false);
  assert.deepEqual(calls, []);
});

test("Jeepay accepts only standard top-ups and displays the selected channel QR", async () => {
  const { state, calls, render, codes, saved } = await wallet();
  assert.equal(state.mode.value, "point_recharge");
  assert.equal(state.rechargeValidity.value, "2 年");
  assert.deepEqual(state.channels.value, ["alipay", "wechat_pay"]);
  const initial = await render();
  assert.doesNotMatch(initial, /会员套餐|享惠|优惠券|订阅/);
  assert.match(initial, /积分兑换标准/);
  state.amount.value = "0.29";
  assert.equal(state.points.value, 29);
  await state.startCheckout();
  const post = calls.filter(r => r[1] === "POST");
  assert.equal(post.length, 2);
  assert.deepEqual(post[0][2], { order_type: "point_recharge", recharge_package: "standard", recharge_amount: "0.29" });
  assert.match(post[0][3]["Idempotency-Key"], /^checkout-/);
  assert.deepEqual(post[1][2], { channel: "alipay" });
  assert.deepEqual(codes, [result.client_payload.code_url]);
  assert.match(await render(), /使用支付宝扫码支付/);
  assert.doesNotMatch(saved(), /qr\.alipay|code_url/);
  assert.ok(!calls.some(([p]) => p.includes("/plans") || p.includes("coupons")));
});

test("only a matching live Jeepay configuration can authorize a checkout", async () => {
  for (const patch of [{ mock_enabled: true }, { sandbox_enabled: true }, { environment: "test" },
    { provider: "unknown" }, { recharge_only: false }]) {
    const { state, calls } = await wallet({ overrides: { "/api/orders/payments/config/status": { ...config, ...patch } } });
    assert.equal(state.ready.value, false);
    await state.startCheckout();
    assert.ok(calls.every(([, method]) => method === "GET"));
  }
});

test("neither stale purchase selections nor a cached QR are restored", async () => {
  const checkout = await wallet();
  checkout.state.amount.value = "0.29";
  await checkout.state.startCheckout();
  const draft = JSON.parse(checkout.saved());
  const selection = JSON.parse(draft.fingerprint);
  for (const patch of [{ order_type: "plan_purchase" }, { recharge_package: "bonus" }, { coupon_id: 1 }]) {
    const saved = JSON.stringify({ ...draft, fingerprint: JSON.stringify({ ...selection, ...patch }) });
    const { state, calls, codes } = await wallet({ saved });
    assert.equal(state.checkout.value, null);
    assert.equal(state.rechargeRate.value, 100);
    assert.equal(state.amount.value, "50");
    assert.ok(!codes.length && calls.every(([, method]) => method === "GET"));
  }
  const stale = await wallet({ saved: JSON.stringify({ ...draft, checkout: result }) });
  assert.deepEqual(stale.codes, []);
  const resumed = await wallet({ saved: checkout.saved() });
  assert.deepEqual(resumed.codes, [result.client_payload.code_url]);
  assert.equal(resumed.calls.filter(([p, method]) => p === "/api/orders" && method === "POST").length, 0);
});

test("uncertain payment responses query the same transaction until credited", async () => {
  const { state, calls, render, tick, events } = await wallet({ overrides: {
    "/api/orders/O01/payments": { payment: { ...payment, status: "processing" }, client_payload: {} },
    "/api/orders/payments/PY01/sync": { ...status, settlement_status: "credited", order_status: "paid",
      credited_points: 29, balance: 129, payment_status: "success" },
  } });
  state.amount.value = "0.29";
  await state.startCheckout();
  await state.startCheckout();
  assert.match(await render(), /请勿重复支付/);
  assert.equal(state.qr.value, "");
  for (let i = 0; i < 4; i++) await tick();
  assert.deepEqual(calls.filter(r => r[1] === "POST").map(r => r[0]),
    ["/api/orders", "/api/orders/O01/payments", "/api/orders/payments/PY01/sync"]);
  assert.equal(state.checkoutState.value.terminal, true);
  assert.equal(state.balance.value, 129);
  assert.equal(events(), 1);
});

test("manual reconciliation uses POST and WeChat QR is labelled independently", async () => {
  const { state, render, calls } = await wallet({ overrides: {
    "/api/orders/O01/payments": { payment: { ...payment, channel: "wechat_pay" },
      client_payload: { type: "jeepay_qr", code_url: "weixin://offline" } },
    "/api/orders/payments/PY01/status": { ...status, channel: "wechat_pay" },
    "/api/orders/payments/PY01/sync": { ...status, channel: "wechat_pay" },
  } });
  state.channel.value = "wechat_pay";
  state.amount.value = "0.29";
  await state.startCheckout();
  assert.match(await render(), /使用微信扫码支付/);
  await state.refreshStatus(true);
  assert.deepEqual(calls.at(-1).slice(0, 2), ["/api/orders/payments/PY01/sync", "POST"]);
});

test("order amount, grant, channel and unsafe checkout mismatches cannot display a QR", async () => {
  for (const overrides of [
    { "/api/orders": { ...order, amount: "1.00" } },
    { "/api/orders": { ...order, grant_points: 1000 } },
    { "/api/orders/O01/payments": { ...result, payment: { ...payment, channel: "wechat_pay" } } },
    { "/api/orders/O01/payments": { ...result, client_payload: { ...result.client_payload, type: "alipay_form" } } },
  ]) {
    const { state, codes } = await wallet({ overrides });
    state.amount.value = "0.29";
    await state.startCheckout();
    assert.ok(state.error.value);
    assert.deepEqual(codes, []);
  }
});
