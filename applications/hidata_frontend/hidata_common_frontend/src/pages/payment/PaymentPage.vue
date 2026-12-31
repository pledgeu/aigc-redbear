<template>
  <main class="wallet-page" :data-theme="theme">
    <nav class="wallet-nav">
      <div class="wallet-nav-actions">
        <RouterLink to="/home"
          >返回首页 <span aria-hidden="true">↗</span></RouterLink
        >
      </div>
    </nav>
    <header class="wallet-header">
      <div>
        <p class="wallet-eyebrow">创作账户</p>
        <h1>{{ paymentsEnabled ? (mockEnabled ? '会员与积分' : '积分中心') : '积分与用量' }}</h1>
        <p>{{ paymentsEnabled ? (mockEnabled ? '选择会员计划，或按需补充积分，让创作持续发生。' : '按需充值积分，查看支付订单和使用明细。') : '查看当前积分、任务消耗和积分流水。' }}</p>
      </div>
    </header>
    <p v-if="paymentsEnabled && mockEnabled" class="wallet-alert" role="status">
      本地演示数据 ·
      不创建真实订单，不连接支付渠道。点击刷新到账状态可模拟支付成功。
    </p>
    <PointsOverview />
    <nav class="points-navigation" aria-label="积分中心导航">
      <RouterLink
        v-for="item in sections"
        :key="item.key"
        :to="{ path: '/payment', query: { tab: item.key } }"
        :class="{ active: section === item.key }"
        :aria-current="section === item.key ? 'page' : undefined"
        >{{ item.label }}</RouterLink
      >
    </nav>
    <PointsActivity
      v-if="section === 'consumption' || section === 'transactions'"
      :key="section"
      :kind="section"
    />
    <div
      v-if="error && (section === 'recharge' || section === 'orders')"
      class="wallet-alert"
      role="alert"
    >
      {{ error }} <button @click="load">重新加载</button>
    </div>
    <div
      v-if="unsupportedMembership && section === 'recharge'"
      class="wallet-alert"
      role="alert"
    >
      当前支付服务尚未开放分月发放的多月会员，请选择其他套餐。
    </div>
    <div
      v-if="paymentsEnabled"
      v-show="section === 'recharge'"
      class="wallet-grid"
      :class="{ 'wallet-grid--selecting': !checkout }"
    >
      <section class="wallet-card wallet-products">
        <fieldset
          v-if="!checkout"
          class="wallet-product-fields"
          :disabled="submitting || inspecting"
        >
          <div v-if="mockEnabled" class="wallet-tabs" role="tablist" aria-label="充值类型">
            <button
              role="tab"
              aria-label="会员套餐"
              :aria-selected="mode === 'plan_purchase'"
              :class="{ active: mode === 'plan_purchase' }"
              @click="mode = 'plan_purchase'"
            >
              <span class="wallet-option-icon" aria-hidden="true">✦</span
              ><span
                ><strong>会员套餐</strong
                ><small>持续创作 · 额外赠送积分</small></span
              ><span class="wallet-option-check" aria-hidden="true">{{
                mode === "plan_purchase" ? "✓" : "→"
              }}</span>
            </button>
            <button
              role="tab"
              aria-label="积分超市"
              :aria-selected="mode === 'point_recharge'"
              :class="{ active: mode === 'point_recharge' }"
              @click="mode = 'point_recharge'"
            >
              <span class="wallet-option-icon" aria-hidden="true">＋</span
              ><span
                ><strong>积分超市</strong
                ><small>两种套餐 · 按需补充</small></span
              ><span class="wallet-option-check" aria-hidden="true">{{
                mode === "point_recharge" ? "✓" : "→"
              }}</span>
            </button>
          </div>
          <template v-if="mode === 'point_recharge'">
            <h2 v-if="mockEnabled">选择积分套餐</h2>
            <p v-if="mockEnabled" class="wallet-muted">
              长期储备，或短期享惠。选择适合你的创作节奏。
            </p>
            <div v-if="mockEnabled" class="recharge-packages" aria-label="积分套餐">
              <button
                type="button"
                :class="{ selected: rechargePackage === 'standard' }"
                :aria-pressed="rechargePackage === 'standard'"
                @click="rechargePackage = 'standard'"
              >
                <span class="recharge-package-heading"
                  >积分原价充值
                  <span>{{
                    rechargePackage === "standard" ? "●" : "○"
                  }}</span></span
                >
                <strong>原价积分 <small>×1</small></strong>
                <span>2 年有效</span><small>适合长期储备，慢慢用</small>
              </button>
              <button
                type="button"
                :class="{ selected: rechargePackage === 'bonus' }"
                :aria-pressed="rechargePackage === 'bonus'"
                @click="rechargePackage = 'bonus'"
              >
                <span class="recharge-package-heading"
                  >积分充值享惠
                  <span>{{
                    rechargePackage === "bonus" ? "●" : "○"
                  }}</span></span
                >
                <strong>享惠积分 <small>×1.2</small></strong>
                <span>3 个月有效 · 多得 20%</span
                ><small>适合近期集中创作</small>
              </button>
            </div>
            <h2>选择充值金额</h2>
            <div class="wallet-exchange">
              <span>积分兑换标准</span
              ><strong>¥1 <span>＝</span> {{ rechargeRate }} 积分</strong>
            </div>
            <div class="wallet-amounts">
              <button
                v-for="value in [10, 50, 100, 500]"
                :key="value"
                :class="{ selected: amount === String(value) }"
                :aria-pressed="amount === String(value)"
                @click="amount = String(value)"
              >
                <span class="recharge-option-note">{{
                  {
                    10: "灵活体验",
                    50: "轻量补充",
                    100: "日常创作",
                    500: "充足储备",
                  }[value]
                }}</span
                ><strong><small>¥</small>{{ value }}</strong
                ><span
                  >{{
                    (value * rechargeRate).toLocaleString("zh-CN")
                  }}
                  积分</span
                >
              </button>
              <label
                class="wallet-custom"
                :class="{
                  selected: !['10', '50', '100', '500'].includes(amount),
                }"
                ><span>自定义金额</span>
                <div>
                  <b>¥</b
                  ><input
                    v-model="amount"
                    inputmode="decimal"
                    aria-label="自定义充值金额"
                    :aria-invalid="!validAmount"
                    placeholder="输入金额"
                    :aria-describedby="
                      !validAmount ? 'recharge-amount-error' : undefined
                    "
                  />
                </div>
                <small>最低 0.01 元</small></label
              >
            </div>
          </template>
          <template v-else>
            <div class="membership-heading">
              <div>
                <h2>选择适合你的会员</h2>
              </div>
              <div
                v-if="periods.length"
                class="membership-periods"
                aria-label="会员付费周期"
              >
                <button
                  v-for="period in periods"
                  :key="period"
                  :aria-label="periodLabel(period)"
                  :aria-pressed="planPeriod === period"
                  :class="{ active: planPeriod === period }"
                  @click="selectPeriod(period)"
                >
                  {{ periodLabel(period)
                  }}<small v-if="periodSavings(period)"
                    >最多省 ¥{{ money(periodSavings(period)) }}</small
                  >
                </button>
              </div>
            </div>
            <p class="wallet-muted">
              按当前在售套餐选择周期。优惠仅与同等级、同权益月付累计金额比较。
            </p>
            <div v-if="loading" class="membership-loading" role="status">
              正在加载会员套餐与最新价格…
            </div>
            <div v-else class="membership-plans">
              <button
                v-for="plan in visiblePlans"
                :key="plan.code"
                class="membership-plan"
                :class="{ selected: selectedPlanCode === plan.code }"
                :aria-pressed="selectedPlanCode === plan.code"
                :aria-label="`选择${plan.name}`"
                @click="selectedPlanCode = plan.code"
              >
                <span class="membership-plan-top"
                  ><span class="membership-tag">{{ planTag(plan) }}</span
                  ><span class="membership-check" aria-hidden="true">{{
                    selectedPlanCode === plan.code ? "✓" : ""
                  }}</span></span
                >
                <span v-if="planDiscount(plan, plans)" class="membership-offer"
                  ><b>{{ planDiscount(plan, plans)!.label }}</b
                  >{{ periodLabel(planMonths(plan)) }}优惠 · 省 ¥{{
                    money(planDiscount(plan, plans)!.saving)
                  }}</span
                >
                <span class="membership-name">{{ planTitle(plan) }}</span>
                <span class="membership-price"
                  ><small>{{
                    plan.currency === "CNY" ? "¥" : plan.currency
                  }}</small
                  ><strong>{{
                    Number(plan.price_amount).toLocaleString("zh-CN", {
                      maximumFractionDigits: 2,
                    })
                  }}</strong
                  ><span
                    >/
                    {{ periodLabel(planMonths(plan)).replace("付", "") }}</span
                  ></span
                >
                <span
                  v-if="planDiscount(plan, plans)"
                  class="membership-original"
                  >月付累计
                  <s>¥{{ money(planDiscount(plan, plans)!.original) }}</s></span
                >
                <span class="membership-average">{{
                  planMonths(plan) > 1
                    ? `折合 ${plan.currency === "CNY" ? "¥" : plan.currency + " "}${money(Number(plan.price_amount) / planMonths(plan))} / 月，按${periodLabel(planMonths(plan)).replace("付", "")}支付`
                    : plan.features?.duration_months
                      ? "权益发放以套餐配置为准"
                      : "单次购买，到账权益以订单记录为准"
                }}</span>
                <span class="membership-intro">{{
                  planIntroduction(plan)
                }}</span>
                <span class="membership-credits"
                  ><strong>{{
                    planTotalPoints(plan).toLocaleString("zh-CN")
                  }}</strong
                  ><span>周期总积分</span></span
                >
                <span class="membership-benefits"
                  ><span v-for="benefit in planBenefits(plan)" :key="benefit"
                    ><span aria-hidden="true">✓</span>{{ benefit }}</span
                  ></span
                >
                <span class="membership-select"
                  >{{
                    selectedPlanCode === plan.code
                      ? "已选择此套餐"
                      : "选择此套餐"
                  }}<span aria-hidden="true">{{
                    selectedPlanCode === plan.code ? "✓" : "→"
                  }}</span></span
                >
              </button>
            </div>
            <p v-if="!loading && !plans.length" class="wallet-empty">
              暂无在售套餐，可以先使用积分充值。
            </p>
          </template>
        </fieldset>
        <template v-else>
          <p class="wallet-eyebrow">订单信息</p>
          <h2>本次支付订单</h2>
          <p class="wallet-muted">请核对当前订单，到账状态会自动更新。</p>
          <dl class="wallet-summary">
            <div>
              <dt>订单编号</dt>
              <dd class="wallet-order-number">
                {{ settlement?.order_no || checkout.payment.payment_no }}
              </dd>
            </div>
            <div>
              <dt>支付方式</dt>
              <dd>{{ channelLabel(checkout.payment.channel) }}</dd>
            </div>
            <div>
              <dt>订单积分</dt>
              <dd>
                {{
                  settlement
                    ? settlement.grant_points.toLocaleString("zh-CN") + " 积分"
                    : "正在查询…"
                }}
              </dd>
            </div>
            <div class="wallet-total">
              <dt>订单金额</dt>
              <dd>¥ {{ money(checkout.payment.amount) }}</dd>
            </div>
          </dl>
          <p class="wallet-footnote">
            如需修改金额或支付方式，可点击“继续选购”。已付款请先核实到账状态。
          </p>
          <RouterLink class="wallet-text-button" to="/payment?tab=orders"
            >查看全部订单 →</RouterLink
          >
        </template>
      </section>
      <aside
        class="wallet-card wallet-checkout"
        id="checkout-status"
        aria-live="polite"
      >
        <template v-if="!checkout"
          ><header class="checkout-header">
            <p class="wallet-eyebrow">ORDER SUMMARY</p>
            <div class="checkout-heading">
              <h2 class="checkout-title">订单确认</h2>
              <span class="checkout-step">{{
                mode === "plan_purchase" ? "会员订阅" : "积分充值"
              }}</span>
            </div>
          </header>
          <div class="checkout-benefit">
            <p class="checkout-benefit-label">
              {{
                mode === "plan_purchase" &&
                selectedPlan?.features?.duration_months
                  ? "首月权益"
                  : "预计到账"
              }}
            </p>
            <div class="wallet-points">
              {{ points.toLocaleString("zh-CN") }}<small>积分</small>
            </div>
            <p
              v-if="
                mode === 'plan_purchase' &&
                selectedPlan?.features?.duration_months
              "
              class="wallet-muted"
            >
              总权益
              {{ selectedPlan.features.total_points?.toLocaleString("zh-CN") }}
              积分，分
              {{ selectedPlan.features.duration_months }}
              个月发放，当期有效。续费权益在新周期开始时生效。
            </p>
          </div>
          <dl class="wallet-summary">
            <div>
              <dt>商品</dt>
              <dd>
                {{
                  mode === "point_recharge"
                    ? rechargeTitle
                    : selectedPlan?.name || "创作套餐"
                }}
              </dd>
            </div>
            <div v-if="mode === 'point_recharge'">
              <dt>积分有效期</dt>
              <dd>到账起 {{ rechargeValidity }}</dd>
            </div>
            <div v-if="selectedDiscount">
              <dt>周期优惠</dt>
              <dd class="checkout-discount">
                {{ selectedDiscount.label }} · 已省 ¥{{
                  money(selectedDiscount.saving)
                }}
              </dd>
            </div>
          </dl>
          <label v-if="mockEnabled && mode === 'point_recharge' && coupons.length" class="wallet-coupon">
            积分充值优惠券
            <select v-model="couponId" :disabled="submitting || inspecting">
              <option :value="null">不使用优惠券</option>
              <option v-for="item in coupons" :key="item.id" :value="item.id" :disabled="total < Number(item.minimum)">
                满 {{ Number(item.minimum) }} 减 {{ Number(item.discount) }} 元 · {{ new Date(item.expires_at).toLocaleDateString('zh-CN') }} 到期
              </option>
            </select>
          </label>
          <p v-if="mode === 'point_recharge' && couponError" role="status">{{ couponError }} <button @click="loadCoupons">重试</button></p>
          <div class="checkout-payment">
            <dl class="wallet-summary checkout-total">
              <div class="wallet-total">
                <dt>应付金额</dt>
                <dd>¥ {{ money(payable) }}</dd>
              </div>
            </dl>
            <fieldset
              class="wallet-product-fields wallet-pay-methods"
              :disabled="submitting || inspecting"
            >
              <legend>支付方式</legend>
              <div class="wallet-channels">
                <button
                  v-for="item in paymentMethods"
                  :key="item"
                  :disabled="!channels.includes(item)"
                  :aria-label="
                    channels.includes(item)
                      ? channelLabel(item)
                      : `${channelLabel(item)}（暂不可用）`
                  "
                  :class="{ selected: channel === item }"
                  :aria-pressed="channel === item"
                  @click="channel = item"
                >
                  <img
                    :src="paymentLogos[item]"
                    class="wallet-payment-logo"
                    alt=""
                    width="24"
                    height="24"
                  />
                  <span class="wallet-payment-label">{{
                    channelLabel(item)
                  }}</span>
                  <span class="wallet-radio" aria-hidden="true">{{
                    channel === item ? "●" : "○"
                  }}</span>
                </button>
              </div>
              <p v-if="!loading && !channels.length" class="wallet-empty">
                支付服务暂未开放，请稍后再试。
              </p>
            </fieldset>
            <p v-if="!mockEnabled" id="recharge-permission" class="wallet-alert recharge-permission">
              目前仅测试账号可使用模型生成，请确认使用权限后再充值。
            </p>
            <button
              class="wallet-primary"
              :disabled="!ready"
              :aria-describedby="!mockEnabled ? 'recharge-permission' : undefined"
              @click="createCheckout"
            >
              <span class="checkout-button-label">{{
                submitting
                  ? "正在创建订单…"
                  : mode === "plan_purchase"
                    ? "确认并购买套餐"
                    : "确认并充值"
              }}</span
              ><span class="checkout-button-arrow" aria-hidden="true">→</span>
            </button>
            <p v-if="!mockEnabled && channel === 'alipay'" class="wallet-footnote">
              下单后，请打开支付宝收银台扫码付款。
            </p>
            <p v-else class="wallet-footnote">
              支付完成后，系统会自动核实积分到账情况。
            </p>
          </div></template
        >
        <template v-else
          ><div
            class="wallet-status-icon"
            :class="{ success: settlement?.settlement_status === 'credited' }"
          >
            {{ settlement?.settlement_status === "credited" ? "✓" : "◷" }}
          </div>
          <h2>{{ checkoutState.title }}</h2>
          <p class="wallet-muted">{{ checkoutState.description }}</p>
          <div class="wallet-payment-amount">
            ¥ {{ money(checkout.payment.amount) }}
          </div>
          <p class="wallet-reference">
            {{ settlement?.order_no || checkout.payment.payment_no }}
          </p>
          <template v-if="checkoutState.payable">
            <template v-if="cashierUrl">
              <a
                :href="cashierUrl"
                class="wallet-primary"
                target="_blank"
                rel="noopener noreferrer"
              >打开支付宝收银台<span aria-hidden="true">↗</span></a>
              <p class="wallet-footnote">
                请在新页面使用支付宝扫码付款。本页会自动更新到账状态。
              </p>
            </template>
            <template v-else-if="qr">
              <img
                :src="qr"
                class="wallet-qr"
                :alt="`使用${scanApp}扫码支付`"
              />
              <p class="wallet-muted">
                打开{{ scanApp }}「扫一扫」，扫码完成支付。支付后积分将自动同步。
              </p>
            </template>
            <p v-else class="wallet-muted" role="status">
              正在核实原支付记录。如已付款，请勿重复支付。
            </p>
            <button
              class="wallet-secondary"
              :disabled="checking"
              @click="refreshStatus(true)"
            >
              {{ checking ? "正在核实支付…" : "我已付款，刷新到账状态" }}
            </button></template
          >
          <button
            v-else-if="
              settlement?.settlement_status !== 'credited' &&
              settlement?.settlement_status !== 'refunded'
            "
            class="wallet-secondary"
            :disabled="checking"
            @click="refreshStatus(true)"
          >
            {{ checking ? "正在核实支付…" : "重新核实到账状态" }}
          </button>
          <div
            v-if="checkError || settlement?.sync_error"
            role="alert"
            class="wallet-alert"
          >
            {{ checkError || settlement?.sync_error }}
          </div>
          <template v-if="settlement?.settlement_status === 'credited'"
            ><div class="wallet-credited">
              最新余额
              <strong
                >{{ settlement.balance.toLocaleString("zh-CN") }} 积分</strong
              >
            </div>
            <RouterLink class="wallet-primary" to="/home"
              >返回工作台 →</RouterLink
            ></template
          ><button
            class="wallet-text-button"
            :disabled="submitting || inspecting"
            @click="resetCheckout"
          >
            继续选购
          </button></template
        >
      </aside>
      <footer v-if="!checkout" class="wallet-selection-notes">
        <template v-if="mode === 'point_recharge'">
          <p class="recharge-hint">
            全部到账积分自到账起
            {{ rechargeValidity }} 有效，到期未使用积分自动失效。<template v-if="mockEnabled">享惠套餐充值
            ¥100 获得 12,000 积分（价值 ¥120），有效期 3 个月。积分取整，不足 1
            积分舍去。</template>
          </p>
          <p
            v-if="!validAmount"
            id="recharge-amount-error"
            class="wallet-field-error"
          >
            请输入 0.01 至 999,999.99 元，最多保留两位小数。
          </p>
        </template>
        <template v-else>
          <div v-if="plans.length" class="membership-details">
            <span aria-hidden="true">i</span>
            <p>
              套餐价格、积分发放周期与有效期以当前套餐配置及订单为准；续费权益在新周期开始时生效。
            </p>
          </div>
          <p class="wallet-muted membership-storage-note">
            免费用户享 5GB 存储；基础会员 10GB、高级会员 20GB、团队版
            30GB。会员到期后恢复 5GB，已有文件保留，超额时需升级或清理文件。
          </p>
        </template>
      </footer>
    </div>
    <section v-if="section === 'orders'" class="wallet-card wallet-history">
      <header>
        <div>
          <h2>支付订单</h2>
          <p class="wallet-muted">查看支付记录，逐笔核实到账状态</p>
        </div>
        <button
          class="wallet-text-button"
          :disabled="ordersLoading"
          @click="loadOrders"
        >
          {{ ordersLoading ? "加载中…" : "刷新记录 ↻" }}
        </button>
      </header>
      <p v-if="ordersError" class="wallet-alert" role="alert">
        {{ ordersError }}
        <button :disabled="ordersLoading" @click="loadOrders">重试</button>
      </p>
      <div class="wallet-table-scroll" :aria-busy="ordersLoading">
        <table v-if="orders.length">
          <thead>
            <tr>
              <th>订单 / 商品</th>
              <th>支付金额</th>
              <th>订单积分</th>
              <th>状态</th>
              <th>支付记录</th>
              <th>时间</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="order in orders" :key="order.order_no">
              <td data-label="订单 / 商品">
                <strong>{{ order.subject }}</strong
                ><small>{{ order.order_no }}</small>
              </td>
              <td data-label="支付金额">¥ {{ money(order.amount) }}</td>
              <td data-label="订单积分">
                {{ order.grant_points.toLocaleString("zh-CN") }}
              </td>
              <td data-label="状态">
                <span
                  class="wallet-badge"
                  :class="{ paid: order.status === 'paid' }"
                  >{{ statusLabel(order.status) }}</span
                >
              </td>
              <td data-label="支付记录">
                <div
                  v-for="payment in order.payments"
                  :key="payment.payment_no"
                >
                  <button
                    class="wallet-text-button"
                    :disabled="inspecting || submitting"
                    @click="viewOrder(order, payment.payment_no)"
                  >
                    {{ channelLabel(payment.channel) }} · 查看到账
                  </button>
                  <small>{{
                    payment.third_party_trade_no || payment.payment_no
                  }}</small>
                </div>
                <span v-if="!order.payments?.length">尚未发起支付</span>
              </td>
              <td data-label="时间">{{ dateLabel(order.created_at) }}</td>
              <td data-label="">
                <button
                  class="wallet-text-button"
                  :disabled="
                    inspecting || submitting || !order.payments?.length
                  "
                  @click="viewOrder(order)"
                >
                  {{ inspecting ? "查询中…" : "查看到账" }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else class="wallet-empty">
          {{
            ordersLoading
              ? "正在加载充值记录…"
              : ordersError
                ? "记录暂时不可用，请重试。"
                : "还没有充值记录，你的第一笔充值会显示在这里。"
          }}
        </p>
      </div>
      <footer class="points-pagination">
        <span
          >共 {{ ordersTotal }} 条 · 第 {{ ordersPage }} /
          {{ Math.max(1, Math.ceil(ordersTotal / 10)) }} 页</span
        >
        <div>
          <button
            :disabled="ordersLoading || ordersPage <= 1"
            @click="changeOrdersPage(-1)"
          >
            上一页</button
          ><button
            :disabled="ordersLoading || ordersPage * 10 >= ordersTotal"
            @click="changeOrdersPage(1)"
          >
            下一页
          </button>
        </div>
      </footer>
    </section>
  </main>
</template>
<script setup lang="ts">
import { useHomeTheme } from "@/shared/lib/use-home-theme";
const theme = useHomeTheme();
import { mockEnabled } from "@/shared/config/runtime";
import { paymentsEnabled } from "@hidata/frontend-sdk/environment";
import { computed, nextTick, ref, watch } from "vue";
import {
  planIntroduction,
  planMonths,
  planTitle,
  planTag,
  planTotalPoints,
  planBenefits,
  periodLabel,
  planDiscount,
} from "@/entities/payment/membership-presentation";
import { RouterLink, useRoute, useRouter } from "vue-router";
import alipayLogo from "@/shared/assets/payment/alipay.svg";
import wechatPayLogo from "@/shared/assets/payment/wechatpay.svg";
const paymentMethods = ["alipay", "wechat_pay"] as const;
const paymentLogos = { alipay: alipayLogo, wechat_pay: wechatPayLogo };

import PointsOverview from "./ui/PointsOverview.vue";
import PointsActivity from "./ui/PointsActivity.vue";
const route = useRoute(),
  router = useRouter();
const sections = [
  ...(paymentsEnabled ? [{ key: "recharge", label: mockEnabled ? "会员与充值" : "积分充值" }] : []),
  { key: "consumption", label: "消耗明细" },
  { key: "transactions", label: "积分流水" },
  ...(paymentsEnabled ? [{ key: "orders", label: "支付订单" }] : []),
];
const section = computed(() =>
  sections.some((item) => item.key === route.query.tab)
    ? String(route.query.tab)
    : paymentsEnabled ? "recharge" : "consumption",
);
import { usePaymentPage } from "./payment-page";
import { channelLabel, money, dateLabel } from "@/entities/payment/payment-api";
const {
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
  cashierUrl,
  validAmount,
  total,
  points,
  ready,
  load,
  startCheckout,
  refreshStatus,
  checkOrder,
  newCheckout,
} = usePaymentPage();
const scanApp = computed(() => checkout.value?.payment.channel === "wechat_pay" ? "微信" : "支付宝");
const planPeriod = ref(1);
const selectedDiscount = computed(() =>
  mode.value === "plan_purchase" && selectedPlan.value
    ? planDiscount(selectedPlan.value, plans.value)
    : null,
);
function periodSavings(period: number) {
  return Math.max(
    0,
    ...plans.value
      .filter((plan) => planMonths(plan) === period && plan.currency === "CNY")
      .map((plan) => planDiscount(plan, plans.value)?.saving || 0),
  );
}

const periods = computed(() =>
  [...new Set(plans.value.map(planMonths))].sort((a, b) => a - b),
);
const visiblePlans = computed(() =>
  plans.value.filter((plan) => planMonths(plan) === planPeriod.value),
);
watch(selectedPlan, (plan) => {
  if (plan) planPeriod.value = planMonths(plan);
});
let appliedPaymentSelection = "";
watch(
  [() => route.query.plan, () => route.query.mode, plans],
  () => {
    if (!mockEnabled || checkout.value) return;
    const selectionKey = JSON.stringify([
      route.query.plan || "",
      route.query.mode || "",
    ]);
    if (selectionKey === appliedPaymentSelection) return;
    const requestedPlan =
      typeof route.query.plan === "string"
        ? plans.value.find((plan) => plan.code === route.query.plan)
        : undefined;
    if (requestedPlan) {
      selectedPlanCode.value = requestedPlan.code;
      mode.value = "plan_purchase";
      appliedPaymentSelection = selectionKey;
    } else if (route.query.mode === "plan_purchase") {
      mode.value = "plan_purchase";
      appliedPaymentSelection = selectionKey;
    } else if (route.query.mode === "point_recharge") {
      mode.value = "point_recharge";
      appliedPaymentSelection = selectionKey;
    } else if (!route.query.plan && !route.query.mode) {
      appliedPaymentSelection = selectionKey;
    }
  },
  { immediate: true },
);

function selectPeriod(months: number) {
  const tier = selectedPlan.value?.features?.membership_tier;
  planPeriod.value = months;
  const matching =
    visiblePlans.value.find(
      (plan) => tier && plan.features?.membership_tier === tier,
    ) || visiblePlans.value[0];
  selectedPlanCode.value = matching?.code || "";
}
async function viewOrder(
  order: Parameters<typeof checkOrder>[0],
  paymentNo?: string,
) {
  if (!(await checkOrder(order, paymentNo))) return;
  await router.push("/payment?tab=recharge");
  await nextTick();
  scrollToCheckout();
}
function scrollToCheckout() {
  document
    .getElementById("checkout-status")
    ?.scrollIntoView({ behavior: "smooth", block: "center" });
}
async function createCheckout() {
  await startCheckout();
  await nextTick();
  if (checkout.value) scrollToCheckout();
}
async function resetCheckout() {
  newCheckout();
  await nextTick();
  document
    .querySelector(".wallet-products")
    ?.scrollIntoView({ behavior: "smooth", block: "start" });
}
const statusLabel = (status: string) =>
  ({
    pending: "待支付",
    paid: "已支付",
    expired: "已过期",
    cancelled: "已取消",
    refunded: "已退款",
  })[status] || status;
</script>
<style src="./payment-page.css"></style>
<style src="./payment-theme.css"></style>

<style scoped>
.wallet-checkout .recharge-permission {
  border-inline-start: 3px solid var(--wallet-highlight);
  margin: 0 0 14px;
  padding: 10px 12px;
  text-align: left;
}
.wallet-coupon { display: grid; gap: 8px; margin: 14px 0; }
.wallet-coupon select { max-width: 100%; padding: 8px; color: inherit; background: var(--wallet-bg, Canvas); border: 1px solid var(--wallet-border, #aaa); border-radius: 8px; }
</style>
