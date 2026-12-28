import { getCsrfToken } from "@hidata/frontend-sdk/auth";

export type Mode = "login" | "phone" | "register";
type Purpose = "login" | "register";
type ChallengeRequest = {
  phone: string;
  purpose: Purpose;
  agreed_to_terms: true;
};
type PhoneVerification = { phone: string; code: string; agreed_to_terms: true };
type EmailRequest = { email: string; agreed_to_terms: true };
type EmailRegistration = EmailRequest & { code: string; password: string };
type CodeDelivery = { retry_after: number; expires_in: number };
type AuthConfig = {
  enabled: boolean;
  account_registration?: boolean;
  email_registration?: boolean;
};
type Credentials = { account: string; password: string };
type Session = { authenticated: boolean; user?: { id: number } };
export type Challenge = {
  challenge_id: string;
  left: number;
  right: number;
  operator: "+" | "-";
  expires_in: number;
};

const dashboard = "/hispeed/dashboard";

export function registrationOptions(config: AuthConfig, shared: boolean) {
  const email = !shared && config.email_registration === true;
  const sms = config.enabled === true;
  return {
    email,
    sms,
    // Never infer password-only registration from an unavailable delivery service.
    passwordOnly:
      !shared &&
      !email &&
      config.enabled === false &&
      config.account_registration === true,
  };
}

export function loginDestination(target: unknown): string {
  if (typeof target !== "string" || /[\\\x00-\x1f\x7f]/.test(target))
    return dashboard;
  const path = target.split(/[?#]/, 1)[0] || "";
  if (
    !/^\/(?:(?:hispeed|developers)(?:\/[^/]+)*\/?|payment(?:\/result)?|settings\/sessions)$/.test(
      path,
    )
  )
    return dashboard;
  // Reject dot segments and encoded separators before handing the URL to Vue Router.
  if (/(?:^|\/)\.{1,2}(?:\/|$)|%(?:2e|2f|5c|0d|0a)/i.test(path))
    return dashboard;
  return target;
}

// A failed one-time code must not trigger the SDK's automatic 401 refresh and retry.
async function request<T>(path: string, body?: object): Promise<T> {
  const token =
    body && getCsrfToken(import.meta.env?.VITE_HISPEED_COOKIE_PREFIX);
  let response: Response;
  try {
    response = await fetch(`/api/auth/${path}`, {
      method: body ? "POST" : "GET",
      credentials: "include",
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(body ? 20_000 : 10_000),
      ...(body && {
        headers: {
          "Content-Type": "application/json",
          ...(token && { "X-CSRF-Token": token }),
        },
        body: JSON.stringify(body),
      }),
    });
  } catch {
    throw new Error("暂时无法连接登录服务，请稍后重试");
  }
  const result = await response.json().catch(() => null);
  if (!response.ok || result?.success !== true || !result.data) {
    const message =
      typeof result?.message === "string" && result.message
        ? result.message
        : `登录服务暂不可用（HTTP ${response.status}）`;
    throw Object.assign(new Error(message), {
      status: response.status,
      retryAfter: Number(response.headers.get("Retry-After")) || 0,
    });
  }
  return result.data;
}

export const hiDataAuth = {
  config: () => request<AuthConfig>("sms/config"),
  challenge: (body: ChallengeRequest) =>
    request<Challenge>("sms/challenge", body),
  send: (
    body: ChallengeRequest & { challenge_id: string; challenge_answer: string },
  ) => request<CodeDelivery>("sms/code", body),
  sendEmail: (body: EmailRequest) => request<CodeDelivery>("email/code", body),
  login: (body: Credentials) => request<Session>("login", body),
  phone: (body: PhoneVerification) => request<Session>("phone/login", body),
  register: (
    body: Credentials | (Credentials & PhoneVerification) | EmailRegistration,
  ) => request<Session>("register", body),
};
