export const paymentsEnabled: boolean;
export interface FrontendEnvironment {
  readonly environment:
    "development" | "integration" | "staging" | "production";
  readonly mockEnabled: boolean;
  readonly guestPreviewEnabled: boolean;
  readonly integrationDemoEnabled: boolean;
}
export function resolveFrontendEnvironment(
  values?: Record<string, unknown>,
  mode?: string,
): FrontendEnvironment;
export function installEnvironmentNotice(config: FrontendEnvironment): void;
