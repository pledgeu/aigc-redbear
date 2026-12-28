import { frontendEnvironment, mockEnabled } from "@/shared/config/runtime";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import QRCode from "qrcode";
import { paymentViewState } from "./payment-state";
import { authFetch, getCachedUser } from "@/shared/api/auth";
import {
  ORDERS_API,
  paymentRequest,
  paymentStatus,
  type Settlement,
} from "./payment-api";

import type { PaymentPlan as Plan } from "./membership-presentation";
type Payment = {
  payment_no: string;
  channel: string;
  status: string;
  amount: string;
  third_party_trade_no?: string;
  created_at?: string;
};
type Order = {
  order_no: string;
  subject: string;
  amount: string;
  status: string;
  grant_points: number;
  created_at: string;
  payments?: Payment[];
};
type Checkout = {
  payment: Payment;
  client_payload: {
    type: string;
    gateway_url?: string;
    params?: Record<string, string>;
    code_url?: string;
    qr_code?: string;
  };
};
type Coupon = { id: number; discount: string; minimum: string; expires_at: string };
type Draft = {
  coupon?: Coupon;
  fingerprint: string;
  key: string;
  orderNo?: string;
  checkout?: Checkout;
};

const PUBLIC_PAYMENT_CHANNELS = new Set(["alipay", "wechat_pay"]);

export function usePaymentPage() {
  const mode = ref<"point_recharge" | "plan_purchase">(
    import.meta.env.VITE_HISPEED_HIDATA_AUTH === "true" ? "plan_purchase" : "point_recharge",
  );
  const amount = ref("50");
  const rechargePackage = ref<"standard" | "bonus">("standard");
  const rechargeRate = computed(() => rechargePackage.value === "bonus" ? 120 : 100);
  const rechargeValidity = computed(() => rechargePackage.value === "bonus" ? "3 个月" : "2 年");
  const rechargeTitle = computed(() => rechargePackage.value === "bonus" ? "积分充值享惠" : "积分原价充值");
  const availableCoupons = ref<Coupon[]>([]);
  const reservedCoupon = ref<Coupon>();
  const coupons = computed(() => {
    const held = reservedCoupon.value;
    return held && !availableCoupons.value.some(item => item.id === held.id)
      ? [held, ...availableCoupons.value] : availableCoupons.value;
  });
  const couponId = ref<number | null>(null);
  const couponError = ref("");
  async function loadCoupons() {
    try {
      const response = await authFetch("/api/referral/personal/coupons");
      if (response.status === 404) { availableCoupons.value = []; return; }
      const payload = await response.json();
      if (!response.ok || !Array.isArray(payload.data?.items)) throw new Error();
      availableCoupons.value = payload.data.items;
      couponError.value = "";
    } catch { couponError.value = "优惠券加载失败"; }
  }
  const plans = ref<Plan[]>([]);
  const selectedPlanCode = ref("");
  const selectedPlan = computed(() =>
    plans.value.find((p) => p.code === selectedPlanCode.value),
  );
  const supportsScheduledMembership = ref(mockEnabled);
  const unsupportedMembership = computed(
    () =>
      mode.value === "plan_purchase" &&
      Number(selectedPlan.value?.features?.duration_months || 1) > 1 &&
      !supportsScheduledMembership.value,
  );
  const channels = ref<string[]>([]);
  const channel = ref("");
  const balance = ref<number | null>(null);
  const orders = ref<Order[]>([]);
  const ordersPage = ref(1);
  const ordersTotal = ref(0);
  const ordersLoading = ref(false);
  const ordersError = ref("");
  let ordersRequest = 0;
  const loading = ref(true);
  const submitting = ref(false);
  const checking = ref(false);
  const inspecting = ref(false);
  const error = ref("");
  const checkError = ref("");
  const checkout = ref<Checkout | null>(null);
  const settlement = ref<Settlement | null>(null);
  const qr = ref("");
  const checkoutState = computed(() => {
    const state = paymentViewState(settlement.value, checkout.value?.payment);
    // A restored checkout may already have been paid or closed in another tab.
    if (checkout.value && !settlement.value && state.payable)
      return {
        ...state,
        payable: false,
        title: checkError.value ? "暂时无法确认订单状态" : "正在核实订单状态",
        description: "确认订单仍待支付后即可付款。如已付款，请勿重复支付。",
      };
    return state;
  });
  const validAmount = computed(
    () =>
      /^\d+(\.\d{1,2})?$/.test(amount.value) &&
      Number(amount.value) >= 0.01 &&
      Number(amount.value) <= 999999.99,
  );
  const total = computed(() =>
    mode.value === "point_recharge"
      ? validAmount.value
        ? Number(amount.value)
        : 0
      : Number(selectedPlan.value?.price_amount || 0),
  );
  const coupon = computed(() => mode.value === "point_recharge" ? coupons.value.find(item => item.id === couponId.value) : undefined);
  const payable = computed(() => {
    const selected = coupon.value;
    if (!selected || total.value < Number(selected.minimum)) return total.value;
    return (Math.round(total.value * 100) - Math.round(Number(selected.discount) * 100)) / 100;
  });
  const points = computed(() =>
    mode.value === "point_recharge"
      ? Math.floor(Math.round(total.value * 100) * (rechargePackage.value === "bonus" ? 12 : 10) / 10)
      : selectedPlan.value?.monthly_points || 0,
  );
  const ready = computed(
    () =>
      !unsupportedMembership.value &&
      channels.value.includes(channel.value) &&
      total.value > 0 &&
      (mode.value !== "point_recharge" || !couponId.value || (!!coupon.value && total.value >= Number(coupon.value.minimum))) &&
      !loading.value &&
      !submitting.value &&
      !checkout.value &&
      !inspecting.value,
  );
  const storageKey = () =>
    `hidata.payment.draft.${frontendEnvironment.environment}.${getCachedUser()?.id || "unknown"}`;
  let draft: Draft | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let active = true;
  let pollCount = 0;
  let checkoutVersion = 0;
  let checkoutOrderNo: string | undefined;
  const persist = () => {
    try {
      sessionStorage.setItem(storageKey(), JSON.stringify(draft));
    } catch {
      /* storage may be unavailable */
    }
  };

  async function loadOrders() {
    const id = ++ordersRequest;
    ordersLoading.value = true;
    ordersError.value = "";
    try {
      const data = await paymentRequest<{ items: Order[]; total: number }>(
        `${ORDERS_API}?limit=10&offset=${(ordersPage.value - 1) * 10}`,
      );
      if (id !== ordersRequest || !active) return;
      orders.value = data.items;
      ordersTotal.value = data.total;
      return true;
    } catch (e) {
      if (id !== ordersRequest || !active) return;
      ordersError.value = e instanceof Error ? e.message : "加载订单失败";
      return false;
    } finally {
      if (id === ordersRequest && active) ordersLoading.value = false;
    }
  }
  async function changeOrdersPage(direction: number) {
    if (ordersLoading.value) return;
    const previous = ordersPage.value;
    const next = previous + direction;
    if (next < 1 || next > Math.max(1, Math.ceil(ordersTotal.value / 10)))
      return;
    ordersPage.value = next;
    if ((await loadOrders()) === false) ordersPage.value = previous;
  }
  async function load() {
    if (!active) return;
    loading.value = true;
    error.value = "";
    // History availability should not delay selecting a product or paying.
    void loadOrders();
    const results = await Promise.allSettled([
      paymentRequest<Plan[]>("/api/billing/plans").then((products) => {
        if (!active) return;
        plans.value = products;
        if (
          !products.some((product) => product.code === selectedPlanCode.value)
        )
          selectedPlanCode.value = products[0]?.code || "";
      }),
      Promise.all([
        paymentRequest<{ items: string[] }>(`${ORDERS_API}/payments/channels`),
        paymentRequest<{
          environment: string;
          membership_schedule_supported?: boolean;
          mock_enabled: boolean;
          sandbox_enabled: boolean;
        }>(`${ORDERS_API}/payments/config/status`),
      ])
        .then(([available, config]) => {
          if (
            !mockEnabled &&
            (config.mock_enabled ||
              (frontendEnvironment.environment === "production" &&
                (config.sandbox_enabled ||
                  config.environment !== "production")))
          )
            throw new Error("支付服务环境不匹配，已停止发起支付");
          supportsScheduledMembership.value =
            mockEnabled || config.membership_schedule_supported === true;
          return available;
        })
        .then((available) => {
          if (!active) return;
          const publicChannels = available.items.filter((item) =>
            PUBLIC_PAYMENT_CHANNELS.has(item),
          );
          channels.value = publicChannels;
          if (!publicChannels.includes(channel.value))
            channel.value = publicChannels.includes("alipay")
              ? "alipay"
              : publicChannels[0] || "";
        }),
    ]);
    if (!active) return;
    if (results[1]?.status === "rejected") {
      channels.value = [];
      channel.value = "";
    }
    error.value = results
      .filter(
        (result): result is PromiseRejectedResult =>
          result.status === "rejected",
      )
      .map((result) =>
        result.reason instanceof Error
          ? result.reason.message
          : "加载失败，请重试",
      )
      .join("；");
    loading.value = false;
  }
  async function showCheckout(value: Checkout, orderNo?: string) {
    if (!mockEnabled && /mock|sandbox/i.test(value.client_payload.type))
      throw new Error("当前环境拒绝模拟支付结果");
    const version = ++checkoutVersion;
    clearTimeout(timer);
    checkoutOrderNo = orderNo;
    checkout.value = value;
    settlement.value = null;
    checkError.value = "";
    checking.value = false;
    qr.value = "";
    const code = value.client_payload.code_url || value.client_payload.qr_code;
    const image = code
      ? await QRCode.toDataURL(code, { width: 240, margin: 1 })
      : "";
    if (!active || version !== checkoutVersion) return;
    qr.value = image;
    pollCount = 0;
    await refreshStatus(false);
    schedule();
  }
  function schedule() {
    clearTimeout(timer);
    if (
      !active ||
      !checkout.value ||
      checkoutState.value.terminal ||
      pollCount >= 36
    )
      return;
    timer = setTimeout(async () => {
      pollCount++;
      await refreshStatus(pollCount % 4 === 0);
      schedule();
    }, 5000);
  }
  async function refreshStatus(reconcile = true) {
    if (!active || !checkout.value || checking.value) return;
    const paymentNo = checkout.value.payment.payment_no;
    const version = checkoutVersion;
    checking.value = true;
    checkError.value = "";
    try {
      const result = await paymentStatus(paymentNo, reconcile);
      if (!active || version !== checkoutVersion) return;
      if (
        result.payment_no !== paymentNo ||
        (checkoutOrderNo && result.order_no !== checkoutOrderNo) ||
        result.channel !== checkout.value.payment.channel ||
        Number(result.amount) !== Number(checkout.value.payment.amount)
      ) {
        throw new Error("支付记录与订单不一致，请到订单页核实。");
      }
      settlement.value = result;
      balance.value = settlement.value.balance;
      if (checkoutState.value.terminal) {
        clearTimeout(timer);
        if (
          draft?.checkout?.payment.payment_no === paymentNo ||
          draft?.orderNo === result.order_no
        ) {
          draft = null;
          persist();
        }
        await loadOrders();
      }
    } catch (e) {
      if (active && version === checkoutVersion) {
        if (checkoutState.value.payable) settlement.value = null;
        checkError.value =
          e instanceof Error ? e.message : "暂时无法查询，请稍后重试";
      }
    } finally {
      if (version === checkoutVersion) checking.value = false;
    }
  }
  async function startCheckout() {
    if (!ready.value) return;
    submitting.value = true;
    error.value = "";
    try {
      const body =
        mode.value === "point_recharge"
          ? { order_type: mode.value, recharge_amount: total.value.toFixed(2), recharge_package: rechargePackage.value, ...(coupon.value ? { coupon_id: coupon.value.id } : {}) }
          : { order_type: mode.value, plan_code: selectedPlanCode.value };
      const expectedAmount = payable.value;
      const expectedPoints = points.value;
      const method = channel.value;
      const fingerprint = JSON.stringify({ ...body, channel: method });
      if (!draft || draft.fingerprint !== fingerprint) {
        draft = { fingerprint, key: `checkout-${crypto.randomUUID()}`, coupon: coupon.value };
        reservedCoupon.value = coupon.value;
        persist();
      }
      // Re-read an existing order on retry. A plan's price or benefits may
      // have changed since the order was created, even with the same code.
      const order = draft.orderNo
        ? await paymentRequest<Order>(`${ORDERS_API}/${encodeURIComponent(draft.orderNo)}`)
        : await paymentRequest<Order>(ORDERS_API, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "Idempotency-Key": draft.key,
            },
            body: JSON.stringify(body),
          });
      if (!active) return;
      if (!order.order_no || (draft.orderNo && draft.orderNo !== order.order_no))
        throw new Error("无法确认订单编号，请到订单页核实。");
      if (
        order.status !== "pending" ||
        Number(order.amount) !== expectedAmount ||
        order.grant_points !== expectedPoints
      ) {
        draft = null;
        persist();
        throw new Error(order.status !== "pending"
          ? "该订单已结束，请到订单页核实支付状态。"
          : "订单金额或积分与确认信息不一致，请重新加载并确认。");
      }
      if (!draft.orderNo) {
        draft.orderNo = order.order_no;
        persist();
      }
      const value = await paymentRequest<Checkout>(
        `${ORDERS_API}/${encodeURIComponent(draft.orderNo)}/payments`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ channel: method }),
        },
      );
      if (!active) return;
      if (
        !value.payment?.payment_no ||
        value.payment.channel !== method ||
        Number(value.payment.amount) !== expectedAmount
      )
        throw new Error("支付金额或渠道与确认信息不一致，请到订单页核实。");
      draft.checkout = value;
      persist();
      await showCheckout(value, order.order_no);
      await loadOrders();
    } catch (e) {
      error.value = e instanceof Error ? e.message : "创建支付失败，请重试";
    } finally {
      submitting.value = false;
    }
  }
  function openAlipay() {
    if (mockEnabled) {
      checkError.value =
        "本地演示不会跳转真实支付，请点击核实到账状态完成模拟。";
      return;
    }
    if (!checkoutState.value.payable) return;
    const payload = checkout.value?.client_payload;
    if (payload?.type !== "alipay_form" || !payload.gateway_url) return;
    let gateway: URL;
    try {
      gateway = new URL(payload.gateway_url);
    } catch {
      checkError.value = "支付地址异常，请联系客服";
      return;
    }
    if (
      gateway.protocol !== "https:" ||
      (frontendEnvironment.environment === "production" &&
        gateway.hostname !== "openapi.alipay.com") ||
      !["openapi.alipay.com", "openapi-sandbox.dl.alipaydev.com"].includes(
        gateway.hostname,
      )
    ) {
      checkError.value = "支付地址异常，请联系客服";
      return;
    }
    const form = document.createElement("form");
    form.action = gateway.href;
    form.method = "POST";
    form.target = "_blank";
    form.acceptCharset = "utf-8";
    Object.entries(payload.params || {}).forEach(([name, value]) => {
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = name;
      input.value = String(value);
      form.appendChild(input);
    });
    document.body.appendChild(form);
    form.submit();
    form.remove();
  }
  async function checkOrder(order: Order, paymentNo?: string) {
    if (inspecting.value || submitting.value) return false;
    inspecting.value = true;
    error.value = "";
    try {
      const detail = await paymentRequest<Order>(
        `${ORDERS_API}/${encodeURIComponent(order.order_no)}`,
      );
      const attempts = [...(detail.payments || [])].sort((a, b) =>
        String(b.created_at || "").localeCompare(String(a.created_at || "")),
      );
      const payment = paymentNo
        ? attempts.find((p) => p.payment_no === paymentNo)
        : attempts.find((p) => p.status === "success") ||
          attempts.find((p) => ["pending", "processing"].includes(p.status)) ||
          attempts[0];
      if (!active) return false;
      if (!payment) {
        error.value = "该订单尚未发起支付，请重新选择金额";
        return false;
      }
      await showCheckout({ payment, client_payload: { type: "existing" } }, order.order_no);
      await refreshStatus(true);
      return true;
    } catch (e) {
      error.value = e instanceof Error ? e.message : "查询失败";
      return false;
    } finally {
      inspecting.value = false;
    }
  }
  function newCheckout() {
    if (submitting.value || inspecting.value) return;
    checkoutVersion++;
    clearTimeout(timer);
    checking.value = false;
    couponId.value = null;
    reservedCoupon.value = undefined;
    void loadCoupons();
    qr.value = "";
    error.value = "";
    checkout.value = null;
    settlement.value = null;
    checkError.value = "";
    draft = null;
    persist();
  }
  function onFocus() {
    if (submitting.value || inspecting.value) return;
    if (checkout.value) {
      void refreshStatus(true);
      schedule();
    } else void load();
  }
  onMounted(async () => {
    void loadCoupons();
    await load();
    if (!active) return;
    try {
      draft = JSON.parse(
        mockEnabled ? "null" : sessionStorage.getItem(storageKey()) || "null",
      ) as Draft | null;
      if (draft?.checkout || draft?.coupon) {
        const selection = JSON.parse(draft.fingerprint);
        if (!channels.value.includes(selection.channel)) {
          draft = null;
          persist();
        } else {
          mode.value =
            selection.order_type === "plan_purchase"
              ? "plan_purchase"
              : "point_recharge";
          if (mode.value === "point_recharge")
            amount.value = String(selection.recharge_amount);
          else selectedPlanCode.value = selection.plan_code;
          rechargePackage.value = selection.recharge_package === "bonus" ? "bonus" : "standard";
          channel.value = selection.channel;
          reservedCoupon.value = draft.coupon;
          couponId.value = draft.coupon?.id || null;
          if (draft.checkout) await showCheckout(draft.checkout, draft.orderNo);
        }
      }
    } catch {
      draft = null;
    }
    if (active) window.addEventListener("focus", onFocus);
  });
  onBeforeUnmount(() => {
    active = false;
    clearTimeout(timer);
    window.removeEventListener("focus", onFocus);
  });
  return {
    rechargePackage,
    rechargeRate,
    coupons, couponId, couponError, loadCoupons, payable,
    rechargeValidity,
    rechargeTitle,
    unsupportedMembership,
    mode,
    amount,
    plans,
    selectedPlanCode,
    selectedPlan,
    channels,
    channel,
    balance,
    orders,
    ordersPage,
    ordersTotal,
    ordersLoading,
    ordersError,
    loadOrders,
    changeOrdersPage,
    loading,
    submitting,
    checking,
    inspecting,
    checkoutState,
    error,
    checkError,
    checkout,
    settlement,
    qr,
    validAmount,
    total,
    points,
    ready,
    load,
    startCheckout,
    refreshStatus,
    openAlipay,
    checkOrder,
    newCheckout,
  };
}
