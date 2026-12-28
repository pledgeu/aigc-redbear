/**
 * Site-wide language selection.
 *
 * Chinese is the source language and the default. The other languages are
 * applied to the rendered page from dictionaries that load on demand, so a
 * visitor who keeps Chinese downloads none of them.
 */
import type { DomLocalizer } from "./i18n/dom-localizer";
import type { PhraseTable, Translator } from "./i18n/translator";

export type FrontendLocale =
  "zh-CN" | "en-US" | "ja-JP" | "ko-KR" | "id-ID" | "th-TH";

export const DEFAULT_LOCALE = "zh-CN" satisfies FrontendLocale;
export const LOCALE_CHANGE_EVENT = "hidata:locale-change";

/** Each language is listed under its own name so it can always be found. */
export const localeOptions: Array<{ value: FrontendLocale; label: string }> = [
  { value: "zh-CN", label: "简体中文" },
  { value: "en-US", label: "English" },
  { value: "ja-JP", label: "日本語" },
  { value: "ko-KR", label: "한국어" },
  { value: "id-ID", label: "Bahasa Indonesia" },
  { value: "th-TH", label: "ไทย" },
];

const STORAGE_KEY = "hidataai.locale";
const COOKIE_KEY = "hidataai_locale";
const PENDING_ATTRIBUTE = "data-locale-pending";
/** The page is shown in Chinese if a dictionary takes longer than this. */
const PENDING_TIMEOUT_MS = 4000;

type TranslatedLocale = Exclude<FrontendLocale, "zh-CN">;
interface Dictionary {
  default: PhraseTable;
  // The SDK also works in hosts that serve a single complete JSON file.
  supplement?: {
    prefixLength: number;
    prefixes: string[];
    load: () => Promise<PhraseTable>;
  };
}
const dictionaryLoaders: Record<TranslatedLocale, () => Promise<Dictionary>> = {
  "en-US": () => import("./i18n/locales/en-US.json"),
  "ja-JP": () => import("./i18n/locales/ja-JP.json"),
  "ko-KR": () => import("./i18n/locales/ko-KR.json"),
  "id-ID": () => import("./i18n/locales/id-ID.json"),
  "th-TH": () => import("./i18n/locales/th-TH.json"),
};

const translators = new Map<FrontendLocale, Promise<Translator>>();
let activeTranslator: Translator | null = null;

export function normalizeLocale(
  value: string | null | undefined,
): FrontendLocale | null {
  if (typeof value !== "string") return null;
  const language = value.trim().toLowerCase().split(/[-_]/)[0];
  if (!language) return null;
  return (
    localeOptions.find(
      (option) => option.value.toLowerCase().split("-")[0] === language,
    )?.value ?? null
  );
}

function readLocaleCookie(): FrontendLocale | null {
  if (typeof document === "undefined") return null;
  try {
    const entry = document.cookie
      .split(";")
      .map((part) => part.trim())
      .find((part) => part.startsWith(`${COOKIE_KEY}=`));
    return normalizeLocale(
      entry ? decodeURIComponent(entry.slice(COOKIE_KEY.length + 1)) : null,
    );
  } catch {
    return null;
  }
}

// Share a locale only within an explicitly configured parent domain.
function sharedCookieDomain(): string {
  const host = globalThis.location?.hostname || "";
  const domain = import.meta.env.VITE_LOCALE_COOKIE_DOMAIN?.trim().toLowerCase();
  return domain && (host === domain || host.endsWith("." + domain)) ? domain : "";
}

function writeLocaleCookie(locale: FrontendLocale) {
  if (typeof document === "undefined") return;
  try {
    const secure = globalThis.location?.protocol === "https:" ? "; Secure" : "";
    const base = `${COOKIE_KEY}=${encodeURIComponent(locale)}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
    const domain = sharedCookieDomain();
    if (!domain) {
      document.cookie = base;
      return;
    }
    document.cookie = `${base}; Domain=${domain}`;
    // Remove the older host-only cookie, including on the apex host. Otherwise
    // its stale value can mask a choice made in another application.
    document.cookie = `${COOKIE_KEY}=; Path=/; Max-Age=0; SameSite=Lax${secure}`;
    // Some browsers treat apex host-only and domain cookies as one entry.
    document.cookie = `${base}; Domain=${domain}`;
  } catch {
    /* The choice still applies to this page. */
  }
}

function readStoredLocale(): FrontendLocale | null {
  try {
    return normalizeLocale(globalThis.localStorage?.getItem(STORAGE_KEY));
  } catch {
    return null;
  }
}

/** The selected language; Chinese until a visitor chooses another one. */
export function getLocale(): FrontendLocale {
  // The cookie is shared by every application on the site.
  return readLocaleCookie() || readStoredLocale() || DEFAULT_LOCALE;
}

export function setLocale(value: FrontendLocale) {
  const locale = normalizeLocale(value);
  if (!locale) return;
  try {
    globalThis.localStorage?.setItem(STORAGE_KEY, locale);
  } catch {
    /* Privacy mode may block storage; the cookie still carries the choice. */
  }
  writeLocaleCookie(locale);
  if (typeof window !== "undefined")
    window.dispatchEvent(
      new CustomEvent(LOCALE_CHANGE_EVENT, { detail: locale }),
    );
}

async function buildTranslator(
  locale: TranslatedLocale,
  refresh: (translator: Translator) => void,
) {
  const [dictionary, { createTranslator }] = await Promise.all([
    dictionaryLoaders[locale](),
    import("./i18n/translator"),
  ]);
  const { default: primary, supplement } = dictionary;
  let translator = createTranslator(primary, locale);
  if (!supplement) return translator;

  const prefixes = new Set(supplement.prefixes);
  const length = supplement.prefixLength;
  let loading = false;
  const scoped: Translator = {
    translate(text) {
      // Never issue a query containing page contents. A local prefix hit
      // downloads a fixed hashed asset for this language, once at most.
      if (prefixes.size && !loading && text && text.length <= 600) {
        const content = text.replace(/\s+/g, " ").trim();
        for (let i = 0; i + length <= content.length; i++) {
          if (!prefixes.has(content.slice(i, i + length))) continue;
          loading = true;
          supplement
            .load()
            .then((rest) => {
              translator = createTranslator({ ...primary, ...rest }, locale);
              prefixes.clear();
              refresh(scoped);
            })
            .catch(() => {
              // Keep the initial translations usable. A later match may retry.
              loading = false;
            });
          break;
        }
      }
      return translator.translate(text);
    },
  };
  return scoped;
}

function loadTranslator(
  locale: TranslatedLocale,
  refresh: (translator: Translator) => void,
): Promise<Translator> {
  let pending = translators.get(locale);
  if (!pending) {
    pending = buildTranslator(locale, refresh);
    pending.catch(() => translators.delete(locale));
    translators.set(locale, pending);
  }
  return pending;
}

/**
 * Translates text that never reaches the page as an element, such as a native
 * dialog message. Returns the text unchanged in Chinese.
 */
export function localize(text: string): string {
  return activeTranslator?.translate(text) ?? text;
}

function localizeNativeDialogs() {
  for (const name of ["alert", "confirm", "prompt"] as const) {
    const native = window[name] as (...parameters: unknown[]) => unknown;
    (window as unknown as Record<string, unknown>)[name] = (
      message?: unknown,
      ...rest: unknown[]
    ) =>
      native.call(
        window,
        typeof message === "string" ? localize(message) : message,
        ...rest,
      );
  }
}

let installed = false;

export function installFrontendLocalization() {
  if (
    installed ||
    typeof window === "undefined" ||
    typeof document === "undefined"
  )
    return;
  installed = true;
  const root = document.documentElement;
  let localizer: DomLocalizer | undefined;
  const refresh = (translator: Translator) => {
    if (activeTranslator === translator) localizer?.setTranslator(translator);
  };
  let locale: FrontendLocale | null = null;
  let pendingTimer = 0;
  const markLanguage = (value: FrontendLocale) => {
    root.lang = value;
    root.dataset.locale = value;
  };

  // Hide the Chinese first render while a dictionary is on its way.
  const pendingStyle = document.createElement("style");
  pendingStyle.textContent = `html[${PENDING_ATTRIBUTE}] body{visibility:hidden}`;
  document.head.append(pendingStyle);
  const reveal = () => {
    window.clearTimeout(pendingTimer);
    root.removeAttribute(PENDING_ATTRIBUTE);
  };

  const apply = (next: FrontendLocale | null) => {
    if (!next || next === locale) return;
    const initial = locale === null;
    locale = next;

    if (next === DEFAULT_LOCALE) {
      activeTranslator = null;
      localizer?.setTranslator(null);
      markLanguage(DEFAULT_LOCALE);
      reveal();
      return;
    }
    if (initial) {
      markLanguage(DEFAULT_LOCALE);
      root.setAttribute(PENDING_ATTRIBUTE, "");
      pendingTimer = window.setTimeout(reveal, PENDING_TIMEOUT_MS);
    }
    Promise.all([loadTranslator(next, refresh), import("./i18n/dom-localizer")])
      .then(([translator, { createDomLocalizer }]) => {
        if (locale !== next) return;
        if (!localizer) {
          localizer = createDomLocalizer(document);
          if (document.readyState === "loading")
            document.addEventListener(
              "DOMContentLoaded",
              () => localizer?.start(),
              { once: true },
            );
          else localizer.start();
        }
        activeTranslator = translator;
        localizer.setTranslator(translator);
        markLanguage(next);
      })
      .catch(() => {
        if (locale !== next) return;
        activeTranslator = null;
        localizer?.setTranslator(null);
        markLanguage(DEFAULT_LOCALE);
        // Reflect the fallback in mounted selectors without discarding the
        // saved preference. Selecting that language again can retry its download.
        window.dispatchEvent(
          new CustomEvent(LOCALE_CHANGE_EVENT, { detail: DEFAULT_LOCALE }),
        );
      })
      .finally(() => {
        if (locale === next) reveal();
      });
  };

  localizeNativeDialogs();
  apply(getLocale());
  window.addEventListener(LOCALE_CHANGE_EVENT, (event) =>
    apply(normalizeLocale((event as CustomEvent<string>).detail)),
  );
  const syncPreference = () =>
    window.dispatchEvent(
      new CustomEvent(LOCALE_CHANGE_EVENT, { detail: getLocale() }),
    );
  // Notify mounted selectors as well as the runtime when another tab changes it.
  window.addEventListener("storage", (event) => {
    if (event.key === STORAGE_KEY || event.key === null) syncPreference();
  });
  // Another application changed it while this tab was in the background.
  const syncFromCookie = () => {
    if (document.visibilityState === "visible") syncPreference();
  };
  document.addEventListener("visibilitychange", syncFromCookie);
  window.addEventListener("focus", syncFromCookie);
  window.addEventListener("pageshow", syncFromCookie);
}
