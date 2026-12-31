import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import * as vue from "vue";
import ts from "typescript";
import { compileScript, parse } from "@vue/compiler-sfc";
import { renderToString } from "vue/server-renderer";
import { paymentViewState, returnPaymentNo } from "../src/pages/payment/payment-state.ts";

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
const cashier = { payment, client_payload: {
  type: "jeepay_redirect", pay_url: "https://openapi.alipay.com/gateway.do?app_id=123&sign=test%2Bvalue%3D",
} };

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

test("standard top-ups disclose generation limits and still support historical Alipay QR orders", async () => {
  const { state, calls, render, codes, saved } = await wallet();
  assert.equal(state.mode.value, "point_recharge");
  assert.equal(state.rechargeValidity.value, "2 年");
  assert.deepEqual(state.channels.value, ["alipay", "wechat_pay"]);
  const initial = await render();
  assert.doesNotMatch(initial, /会员套餐|享惠|优惠券|订阅/);
  assert.match(initial, /积分兑换标准/);
  assert.match(initial, /到账起 2 年/);
  assert.match(initial, /目前仅测试账号可使用模型生成，请确认使用权限后再充值/);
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

test("Alipay PC opens the authenticated cashier in a new tab and resumes without caching links", async () => {
  const overrides = { "/api/orders/O01/payments": cashier };
  const { state, render, codes, saved } = await wallet({ overrides });
  state.amount.value = "0.29";
  await state.startCheckout();
  assert.equal(state.cashierUrl.value, cashier.client_payload.pay_url);
  assert.deepEqual(codes, []);
  const html = await render();
  assert.match(html, /<a href="https:\/\/openapi\.alipay\.com\/gateway\.do\?app_id=123&amp;sign=test%2Bvalue%3D"[^>]*target="_blank" rel="noopener noreferrer">打开支付宝收银台/);
  assert.doesNotMatch(html, /wallet-qr|支付成功|<form/);
  assert.doesNotMatch(saved(), /pay_url|alipay\.com|sign=/);
  const resumed = await wallet({ saved: saved(), overrides });
  assert.equal(resumed.state.cashierUrl.value, cashier.client_payload.pay_url);
  assert.ok(!resumed.calls.some(([path]) => path === "/api/orders"));
  resumed.data["/api/orders/payments/PY01/sync"] = {
    ...status, settlement_status: "credited", order_status: "paid", payment_status: "success",
    credited_points: 29, balance: 129,
  };
  await resumed.state.refreshStatus(true);
  assert.equal(resumed.state.cashierUrl.value, "");
  assert.doesNotMatch(await resumed.render(), /打开支付宝收银台|alipay\.com/);
  assert.match(await resumed.render(), /已到账 29 积分/);
});

test("untrusted cashier origins, malformed URLs and channel mismatches fail closed", async () => {
  const { state, data, codes } = await wallet();
  state.amount.value = "0.29";
  for (const pay_url of [undefined, "", "http://openapi.alipay.com/pay", "javascript:alert(1)",
    "https://openapi.alipay.com.example.org/pay", "https://evil.example@openapi.alipay.com/pay",
    "https://openapi.alipay.com@evil.example/pay", "https://openapi.alipay.com:1443/pay",
    "https://pay.redbearai.com/\\evil", "https://pay.redbearai.com/abc\n", "https://pay.redbearai.com/a b",
    "https://pay.redbearai.com/" + "x".repeat(16384)]) {
    data["/api/orders/O01/payments"] = { payment, client_payload: { type: "jeepay_redirect", pay_url } };
    await state.startCheckout();
    assert.match(state.error.value, /链接无效/);
    assert.equal(state.checkout.value, null);
    assert.equal(state.cashierUrl.value, "");
  }
  state.channel.value = "wechat_pay";
  data["/api/orders/O01/payments"] = { ...cashier, payment: { ...payment, channel: "wechat_pay" } };
  await state.startCheckout();
  assert.match(state.error.value, /链接无效/);
  assert.equal(state.cashierUrl.value, "");
  assert.deepEqual(codes, []);
});

test("return query locates an order without relying on browser payment assertions", () => {
  assert.equal(returnPaymentNo({ payment_no: "PY01", out_trade_no: "PY99", state: "2" }), "PY01");
  assert.equal(returnPaymentNo({ mchOrderNo: "PY01" }), "PY01");
  assert.equal(returnPaymentNo({ out_trade_no: "PY01" }), "PY01");
  assert.equal(returnPaymentNo({ state: "2", trade_status: "TRADE_SUCCESS" }), "");
  assert.equal(returnPaymentNo({ payment_no: "PY/01", out_trade_no: "PY99" }), "");
  assert.equal(returnPaymentNo({ payment_no: ["PY01", "PY02"] }), "");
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
