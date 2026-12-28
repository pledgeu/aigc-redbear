import type { Plugin } from "vite";

const internalMessage = /成本|供应商|上游|倍率|利润|毛利|Token6688|supplier_cost|provider_cost|retail_multiplier|default_multiplier|price_note/i;

/** Customer builds must not ship admin pricing rules in shared translations. */
export function customerMessages(value: unknown): unknown {
  if (!value || typeof value !== "object" || Array.isArray(value)) return value;
  return Object.fromEntries(
    Object.entries(value).flatMap(([key, message]) => {
      if (internalMessage.test(key) || (typeof message === "string" && internalMessage.test(message))) return [];
      return [[key, customerMessages(message)]];
    }),
  );
}

export function customerPrivacyLocales(): Plugin {
  return {
    name: "customer-privacy-locales",
    enforce: "pre",
    transform(code, id) {
      if (!/\/i18n\/locales\/[^/?]+\.json(?:\?.*)?$/.test(id)) return null;
      return { code: JSON.stringify(customerMessages(JSON.parse(code))), map: null };
    },
  };
}
