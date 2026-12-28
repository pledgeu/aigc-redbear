/**
 * Site-wide language selection.
 *
 * Chinese is the source language and the default. The other languages are
 * applied to the rendered page from dictionaries that load on demand, so a
 * visitor who keeps Chinese downloads none of them.
 */
import { createDomLocalizer, type DomLocalizer } from "./i18n/dom-localizer";
import {
  createTranslator,
  type PhraseTable,
  type Translator,
} from "./i18n/translator";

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
/**
 * Each dictionary becomes its own script chunk, so it is cached and served
 * exactly like the rest of an application's code.
 */
const dictionaryLoaders: Record<TranslatedLocale, () => Promise<PhraseTable>> =
  {
    "en-US": () =>
      import("./i18n/locales/en-US.json").then((module) => module.default),
    "ja-JP": () =>
      import("./i18n/locales/ja-JP.json").then((module) => module.default),
    "ko-KR": () =>
      import("./i18n/locales/ko-KR.json").then((module) => module.default),
    "id-ID": () =>
      import("./i18n/locales/id-ID.json").then((module) => module.default),
    "th-TH": () =>
      import("./i18n/locales/th-TH.json").then((module) => module.default),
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

// Only share preferences across subdomains explicitly configured by the operator.
function sharedCookieDomain(): string {
  const host = globalThis.location?.hostname || "";
  const domain = import.meta.env.VITE_LOCALE_COOKIE_DOMAIN?.trim().toLowerCase().replace(/^\./, "");
  if (!domain || !host) return "";
  return host === domain || host.endsWith("." + domain) ? domain : "";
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

function loadTranslator(locale: TranslatedLocale, overrides?: PhraseTable): Promise<Translator> {
  let pending = translators.get(locale);
  if (!pending) {
    pending = dictionaryLoaders[locale]().then((table) =>
      createTranslator(overrides ? { ...table, ...overrides } : table, locale),
    );
    // A failed download can be retried on the next selection.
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

/** An opt-in, per-language first screen. Other applications use the full catalog directly. */
export interface FirstScreenLocalization {
  load(locale: TranslatedLocale): Promise<PhraseTable>;
  ready(): Promise<void>;
}

export function installFrontendLocalization(firstScreen?: FirstScreenLocalization) {
  if (
    installed ||
    typeof window === "undefined" ||
    typeof document === "undefined"
  )
    return;
  installed = true;
  const root = document.documentElement;
  const localizer: DomLocalizer = createDomLocalizer(document);
  let locale: FrontendLocale | null = null;
  let pendingTimer = 0;
  let revision = 0;
  let partial = false;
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
    if (!next || (next === locale && !partial)) return;
    const initial = locale === null;
    const version = ++revision;
    partial = false;
    locale = next;

    if (next === DEFAULT_LOCALE) {
      activeTranslator = null;
      localizer.setTranslator(null);
      markLanguage(DEFAULT_LOCALE);
      reveal();
      return;
    }
    if (initial) {
      markLanguage(DEFAULT_LOCALE);
      root.setAttribute(PENDING_ATTRIBUTE, "");
      pendingTimer = window.setTimeout(reveal, PENDING_TIMEOUT_MS);
    }
    const display = (translator: Translator) => {
      activeTranslator = translator;
      localizer.setTranslator(translator);
      markLanguage(next);
      reveal();
    };
    const load = async () => {
      let preview: PhraseTable | undefined;
      if (firstScreen && !translators.has(next)) {
        preview = await firstScreen.load(next).catch(() => undefined);
        if (revision !== version) return;
        if (preview) {
          display(createTranslator(preview, next));
          if (initial) await firstScreen.ready();
          if (revision !== version) return;
        }
      }
      try {
        const translator = await loadTranslator(next, preview);
        if (revision === version) display(translator);
      } catch {
        if (revision !== version) return;
        if (preview) {
          // Retain usable navigation while offline. The next preference sync
          // or online event will retry the complete catalog.
          partial = true;
          return;
        }
        activeTranslator = null;
        localizer.setTranslator(null);
        markLanguage(DEFAULT_LOCALE);
        reveal();
        window.dispatchEvent(
          new CustomEvent(LOCALE_CHANGE_EVENT, { detail: DEFAULT_LOCALE }),
        );
      }
    };
    void load();
  };

  localizeNativeDialogs();
  apply(getLocale());
  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", () => localizer.start(), {
      once: true,
    });
  else localizer.start();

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
  if (firstScreen) window.addEventListener("online", () => {
    if (partial) syncPreference();
  });
  window.addEventListener("focus", syncFromCookie);
  window.addEventListener("pageshow", syncFromCookie);
}
