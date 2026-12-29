import { getCsrfToken } from '@hidata/frontend-sdk/auth';
import { mockEnabled } from "@/shared/config/runtime";
import type { CurrentUser } from "@/shared/api/auth";
export type AuthPayload = {
  authenticated: true;
  user?: CurrentUser;
};

export type ApiResponse<T> = {
  code: number;
  message: string;
  success: boolean;
  data?: T;
  detail?: unknown;
};

const AUTH_BASE_URL = "/api/auth";

export const requestAuth = async <T = AuthPayload>(path: '/login' | '/register' | '/phone/login' | '/sms/challenge' | '/sms/code', body: Record<string, string | boolean>) => {
      if (mockEnabled && (path === '/login' || path === '/register')) return (await import('../mocks/login-mock')).mockLoginAuth(path, body as Record<string, string>) as Promise<T>;
      let response: Response;
      try {
        response = await fetch(`${AUTH_BASE_URL}${path}`, {
          method: 'POST',
          mode: 'same-origin',
          redirect: 'error',
          signal: AbortSignal.timeout(20_000),
          headers: {
            'Content-Type': 'application/json',
            ...(getCsrfToken() ? { 'X-CSRF-Token': getCsrfToken() } : {}),
          },
          body: JSON.stringify(body),
        });
      } catch {
        throw new Error('暂时无法连接登录服务，请稍后重试');
      }
      const responseText = await response.text();
      let result: ApiResponse<T>;
      try {
        result = responseText
          ? JSON.parse(responseText) as ApiResponse<T>
          : {
              code: response.status,
              success: false,
              message: `登录服务未返回数据（HTTP ${response.status}）`,
            };
      } catch {
        throw new Error(`登录服务返回了无效数据（HTTP ${response.status}）`);
      }

      if (!response.ok || !result.success || !result.data) {
        let message = result.message;
        if (!message && Array.isArray(result.detail)) {
          const firstDetail = result.detail[0] as {
            msg?: string;
          } | undefined;
          message = firstDetail?.msg || '';
        }
        const retryAfter = Number(response.headers.get("Retry-After"));
        throw Object.assign(new Error(message || '认证服务暂时繁忙，请稍后重试'), {
          status: response.status,
          code: result.code,
          retryAfter: Number.isSafeInteger(retryAfter) && retryAfter > 0 ? retryAfter : undefined,
        });
      }

      return result.data;
    };
