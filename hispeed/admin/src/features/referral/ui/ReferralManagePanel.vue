<template>
  <div class="admin-panel referral-panel">
    <h2>公司推广链接与二维码</h2>
    <p>
      邀请码为 2 位英文 + 3 位数字。新用户填写邀请码或通过链接注册后归入公司类别。会员套餐沿用首次付款规则，积分充值按实付金额的 5% 逐笔记录；金额进入待结算台账，不自动向渠道商发放。
    </p>
    <p v-if="error" class="admin-form-error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <form class="admin-form-grid" @submit.prevent="saveCompany">
      <div class="admin-field">
        <label for="ref-company">公司名称 / 用户类别</label
        ><input
          id="ref-company"
          v-model.trim="form.company_name"
          required
          maxlength="100"
        />
      </div>
      <div v-if="!editing" class="admin-field">
        <label for="ref-account">学校 / 企业专属账号</label>
        <input id="ref-account" v-model.trim="form.account" required minlength="4" maxlength="64" pattern="[A-Za-z0-9_.@-]+" autocomplete="off" placeholder="由管理员填写登录账号" />
        <small>4–64 位字母、数字或 _ . @ -，不能使用已有账号。密码由系统随机生成，创建成功后仅显示一次。</small>
      </div>
      <div v-else class="admin-field">
        <label for="ref-recipient">渠道收款归属用户 ID</label
        ><input
          id="ref-recipient"
          v-model.number="form.recipient_user_id"
          type="number"
          min="1"
          step="1"
          required
        /><small>填写服务商已有账户 ID，用户付款分成记在该账户名下。</small>
      </div>
      <div class="admin-field admin-field--full">
        <label for="ref-landing">用户端登录页地址</label
        ><input
          id="ref-landing"
          v-model.trim="form.landing_url"
          type="url"
          required
          placeholder="https://你的用户端域名/login"
        /><small>请使用用户可访问的用户端地址，不能填写管理后台地址。</small>
      </div>
      <div class="admin-field">
        <label
          ><input v-model="form.enabled" type="checkbox" /> 启用推广链接</label
        >
      </div>
      <div class="ref-actions">
        <button class="primary-btn" :disabled="busy">
          {{ editing ? "保存公司修改" : "创建公司并生成链接" }}</button
        ><button
          v-if="editing"
          type="button"
          class="ghost-btn"
          :disabled="busy"
          @click="resetForm"
        >
          取消编辑
        </button>
      </div>
    </form>
    <div v-if="newCredentials" class="ref-promotion credential-card">
      <h3>专属账号已创建（请立即保存）</h3>
      <p>账号：<strong>{{ newCredentials.account }}</strong></p>
      <p>初始密码：<strong>{{ newCredentials.temporary_password }}</strong></p>
      <small>关闭或刷新页面后不会再次显示初始密码。</small>
    </div>
    <div class="ref-table">
      <table class="admin-table">
        <thead>
          <tr>
            <th>公司类别</th>
            <th>邀请码</th>
            <th>归属账户</th>
            <th>用户数</th>
            <th>状态</th>
            <th>推广素材</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="company in companies" :key="company.code">
            <td>{{ company.company_name }}</td>
            <td><code>{{ company.invite_code || company.code }}</code><br /><button class="ghost-btn" :disabled="busy" @click="copyCode(company)">复制邀请码</button></td>
            <td>{{ company.account || `#${company.recipient_user_id}` }}</td>
            <td>{{ company.user_count }}</td>
            <td>{{ company.enabled ? "启用" : "停用" }}</td>
            <td class="ref-actions">
              <button
                class="ghost-btn"
                :disabled="busy"
                @click="showPromotion(company)"
              >
                链接与二维码</button
              ><button
                class="ghost-btn"
                :disabled="busy"
                @click="edit(company)"
              >
                编辑</button
              ><button
                class="ghost-btn"
                :disabled="busy"
                @click="
                  resetTarget = company;
                  newPassword = '';
                "
              >
                重置渠道密码
              </button>
            </td>
          </tr>
          <tr v-if="!companies.length">
            <td colspan="6">尚未创建推广公司</td>
          </tr>
        </tbody>
      </table>
    </div>
    <form
      v-if="resetTarget"
      class="admin-form-grid"
      @submit.prevent="resetPassword"
    >
      <h3>重置 {{ resetTarget.company_name }} 的渠道密码</h3>
      <div class="admin-field">
        <label for="channel-reset-password">新密码</label
        ><input
          id="channel-reset-password"
          v-model="newPassword"
          type="password"
          required
          minlength="12"
          maxlength="128"
          autocomplete="new-password"
        /><small
          >至少12位，包含大小写字母、数字与符号；启用持久会话后将退出该账号全部设备。</small
        >
      </div>
      <div class="ref-actions">
        <button class="primary-btn" :disabled="busy">确认重置密码</button
        ><button
          type="button"
          class="ghost-btn"
          @click="
            resetTarget = undefined;
            newPassword = '';
          "
        >
          取消
        </button>
      </div>
    </form>
    <div v-if="selected" class="ref-promotion">
      <div>
        <h3>{{ selected.company_name }} · 专属推广</h3>
        <label for="promotion-code">邀请码</label>
        <input id="promotion-code" :value="selected.invite_code || selected.code" readonly />
        <button class="ghost-btn" :disabled="busy" @click="copyCode(selected)">复制邀请码</button>
        <label for="promotion-url">推广链接</label
        ><input id="promotion-url" :value="selected.promotion_url" readonly />
        <div class="ref-actions">
          <button class="ghost-btn" @click="copyLink">复制链接</button
          ><a
            v-if="qrImage"
            :href="qrImage"
            :download="`${selected.company_name}-推广二维码.png`"
            class="ghost-btn"
            >下载二维码</a
          >
        </div>
        <p>
          扫码进入该公司的注册页面。停用后新注册无法绑定，历史订单和归属仍保留。
        </p>
      </div>
      <img
        v-if="qrImage"
        :src="qrImage"
        :alt="`${selected.company_name}推广二维码`"
        width="220"
        height="220"
      />
    </div>
  </div>
  <div class="admin-panel referral-panel">
    <h2>会员套餐首次付款分成比例</h2>
    <p>
      以下比例用于会员套餐；积分充值固定按实付金额的 5% 记录，不受这些比例或会员等级影响。
    </p>
    <form v-if="policy" @submit.prevent="saveRates">
      <div class="admin-form-grid">
        <div v-for="(label, key) in rateLabels" :key="key" class="admin-field">
          <label :for="`rate-${key}`">{{ label }}（%）</label
          ><input
            :id="`rate-${key}`"
            v-model="policy.rates[key]"
            type="number"
            min="0"
            max="100"
            step="0.01"
            required
          />
        </div>
      </div>
      <button class="primary-btn" :disabled="busy">保存分成比例</button>
    </form>
    <p>
      修改对新会员套餐订单生效，历史订单保留原比例；积分充值仍按每笔订单记录。
    </p>
  </div>
  <div class="admin-panel referral-panel">
    <h2>渠道待结算台账</h2>
    <form class="ref-actions" @submit.prevent="searchLedger">
      <label>付款月份 <input v-model="month" type="month" required /></label
      ><label
        >公司
        <select v-model="companyCode">
          <option value="">全部公司</option>
          <option
            v-for="company in companies"
            :key="company.code"
            :value="company.code"
          >
            {{ company.company_name }}
          </option>
        </select></label
      ><button class="ghost-btn" :disabled="busy">查询分成</button>
    </form>
    <div class="ref-totals">
      <span
        >待结算 <strong>¥{{ ledger.pending_amount }}</strong></span
      ><span
        >退款已取消 <strong>¥{{ ledger.cancelled_amount }}</strong></span
      ><span>共 {{ ledger.total }} 条</span>
    </div>
    <div class="ref-table">
      <table class="admin-table">
        <thead>
          <tr>
            <th>公司 / 收款归属</th>
            <th>付款用户 / 订单</th>
            <th>实付</th>
            <th>比例</th>
            <th>分成金额</th>
            <th>状态</th>
            <th>付款时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="entry in ledger.items" :key="entry.order_no">
            <td>{{ entry.company_name }} / #{{ entry.recipient_user_id }}</td>
            <td>
              {{ entry.account }}<br /><small
                >{{ entry.order_no }} ·
                {{
                  entry.order_type === "plan_purchase" ? "购买会员" : "积分充值"
                }}</small
              >
            </td>
            <td>¥{{ entry.base_amount }}</td>
            <td>{{ entry.rate_percent }}%</td>
            <td>¥{{ entry.amount }}</td>
            <td>{{ entry.status === "pending" ? "待结算" : "退款已取消" }}</td>
            <td>
              {{
                new Date(entry.paid_at).toLocaleString("zh-CN", {
                  timeZone: "Asia/Shanghai",
                })
              }}
            </td>
          </tr>
          <tr v-if="!ledger.items.length">
            <td colspan="7">该月份暂无符合条件的分成记录</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="ref-actions">
      <button
        class="ghost-btn"
        :disabled="busy || offset === 0"
        @click="changePage(-30)"
      >
        上一页</button
      ><button
        class="ghost-btn"
        :disabled="busy || offset + 30 >= ledger.total"
        @click="changePage(30)"
      >
        下一页
      </button>
    </div>
    <p>
      这里仅记录应结算金额，未向渠道商转账。退款取消对应待结算记录；会员套餐首次资格不会恢复。
    </p>
  </div>
</template>
<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import QRCode from "qrcode";
import {
  fetchReferralCompanies,
  provisionChannelAccount,
  resetChannelPassword,
  saveReferralCompany,
  fetchCommissionPolicy,
  saveCommissionPolicy,
  fetchCommissions,
  type ReferralCompany,
  type CommissionPolicy,
  type CommissionPage,
} from "../api/referral-api";
const resetTarget = ref<ReferralCompany>(),
  newPassword = ref("");
const newCredentials = ref<{ account: string; temporary_password: string }>();
const emit = defineEmits<{ changed: [] }>();
const companies = ref<ReferralCompany[]>([]),
  editing = ref<ReferralCompany>(),
  selected = ref<ReferralCompany>(),
  qrImage = ref("");
const policy = ref<CommissionPolicy>(),
  busy = ref(false),
  error = ref(""),
  notice = ref("");
const landing = new URL(
  "/login",
  String(import.meta.env.VITE_MAIN_APP_ORIGIN || window.location.origin),
);
if (
  !import.meta.env.VITE_MAIN_APP_ORIGIN &&
  ["127.0.0.1", "localhost"].includes(landing.hostname)
)
  landing.port =
    import.meta.env.VITE_APP_ENV === "development" ||
    import.meta.env.MODE === "development"
      ? "5273"
      : "5173";
const form = reactive({
  account: "",
  company_name: "",
  recipient_user_id: 0,
  landing_url: landing.href,
  enabled: true,
});
const rateLabels: Record<string, string> = {
  "basic-monthly": "基础月付",
  "basic-quarterly": "基础季付",
  "basic-yearly": "基础年付",
  "advanced-monthly": "高级月付",
  "advanced-quarterly": "高级季付",
  "advanced-yearly": "高级年付",
};
const month = ref(
    new Date()
      .toLocaleDateString("sv-SE", { timeZone: "Asia/Shanghai" })
      .slice(0, 7),
  ),
  companyCode = ref(""),
  offset = ref(0);
const ledger = ref<CommissionPage>({
  items: [],
  total: 0,
  pending_amount: "0.00",
  cancelled_amount: "0.00",
});
async function run(action: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    await action();
  } catch (e) {
    error.value = e instanceof Error ? e.message : "操作失败";
  } finally {
    busy.value = false;
  }
}
function resetForm() {
  editing.value = undefined;
  Object.assign(form, {
    account: "",
    company_name: "",
    recipient_user_id: 0,
    landing_url: landing.href,
    enabled: true,
  });
}
function edit(company: ReferralCompany) {
  editing.value = company;
  Object.assign(form, {
    company_name: company.company_name,
    recipient_user_id: company.recipient_user_id,
    landing_url: company.landing_url,
    enabled: company.enabled,
  });
}
async function renderPromotion(company: ReferralCompany) {
  const image = await QRCode.toDataURL(company.promotion_url, {
    width: 440,
    margin: 2,
    errorCorrectionLevel: "M",
  });
  selected.value = company;
  qrImage.value = image;
}
async function showPromotion(company: ReferralCompany) {
  await run(() => renderPromotion(company));
}
async function copyLink() {
  await run(async () => {
    if (!selected.value) return;
    await navigator.clipboard.writeText(selected.value.promotion_url);
    notice.value = "推广链接已复制";
  });
}
async function copyCode(company: ReferralCompany) {
  await run(async () => {
    await navigator.clipboard.writeText(company.invite_code || company.code);
    notice.value = "邀请码已复制";
  });
}
async function saveCompany() {
  await run(async () => {
    newCredentials.value = undefined;
    let company: ReferralCompany;
    company = !editing.value
      ? await provisionChannelAccount({
          account: form.account,
          company_name: form.company_name,
          landing_url: form.landing_url,
          enabled: form.enabled,
        })
      : await saveReferralCompany(form, editing.value);
    if (!editing.value && company.channel_credentials) newCredentials.value = company.channel_credentials;
    companies.value = (await fetchReferralCompanies()).items;
    await renderPromotion(company);
    resetForm();
    notice.value = "推广公司已保存，可复制邀请码、链接或下载二维码";
    emit("changed");
  });
}
async function resetPassword() {
  if (!resetTarget.value || !window.confirm("确定重置此渠道账号密码？")) return;
  await run(async () => {
    try {
      await resetChannelPassword(resetTarget.value!.code, newPassword.value);
      resetTarget.value = undefined;
      notice.value = "渠道密码已重置，请安全交付给使用者";
    } finally {
      newPassword.value = "";
    }
  });
}
async function saveRates() {
  await run(async () => {
    if (policy.value) policy.value = await saveCommissionPolicy(policy.value);
    notice.value = "新分成比例已生效";
  });
}
async function loadLedger() {
  ledger.value = await fetchCommissions(
    month.value,
    companyCode.value,
    offset.value,
  );
}
async function searchLedger() {
  await run(async () => {
    offset.value = 0;
    await loadLedger();
  });
}
async function changePage(change: number) {
  await run(async () => {
    offset.value += change;
    await loadLedger();
  });
}
onMounted(() =>
  run(async () => {
    companies.value = (await fetchReferralCompanies()).items;
    policy.value = await fetchCommissionPolicy();
    await loadLedger();
  }),
);
</script>
<style scoped>
.referral-panel {
  padding: 24px;
  margin-bottom: 22px;
}
.referral-panel h2 {
  font-size: 18px;
  margin: 0 0 16px;
}
.referral-panel p,
.referral-panel small {
  color: #8b98aa;
  line-height: 1.7;
}
.ref-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  margin: 14px 0;
}
.referral-panel input:not([type="checkbox"]),
.referral-panel select {
  padding: 9px 10px;
  border: 1px solid #34383e;
  border-radius: 8px;
  background: #15171a;
  color: inherit;
  max-width: 100%;
  box-sizing: border-box;
}
.admin-field input:not([type="checkbox"]) {
  width: 100%;
  min-height: 38px;
}
.ref-table {
  overflow: auto;
  margin-top: 16px;
}
.ref-promotion {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: 24px;
  padding: 20px;
  margin-top: 18px;
  border: 1px solid #34383e;
  border-radius: 12px;
}
.ref-promotion input {
  width: 100%;
  margin: 8px 0;
}
.ref-promotion img {
  border-radius: 8px;
  background: white;
}
.ref-totals {
  display: flex;
  flex-wrap: wrap;
  gap: 24px;
  margin: 20px 0;
}
.ref-totals strong {
  color: #70b5ff;
  margin-left: 8px;
}
@media (max-width: 700px) {
  .ref-promotion {
    grid-template-columns: 1fr;
  }
  .referral-panel {
    padding: 16px;
  }
}
</style>
