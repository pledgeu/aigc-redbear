import { workspaceOrigin } from '@hidata/frontend-sdk/workspace-navigation';
import { resolveReferral } from '../../features/auth/api/referral';
import { requestAuth } from './api/login-api';
import { workspaceDestination } from '@/features/channel/api/channel-api';
import { isAdminRedirectTarget as safeAdminRedirectTarget } from '../../features/auth/model/auth-redirect';
import { computed, defineComponent, nextTick, onMounted, onBeforeUnmount, reactive, ref, watch } from 'vue';
import showcaseVideoUrl from '../../shared/assets/videos/login-showcase.mp4';
import showcasePoster from '../../shared/assets/images/login/showcase-poster.jpg';
import { useRoute, useRouter } from 'vue-router';
import {
  fetchCurrentUser,
  saveAuthSession,
  type CurrentUser,
} from '../../shared/api/auth';

type LoginForm = {
  account: string;
  password: string;
};

type RegisterForm = LoginForm & {
  confirmPassword: string;
};

type AuthMode = 'login' | 'register' | 'phone';

type SmsChallenge = {
  challenge_id: string;
  left: number;
  right: number;
  operator: '+' | '-';
  expires_in: number;
};

type AuthPayload = {
  authenticated: true;
  user?: CurrentUser;
};

const AUTH_BASE_URL = '/api/auth';
const privatePreview = import.meta.env.VITE_PRIVATE_PREVIEW === 'true';
const allowSms = !privatePreview && import.meta.env.VITE_SMS_LOGIN_ENABLED === 'true';

function accountError(value: string) {
  const length = Array.from(value).length;
  if (length < 3 || length > 100) return '账号长度需要为 3–100 个字符';
  if (/[\p{C}\p{Z}]/u.test(value)) return '账号不能包含空格或控制字符';
  return '';
}

const firstQueryValue = (value: unknown): string => (
  Array.isArray(value) ? String(value[0] || '') : String(value || '')
);

const allowedAdminOrigin = workspaceOrigin("admin");
const isAdminRedirectTarget = (target: string) => safeAdminRedirectTarget(target, allowedAdminOrigin);

export default defineComponent({
  name: 'Login',
  setup() {
    const router = useRouter();
    const route = useRoute();
    const inviteKey = 'hidata.pending-personal-invitation';
    const linkCode = ref('');
    if (!privatePreview) {
      const pathCode = firstQueryValue(route.params.referralCode).trim();
      linkCode.value = (pathCode || firstQueryValue(route.query.ref)).trim();
      try {
        if (/^P-[A-Z0-9]+$/i.test(linkCode.value)) sessionStorage.setItem(inviteKey, linkCode.value);
        else if (!linkCode.value) linkCode.value = sessionStorage.getItem(inviteKey) || '';
      } catch { /* The URL still carries the code when storage is unavailable. */ }
    }
    const referralCode = ref(linkCode.value);
    function clearLink() {
      linkCode.value = ''; referralCode.value = '';
      try { sessionStorage.removeItem(inviteKey); } catch { /* optional storage */ }
      const query = { ...route.query }; delete query.ref;
      void router.replace({ path: '/login', query });
    }
    const referralCompany = ref('');
    const personalReferral = ref(false);
    const referralLoading = ref(false);
    const referralError = ref('');
    const activeMode = ref<AuthMode>(!privatePreview && (referralCode.value || route.query.mode === 'register') ? 'register' : 'login');
    let referralRequest = 0;
    watch(referralCode, () => {
      referralRequest++;
      referralCompany.value = ''; personalReferral.value = false; referralError.value = ''; referralLoading.value = false;
    }, { flush: 'sync' });
    const validateReferral = async (): Promise<boolean> => {
      const code = referralCode.value.trim();
      const request = ++referralRequest;
      referralCompany.value = ''; personalReferral.value = false; referralError.value = '';
      if (privatePreview || !code) { referralLoading.value = false; return true; }
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(code)) {
        referralError.value = '邀请码格式不正确，请检查或留空'; return false;
      }
      referralLoading.value = true;
      try {
        const referral = await resolveReferral(code, AbortSignal.timeout(10_000));
        if (request !== referralRequest) return false;
        personalReferral.value = referral.kind === 'personal';
        referralCompany.value = referral.kind === 'personal' ? '' : '邀请方';
        return true;
      } catch (error) {
        if (request === referralRequest) referralError.value = error instanceof Error ? error.message : '邀请码验证失败，请稍后重试';
        return false;
      } finally { if (request === referralRequest) referralLoading.value = false; }
    };
    const phoneForm = reactive({ phone: '', code: '' });
    const smsEnabled = ref(false);
    let smsCooldown = 60;
    const sendingCode = ref(false);
    const challengeDialog = ref<HTMLDialogElement | null>(null);
    const challengeInput = ref<HTMLInputElement | null>(null);
    const challenge = ref<(SmsChallenge & { phone: string; purpose: 'login'; expiresAt: number }) | null>(null);
    const challengeLoading = ref(false);
    const challengeAnswer = ref('');
    const challengeError = ref('');
    let challengeRequest = 0;
    const smsNotice = ref('');
    const smsRetryAt = ref(0);
    const clockNow = ref(Date.now());
    const smsCountdown = computed(() => Math.max(0, Math.ceil((smsRetryAt.value - clockNow.value) / 1000)));
    const startSmsCooldown = (seconds = smsCooldown) => {
      clockNow.value = Date.now();
      smsRetryAt.value = clockNow.value + (Number.isSafeInteger(seconds) && seconds > 0 ? seconds : smsCooldown) * 1000;
    };
    let smsClock: ReturnType<typeof setInterval> | undefined;
    let disposed = false;
    const loadSmsConfig = async () => {
      try {
        const response = await fetch(`${AUTH_BASE_URL}/sms/config`, {
          mode: 'same-origin', redirect: 'error', cache: 'no-store', signal: AbortSignal.timeout(10_000),
        });
        if (!response.ok || disposed) return;
        const result = await response.json();
        if (disposed || result?.success !== true || result.data?.enabled !== true) return;
        const retryAfter = result.data.retry_after;
        if (Number.isSafeInteger(retryAfter) && retryAfter > 0) smsCooldown = retryAfter;
        smsEnabled.value = true;
      } catch { /* Account login and registration work independently of SMS. */ }
    };
    const passwordVisible = ref(false);
    const showcaseVideo = ref<HTMLVideoElement | null>(null);
    const videoPlaying = ref(false);
    const videoFailed = ref(false);
    const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
    const reducedMotion = ref(motionPreference.matches);
    let manuallyPaused = false;
    const syncVideoPlayback = () => {
      const video = showcaseVideo.value;
      if (!video) return;
      if (document.hidden || reducedMotion.value || manuallyPaused) video.pause();
      else void video.play().catch(() => { videoPlaying.value = false; });
    };
    const onMotionChange = () => {
      reducedMotion.value = motionPreference.matches;
      syncVideoPlayback();
    };
    const toggleVideoPlayback = () => {
      const video = showcaseVideo.value;
      if (!video) return;
      if (!video.paused) { manuallyPaused = true; video.pause(); }
      else { manuallyPaused = false; void video.play().catch(() => { videoPlaying.value = false; }); }
    };
    const loginForm = reactive<LoginForm>({
      account: '',
      password: '',
    });
    const registerForm = reactive<RegisterForm>({
      account: '',
      password: '',
      confirmPassword: '',
    });
    const loginLimits = reactive<Record<string, { until: number; locked: boolean }>>({});
    const loginLimit = computed(() => loginLimits[loginForm.account]);
    const loginWait = computed(() => Math.max(0, Math.ceil(((loginLimit.value?.until || 0) - clockNow.value) / 1000)));
    const loginLimitMessage = computed(() => loginLimit.value?.locked
      ? '上次验证显示登录已封锁；管理员解锁后可直接重新输入密码登录，无需刷新页面'
      : loginWait.value > 0 ? `上次验证显示需等待约 ${loginWait.value} 秒；管理员解锁后可立即重新登录` : '');
    const errorMessage = ref('');
    const smsConsent = ref(false);
    const submitting = ref(false);
    const redirectTarget = () => firstQueryValue(route.query.redirect);

    const headingTitle = computed(() => (
      activeMode.value === 'login'
          ? '账号登录'
          : activeMode.value === 'phone' ? '手机号登录' : '创建账号'
    ));
    onMounted(async () => {
      document.addEventListener('visibilitychange', syncVideoPlayback);
      motionPreference.addEventListener('change', onMotionChange);
      syncVideoPlayback();
      if (allowSms) void loadSmsConfig();
      smsClock = setInterval(() => { clockNow.value = Date.now(); }, 1000);
      if (referralCode.value) void validateReferral();
      document.title = activeMode.value === 'register' ? '注册' : '登录';
      if (route.query.reason === 'expired') {
        errorMessage.value = '登录状态已过期，请重新登录后继续，原页面将自动恢复。';
      }
    });

    onBeforeUnmount(() => {
      disposed = true;
      referralRequest++;
      challengeRequest++;
      clearInterval(smsClock);
      document.removeEventListener('visibilitychange', syncVideoPlayback);
      motionPreference.removeEventListener('change', onMotionChange);
      showcaseVideo.value?.pause();
    });

    const switchMode = (mode: AuthMode) => {
      if (privatePreview || submitting.value || sendingCode.value || (mode === 'phone' && !smsEnabled.value)) return;
      smsNotice.value = '';
      activeMode.value = mode;
      errorMessage.value = '';
      passwordVisible.value = false;
      document.title = mode === 'register' ? '注册' : '登录';
    };

    const saveAuth = (payload: AuthPayload) => {
      if (!payload.authenticated) {
        throw new Error('登录服务未建立安全会话');
      }
      saveAuthSession(payload.user);
      try { sessionStorage.removeItem(inviteKey); } catch { /* optional storage */ }
    };

    const redirectAfterAuth = async () => {
      const target = redirectTarget();

      // Management access is protected on its own host; account login returns there directly.
      if (isAdminRedirectTarget(target)) {
        try {
          window.location.assign(
            /^https?:\/\//i.test(target)
              ? new URL(target).href
              : target
          );
          return;
        } catch {
          await router.replace('/home');
          return;
        }
      }

      const destination = await workspaceDestination(target);
      if (destination === '/group') {
        await router.replace(destination);
        return;
      }

      // Never send a completed creator login back to the public landing or
      // login page. replace() also removes the credential form from browser
      // history, so Back cannot accidentally replay the auth transition.
      await router.replace(destination);
    };

    const confirmCreatorSession = async () => {
      // The login response already carries the user, but verifying /me before
      // navigation closes the cookie/session race seen behind production
      // proxies and guarantees that the Home route guard observes the same
      // authenticated session.
      await fetchCurrentUser({ force: true });
    };


    const submitLogin = async () => {
      // Server guard is authoritative. A cached cooldown must not prevent an
      // administrator reset in another page/device from taking effect immediately.
      if (submitting.value) return;
      errorMessage.value = '';

      const account = loginForm.account.trim();
      errorMessage.value = accountError(account);
      if (errorMessage.value) return;
      if (!loginForm.password || Array.from(loginForm.password).length > 128) {
        errorMessage.value = '请输入 1–128 个字符的密码';
        return;
      }


      submitting.value = true;
      try {
        if (!await validateReferral() || disposed) return;
        const data = await requestAuth('/login', {
          ...(!privatePreview && referralCode.value ? { referral_code: referralCode.value } : {}),
          account,
          password: loginForm.password,
        });
        delete loginLimits[loginForm.account];
        saveAuth(data);
        await confirmCreatorSession();
        await redirectAfterAuth();
      } catch (error) {
        const limit = error as { code?: number; retryAfter?: number };
        if (limit.code === 42910 || limit.code === 40310) {
          clockNow.value = Date.now();
          loginLimits[loginForm.account] = { until: Date.now() + (limit.retryAfter || 600) * 1000, locked: limit.code === 40310 };
          loginForm.password = '';
        }
        errorMessage.value = error instanceof Error ? error.message : '登录失败，请稍后重试';
      } finally {
        submitting.value = false;
      }
    };

    const checkSmsForm = (phone: string) => {
      if (!smsEnabled.value) { errorMessage.value = '短信登录暂未开放，请使用账号登录'; return false; }
      if (!/^1[3-9][0-9]{9}$/.test(phone)) { errorMessage.value = '请输入正确的 11 位手机号'; return false; }
      if (!smsConsent.value) { errorMessage.value = '请确认使用手机号验证身份'; return false; }
      return true;
    };

    const resetChallenge = () => {
      challengeRequest++;
      challenge.value = null;
      challengeAnswer.value = '';
      challengeError.value = '';
      challengeLoading.value = false;
    };

    watch(() => phoneForm.phone, (_, previous) => {
      phoneForm.code = '';
      smsNotice.value = '';
      errorMessage.value = '';
      if (previous.length === 11) smsConsent.value = false;
      if (challenge.value || challengeLoading.value) {
        resetChallenge();
        challengeDialog.value?.close();
      }
    }, { flush: 'sync' });

    const refreshChallenge = async () => {
      if (!smsEnabled.value || challengeLoading.value || sendingCode.value || submitting.value || smsCountdown.value > 0) return;
      const purpose = 'login';
      const phone = phoneForm.phone;
      const request = ++challengeRequest;
      challengeLoading.value = true;
      challenge.value = null;
      challengeAnswer.value = '';
      challengeError.value = '';
      try {
        const result = await requestAuth<SmsChallenge>('/sms/challenge', {
          phone, purpose, agreed_to_terms: smsConsent.value,
        });
        if (disposed || request !== challengeRequest) return;
        challenge.value = { ...result, phone, purpose, expiresAt: Date.now() + result.expires_in * 1000 };
      } catch (error) {
        if (disposed || request !== challengeRequest) return;
        challengeError.value = error instanceof Error ? error.message : '题目加载失败，请重试';
      } finally {
        if (!disposed && request === challengeRequest) {
          challengeLoading.value = false;
          await nextTick();
          challengeInput.value?.focus();
        }
      }
    };

    const sendCode = async () => {
      if (!smsEnabled.value || sendingCode.value || submitting.value || challengeLoading.value || smsCountdown.value > 0) return;
      errorMessage.value = ''; smsNotice.value = '';
      const phone = phoneForm.phone;
      if (!checkSmsForm(phone)) return;
      challengeDialog.value?.showModal();
      await refreshChallenge();
    };

    const confirmChallenge = async () => {
      if (!smsEnabled.value || sendingCode.value || submitting.value || challengeLoading.value || smsCountdown.value > 0) return;
      const current = challenge.value;
      if (!current) return;
      challengeError.value = '';
      if (Date.now() >= current.expiresAt) {
        challengeError.value = '题目已过期，请点击“换一题”重新验证';
        return;
      }
      const expected = current.operator === '+' ? current.left + current.right : current.left - current.right;
      if (!/^\d{1,2}$/.test(challengeAnswer.value) || Number(challengeAnswer.value) !== expected) {
        challengeError.value = '计算结果不正确，请再试一次';
        challengeInput.value?.focus();
        return;
      }
      const { phone, purpose } = current;
      if (!checkSmsForm(phone)) { challengeDialog.value?.close(); return; }
      sendingCode.value = true;
      try {
        const result = await requestAuth<{ retry_after: number; expires_in: number }>('/sms/code', {
          phone, purpose, agreed_to_terms: smsConsent.value,
          challenge_id: current.challenge_id, challenge_answer: String(Number(challengeAnswer.value)),
        });
        if (disposed) return;
        startSmsCooldown(result.retry_after);
        phoneForm.code = '';
        smsNotice.value = `验证码已发送至 ${phone.slice(0, 3)}****${phone.slice(-4)}，${Math.ceil(result.expires_in / 60)} 分钟内有效`;
        challengeDialog.value?.close();
      } catch (error) {
        if (disposed) return;
        if ((error as { status?: number }).status === 400) {
          challenge.value = null;
          challengeError.value = '题目已失效，请点击“换一题”重新验证';
          return;
        }
        // A timed-out request may already have sent a message; do not resend immediately.
        startSmsCooldown((error as { retryAfter?: number }).retryAfter);
        errorMessage.value = error instanceof Error ? error.message : '短信发送暂未完成，请稍后重试';
        challengeDialog.value?.close();
      } finally { if (!disposed) sendingCode.value = false; }
    };

    const submitRegister = async () => {
      if (privatePreview || submitting.value || sendingCode.value) return;
      const account = registerForm.account.trim();
      const password = registerForm.password;
      errorMessage.value = accountError(account);
      if (errorMessage.value) return;
      const length = Array.from(password).length;
      if (!password.trim() || length < 6 || length > 128) {
        errorMessage.value = '密码需要 6–128 个字符，不能全为空格';
        return;
      }
      if (password !== registerForm.confirmPassword) {
        errorMessage.value = '两次输入的密码不一致';
        return;
      }
      submitting.value = true;
      try {
        if (!await validateReferral() || disposed) return;
        const data = await requestAuth('/register', {
          account, password,
          ...(referralCode.value.trim() ? { referral_code: referralCode.value.trim() } : {}),
        });
        if (disposed) return;
        saveAuth(data);
        await confirmCreatorSession();
        await redirectAfterAuth();
      } catch (error) {
        if (!disposed) errorMessage.value = error instanceof Error ? error.message : '注册暂未完成，请稍后重试';
      } finally { if (!disposed) submitting.value = false; }
    };

    const submitPhoneLogin = async () => {
      if (!smsEnabled.value || submitting.value || sendingCode.value) return;
      errorMessage.value = ''; smsNotice.value = '';
      if (!checkSmsForm(phoneForm.phone)) return;
      if (!/^[0-9]{6}$/.test(phoneForm.code)) { errorMessage.value = '请输入 6 位短信验证码'; return; }
      submitting.value = true;
      try {
        if (!await validateReferral() || disposed) return;
        const data = await requestAuth('/phone/login', {
          phone: phoneForm.phone, code: phoneForm.code, agreed_to_terms: smsConsent.value,
          ...(referralCode.value.trim() ? { referral_code: referralCode.value.trim() } : {}),
        });
        if (disposed) return;
        phoneForm.code = '';
        saveAuth(data);
        await confirmCreatorSession();
        await redirectAfterAuth();
      } catch (error) { if (!disposed) errorMessage.value = error instanceof Error ? error.message : '验证暂未完成，请稍后重试'; }
      finally { if (!disposed) submitting.value = false; }
    };

    return {
      privatePreview, phoneForm, passwordVisible,
      showcaseVideoUrl, showcasePoster,
      challengeDialog, challengeInput, challenge, challengeLoading, challengeAnswer, challengeError,
      resetChallenge, refreshChallenge, confirmChallenge,
      smsEnabled, sendingCode, smsCountdown, smsNotice, sendCode, submitPhoneLogin,
      showcaseVideo, videoPlaying, videoFailed, reducedMotion, toggleVideoPlayback,
      clearLink, linkCode, referralCode, validateReferral, referralCompany, personalReferral, referralLoading, referralError,
      activeMode,
      smsConsent,
      errorMessage, loginLimitMessage,
      headingTitle,
      loginForm,
      registerForm,
      submitLogin,
      submitRegister,
      submitting,
      switchMode,
    };
  },
});
