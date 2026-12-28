export type FrontendLogLevel = "debug" | "info" | "warn" | "error";

export type FrontendLogger = {
  serviceName: string;
  environment: string;
  minLevel: FrontendLogLevel;
  consoleEnabled: boolean;
  redactedKeys: string[];
  getRequestId: () => string;
  emit: (
    level: FrontendLogLevel,
    event: string,
    fields?: Record<string, unknown>,
  ) => Record<string, unknown> | undefined;
  debug: (
    event: string,
    fields?: Record<string, unknown>,
  ) => Record<string, unknown> | undefined;
  info: (
    event: string,
    fields?: Record<string, unknown>,
  ) => Record<string, unknown> | undefined;
  warn: (
    event: string,
    fields?: Record<string, unknown>,
  ) => Record<string, unknown> | undefined;
  error: (
    event: string,
    fields?: Record<string, unknown>,
  ) => Record<string, unknown> | undefined;
};

export type FrontendLoggerOptions = {
  serviceName?: string;
  environment?: string;
  minLevel?: FrontendLogLevel | string;
  console?: boolean;
  uploadUrl?: string;
  uploadEnabled?: boolean;
  redactedKeys?: string[];
  getRequestId?: () => string;
};

export declare function createRequestId(prefix?: string): string;
export declare function getOrCreateRequestId(): string;
export declare function createFrontendLogger(
  options?: FrontendLoggerOptions,
): FrontendLogger;
export declare function setActiveLogger(logger: FrontendLogger): FrontendLogger;
export declare function getActiveLogger(): FrontendLogger;
export declare function installBrowserLogging(logger?: FrontendLogger): void;
export declare function logRouteTransition(
  logger: FrontendLogger,
  to: { fullPath?: string; name?: string | symbol | null },
  from?: { fullPath?: string },
  fields?: Record<string, unknown>,
): void;
export declare function loggedFetch(
  input: RequestInfo | URL,
  init?: RequestInit,
  options?: {
    logger?: FrontendLogger;
    requestId?: string;
  },
): Promise<Response>;
