import type { ProviderBalance } from "../../api/providerBalances";

export const hiSpeedDashboard = "https://hispeed.hidata.art/hispeed/dashboard";
export const isVisibleProvider = (code: string) => code === "hispeed";
export const dashboardProviders = (providers: ProviderBalance[]) =>
  providers.filter((provider) => isVisibleProvider(provider.code));
export const providerPortal = (code: string) =>
  isVisibleProvider(code) ? hiSpeedDashboard : undefined;
