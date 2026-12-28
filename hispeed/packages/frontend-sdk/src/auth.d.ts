export type AuthApiResponse<T> = {
  code: number;
  message: string;
  success: boolean;
  data?: T;
};

export type AuthSession<TUser> = {
  user: TUser;
};

export type AuthClientOptions<TUser> = {
  cookiePrefix?: string;
  onSession?: (session: AuthSession<TUser>) => void;
  onExpired?: () => void;
  networkErrorMessage?: string;
  getSessionScope?: () => string | number | null | undefined;
};

export type AuthClient = {
  fetch: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
  refresh: () => Promise<Response>;
};

export declare function clearLegacyAuthTokens(): void;
export declare function createAuthClient<TUser = unknown>(
  options?: AuthClientOptions<TUser>,
): AuthClient;

export declare function getCsrfToken(cookiePrefix?: string): string;
export declare function readStoredAuthUser<T = unknown>(key?: string): T | null;
export declare function writeStoredAuthUser<T>(user: T, key?: string): void;
export declare function clearStoredAuthUser(key?: string): void;
