<template>
  <main class="login">
    <section class="panel" aria-labelledby="login-heading">
      <h1 id="login-heading">
        {{ registering ? `创建 ${brand} 账号` : "登录模型控制台" }}
      </h1>
      <p v-if="shared" class="subtitle">
        使用主站账号，共享积分余额和消费记录。
      </p>
      <p v-else class="subtitle">
        HiSpeed 独立计费。主站用户请重新注册，积分余额和 API Key 不通用。
      </p>
      <div
        v-if="!registering && (shared || smsEnabled)"
        class="modes"
        role="group"
        aria-label="登录方式"
      >
        <button
          type="button"
          :aria-pressed="mode === 'login'"
          :disabled="busy"
          @click="switchMode('login')"
        >
          {{ emailEnabled ? "邮箱或账号登录" : "账号登录" }}
        </button>
        <button
          type="button"
          :aria-pressed="mode === 'phone'"
          :disabled="busy"
          @click="switchMode('phone')"
        >
          短信登录
        </button>
      </div>
      <div
        v-if="registering && emailEnabled && smsEnabled"
        class="modes"
        role="group"
        aria-label="注册方式"
      >
        <button
          type="button"
          :aria-pressed="registerByEmail"
          :disabled="busy"
          @click="chooseEmail(true)"
        >
          邮箱注册
        </button>
        <button
          type="button"
          :aria-pressed="!registerByEmail"
          :disabled="busy"
          @click="chooseEmail(false)"
        >
          手机号注册
        </button>
      </div>
      <p v-if="registering && checking" role="status">正在获取注册方式…</p>
      <form v-else @submit.prevent="submit">
        <label v-if="registerByEmail"
          >邮箱
          <input
            v-model.trim="email"
            type="email"
            autocomplete="email"
            autocapitalize="none"
            maxlength="100"
            placeholder="请输入邮箱，注册后用它登录"
            required
            :disabled="busy"
            @input="clearCode"
          />
        </label>
        <label v-else-if="mode !== 'phone'"
          >{{ accountLabel }}
          <input
            v-model.trim="account"
            autocomplete="username"
            autocapitalize="none"
            required
            :disabled="busy"
            :placeholder="
              registering
                ? '以字母开头，3 至 50 位'
                : `请输入 ${brand} ${accountLabel}`
            "
          />
        </label>
        <label v-if="requiresSms"
          >手机号
          <input
            v-model.trim="phone"
            autocomplete="tel-national"
            type="tel"
            inputmode="numeric"
            maxlength="11"
            placeholder="请输入 11 位手机号"
            required
            :disabled="busy"
            @input="clearCode"
          />
        </label>
        <template v-if="requiresSms || registerByEmail">
          <div class="code">
            <label :for="codeId">{{
              registerByEmail ? "邮箱验证码" : "短信验证码"
            }}</label>
            <div>
              <input
                :id="codeId"
                ref="codeInput"
                v-model.trim="code"
                autocomplete="one-time-code"
                inputmode="numeric"
                maxlength="6"
                placeholder="6 位验证码"
                required
                :disabled="busy"
              />
              <button
                type="button"
                :disabled="
                  busy || (requiresSms && !smsEnabled) || remaining > 0
                "
                @click="registerByEmail ? sendEmailCode() : openChallenge()"
              >
                {{ remaining ? remaining + " 秒后重发" : "获取验证码" }}
              </button>
            </div>
          </div>
          <p v-if="requiresSms && !smsEnabled" role="status">
            {{
              checking
                ? "正在确认短信服务状态…"
                : registering
                  ? "注册服务暂不可用，请稍后重试。"
                  : "短信服务暂不可用，请使用账号登录。"
            }}
            <button
              v-if="!checking"
              type="button"
              class="link"
              @click="checkConfig"
            >
              重试
            </button>
          </p>
          <p v-else-if="mode === 'phone'">
            未注册的手机号验证成功后将自动创建 {{ brand }} 账号。
          </p>
          <p v-if="notice" role="status">{{ notice }}</p>
        </template>
        <template v-if="mode !== 'phone'">
          <label
            >密码
            <input
              v-model="password"
              :autocomplete="registering ? 'new-password' : 'current-password'"
              type="password"
              :placeholder="registering ? '设置 6 至 128 位密码' : '请输入密码'"
              required
              :disabled="busy"
            />
          </label>
          <label v-if="registering"
            >确认密码
            <input
              v-model="confirmation"
              autocomplete="new-password"
              type="password"
              placeholder="请再次输入密码"
              required
              :disabled="busy"
            />
          </label>
        </template>
        <div v-if="requiresConsent" class="consent">
          <input id="agree" v-model="agreed" :disabled="busy" type="checkbox" />
          <div>
            <label for="agree">我已阅读并同意</label>
            <a
              href="/legal/terms.html"
              target="_blank"
              rel="noopener noreferrer"
              >《用户协议》</a
            >和<a
              href="/legal/privacy.html"
              target="_blank"
              rel="noopener noreferrer"
              >《隐私政策》</a
            >
          </div>
        </div>
        <p v-if="error" role="alert">{{ error }}</p>
        <button
          type="submit"
          class="primary"
          :disabled="busy || (requiresSms && !smsEnabled)"
        >
          {{ busy ? "处理中…" : registering ? "注册并登录" : "登录" }}
        </button>
      </form>
      <p class="other">
        {{ registering ? `已有 ${brand} 账号？` : `还没有 ${brand} 账号？` }}
        <button
          type="button"
          class="link"
          :disabled="busy"
          @click="switchMode(registering ? 'login' : 'register')"
        >
          {{ registering ? "立即登录" : "注册账号" }}
        </button>
      </p>
    </section>
    <dialog
      ref="dialog"
      aria-labelledby="safety-title"
      @close="resetChallenge"
      @cancel="busy && $event.preventDefault()"
    >
      <form @submit.prevent="sendCode">
        <h2 id="safety-title">安全验证</h2>
        <p v-if="loadingChallenge" role="status">正在加载验证题…</p>
        <label v-else-if="challenge"
          >请输入 {{ challenge.left }} {{ challenge.operator }}
          {{ challenge.right }} 的计算结果
          <input
            ref="answerInput"
            v-model.trim="answer"
            inputmode="numeric"
            autocomplete="off"
            maxlength="2"
            required
            :disabled="busy"
          />
        </label>
        <p v-if="challengeError" role="alert">{{ challengeError }}</p>
        <button type="submit" class="primary" :disabled="!challenge || busy">
          {{ busy ? "正在发送…" : "验证并发送" }}
        </button>
        <div class="actions">
          <button type="button" :disabled="busy" @click="dialog?.close()">
            取消
          </button>
          <button
            type="button"
            class="link"
            :disabled="busy || loadingChallenge"
            @click="loadChallenge"
          >
            换一题
          </button>
        </div>
      </form>
    </dialog>
  </main>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, nextTick, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { fetchCurrentUser } from "@/shared/api/auth";
import { managementDestination } from "@/shared/config/admin";
import {
  hiDataAuth,
  loginDestination,
  registrationOptions,
  type Challenge,
  type Mode,
} from "./hidata-login";

const route = useRoute();
const router = useRouter();
const shared = import.meta.env.VITE_HISPEED_HIDATA_AUTH === "true";
const brand = shared ? "主站" : "HiSpeed";
const mode = ref<Mode>(route.query.mode === "register" ? "register" : "login");
const registering = computed(() => mode.value === "register");
const account = ref(""),
  email = ref(""),
  password = ref(""),
  confirmation = ref("");
const phone = ref(""),
  code = ref(""),
  agreed = ref(false);
const busy = ref(false),
  checking = ref(true),
  smsEnabled = ref(false),
  emailEnabled = ref(false),
  preferEmail = ref(true),
  accountRegistration = ref(false);
const registerByEmail = computed(
  () => registering.value && emailEnabled.value && preferEmail.value,
);
const accountLabel = computed(() => {
  if (registering.value) return "账号";
  if (emailEnabled.value)
    return smsEnabled.value ? "邮箱、账号或手机号" : "邮箱或账号";
  return smsEnabled.value ? "账号或手机号" : "账号";
});
const codeId = computed(() =>
  registerByEmail.value ? "email-code" : "sms-code",
);
const requiresSms = computed(
  () =>
    mode.value === "phone" ||
    (registering.value && !registerByEmail.value && !accountRegistration.value),
);
const requiresConsent = computed(() => shared || mode.value !== "login");
const error = ref(
  route.query.reason === "expired" ? "登录已过期，请重新登录。" : "",
);
const notice = ref("");
const dialog = ref<HTMLDialogElement>();
const codeInput = ref<HTMLInputElement>(),
  answerInput = ref<HTMLInputElement>();
const challenge = ref<Challenge>(),
  answer = ref(""),
  challengeError = ref("");
const loadingChallenge = ref(false);
const deadlines = { email: 0, sms: 0 };
const cooldown = ref({ email: 0, sms: 0 });
const remaining = computed(() =>
  registerByEmail.value ? cooldown.value.email : cooldown.value.sms,
);
let version = 0,
  expires = 0,
  timer: number | undefined,
  disposed = false;

function switchMode(next: Mode) {
  if (busy.value || next === mode.value) return;
  clearFields();
  preferEmail.value = true;
  mode.value = next;
}

function clearCode() {
  code.value = error.value = notice.value = "";
}

function clearFields() {
  account.value =
    email.value =
    password.value =
    confirmation.value =
    phone.value =
      "";
  clearCode();
}

function chooseEmail(useEmail: boolean) {
  if (busy.value || useEmail === preferEmail.value) return;
  clearFields();
  preferEmail.value = useEmail;
}

async function checkConfig() {
  checking.value = true;
  accountRegistration.value = false;
  emailEnabled.value = false;
  try {
    const options = registrationOptions(await hiDataAuth.config(), shared);
    smsEnabled.value = options.sms;
    emailEnabled.value = options.email;
    accountRegistration.value = options.passwordOnly;
  } catch {
    smsEnabled.value = false;
  } finally {
    checking.value = false;
  }
}
onMounted(checkConfig);
onBeforeUnmount(() => {
  disposed = true;
  version++;
  window.clearInterval(timer);
});

function startCountdown(seconds: number) {
  const channel = registerByEmail.value ? "email" : "sms";
  deadlines[channel] = Date.now() + seconds * 1000;
  window.clearInterval(timer);
  cooldown.value[channel] = seconds;
  timer = window.setInterval(() => {
    for (const key of ["email", "sms"] as const)
      cooldown.value[key] = Math.max(
        0,
        Math.ceil((deadlines[key] - Date.now()) / 1000),
      );
    if (!cooldown.value.email && !cooldown.value.sms)
      window.clearInterval(timer);
  }, 1000);
}

function validForm() {
  error.value = "";
  if (requiresConsent.value && !agreed.value)
    error.value = "请先阅读并同意用户协议和隐私政策";
  else if (
    registerByEmail.value &&
    (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.value) ||
      email.value.length > 100)
  )
    error.value = "请输入有效的邮箱地址";
  else if (
    requiresSms.value &&
    (!smsEnabled.value || !/^1[3-9]\d{9}$/.test(phone.value))
  )
    error.value = "请输入正确的 11 位手机号";
  return !error.value;
}

function resetChallenge() {
  version++;
  challenge.value = undefined;
  loadingChallenge.value = false;
  answer.value = challengeError.value = "";
}

function smsRequest() {
  return {
    phone: phone.value,
    purpose: registering.value ? "register" : "login",
    agreed_to_terms: true,
  } as const;
}

function emailRequest() {
  return {
    email: email.value.trim().toLowerCase(),
    agreed_to_terms: true,
  } as const;
}

async function sendEmailCode() {
  if (!registerByEmail.value || busy.value || remaining.value || !validForm())
    return;
  busy.value = true;
  clearCode();
  try {
    const sent = await hiDataAuth.sendEmail(emailRequest());
    if (disposed) return;
    startCountdown(sent.retry_after || 60);
    notice.value = `验证码已发送至邮箱，${Math.ceil(sent.expires_in / 60)} 分钟内有效。请同时检查垃圾邮件。`;
  } catch (e) {
    if (disposed) return;
    const { status, retryAfter } = e as {
      status?: number;
      retryAfter?: number;
    };
    if (retryAfter || !status || status === 429)
      startCountdown(retryAfter || 60);
    error.value = e instanceof Error ? e.message : "邮件发送失败，请稍后重试";
  } finally {
    busy.value = false;
    await nextTick();
    if (notice.value) codeInput.value?.focus();
  }
}

function openChallenge() {
  if (busy.value || remaining.value || !validForm()) return;
  notice.value = "";
  dialog.value?.showModal();
  void loadChallenge();
}

async function loadChallenge() {
  if (loadingChallenge.value || busy.value) return;
  resetChallenge();
  const requestId = version;
  loadingChallenge.value = true;
  try {
    const result = await hiDataAuth.challenge(smsRequest());
    if (requestId !== version) return;
    challenge.value = result;
    expires = Date.now() + result.expires_in * 1000;
  } catch (e) {
    if (requestId === version)
      challengeError.value = e instanceof Error ? e.message : "验证题加载失败";
  } finally {
    if (requestId === version) {
      loadingChallenge.value = false;
      await nextTick();
      answerInput.value?.focus();
    }
  }
}

async function sendCode() {
  if (busy.value || remaining.value || !challenge.value) return;
  if (Date.now() >= expires) {
    challenge.value = undefined;
    challengeError.value = "验证题已过期，请换一题";
    return;
  }
  if (!/^\d{1,2}$/.test(answer.value)) {
    challengeError.value = "请输入数字";
    return;
  }
  busy.value = true;
  challengeError.value = "";
  try {
    const sent = await hiDataAuth.send({
      ...smsRequest(),
      challenge_id: challenge.value.challenge_id,
      challenge_answer: String(Number(answer.value)),
    });
    if (disposed) return;
    startCountdown(sent.retry_after || 60);
    notice.value = `验证码已发送，${Math.ceil(sent.expires_in / 60)} 分钟内有效。`;
    dialog.value?.close();
  } catch (e) {
    if (disposed) return;
    const details = e as { status?: number; retryAfter?: number };
    if (details.status === 400 || details.status === 422) {
      challenge.value = undefined;
      challengeError.value = "验证失败，请换一题后重试";
      return;
    }
    // A timed-out send may already have delivered the SMS. Never retry it automatically.
    startCountdown(details.retryAfter || 60);
    error.value = e instanceof Error ? e.message : "短信发送失败，请稍后重试";
    dialog.value?.close();
  } finally {
    busy.value = false;
    await nextTick();
    if (notice.value) codeInput.value?.focus();
  }
}

async function submit() {
  if (busy.value || !validForm()) return;
  if (
    (requiresSms.value || registerByEmail.value) &&
    !/^\d{6}$/.test(code.value)
  ) {
    error.value = registerByEmail.value
      ? "请输入 6 位邮箱验证码"
      : "请输入 6 位短信验证码";
    return;
  }
  if (registering.value) {
    if (
      !registerByEmail.value &&
      !/^[A-Za-z][A-Za-z0-9_-]{2,49}$/.test(account.value)
    )
      error.value =
        "账号需为 3 至 50 位，以字母开头，可包含数字、下划线和短横线";
    else if (password.value.length < 6 || password.value.length > 128)
      error.value = "密码长度需为 6 至 128 位";
    else if (password.value !== confirmation.value)
      error.value = "两次输入的密码不一致";
    if (error.value) return;
  }
  busy.value = true;
  try {
    const credentials = { account: account.value, password: password.value };
    const verification = {
      phone: phone.value,
      code: code.value,
      agreed_to_terms: true,
    } as const;
    let session;
    if (mode.value === "login") session = await hiDataAuth.login(credentials);
    else if (mode.value === "phone")
      session = await hiDataAuth.phone(verification);
    else if (registerByEmail.value) {
      session = await hiDataAuth.register({
        ...emailRequest(),
        code: code.value,
        password: password.value,
      });
    } else {
      session = await hiDataAuth.register(
        requiresSms.value ? { ...credentials, ...verification } : credentials,
      );
    }
    if (disposed) return;
    if (session.authenticated !== true)
      throw new Error(`${brand} 未建立登录会话`);
    // Verify the HttpOnly cookie before rendering or caching account data from the login response.
    const user = await fetchCurrentUser({ force: true });
    if (disposed) return;
    if (session.user && user.id !== session.user.id)
      throw new Error("登录账号已切换，请重新登录");
    if (!shared) {
      const next = managementDestination(
        route.query.redirect,
        window.location.origin,
      );
      if (next) {
        window.location.replace(next);
        return;
      }
    }
    await router.replace(loginDestination(route.query.redirect));
  } catch (e) {
    error.value = e instanceof Error ? e.message : "登录失败，请稍后重试";
  } finally {
    busy.value = false;
  }
}
</script>

<style scoped src="./login.css"></style>
