import type { ProviderBalance } from "../../api/providerBalances";

export const isVisibleProvider = (code: string) => code === "redbearhub";
export const dashboardProviders = (providers: ProviderBalance[]) =>
  providers.filter((provider) => isVisibleProvider(provider.code));
