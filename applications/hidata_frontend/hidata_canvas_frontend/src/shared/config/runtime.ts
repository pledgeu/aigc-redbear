import { resolveFrontendEnvironment } from "@hidata/frontend-sdk/environment";

export const frontendEnvironment = resolveFrontendEnvironment(
  import.meta.env,
  import.meta.env?.MODE,
);
export const { mockEnabled, guestPreviewEnabled, integrationDemoEnabled } =
  frontendEnvironment;
