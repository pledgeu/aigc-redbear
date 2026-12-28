export const HOME_THEME_KEY = "hidataai.home.theme.v1";
export const SIDEBAR_COLLAPSED_KEY = "hidataai.home.sidebar-collapsed.v1";

function readPreference(name) {
  if (typeof document !== "undefined") {
    try {
      const prefix = `${encodeURIComponent(name)}=`;
      const cookie = document.cookie
        .split(";")
        .map((part) => part.trim())
        .find((part) => part.startsWith(prefix));
      if (cookie) return decodeURIComponent(cookie.slice(prefix.length));
    } catch {
      /* A malformed or blocked cookie must not prevent rendering. */
    }
  }
  try {
    return globalThis.localStorage?.getItem(name) || "";
  } catch {
    return "";
  }
}
function writePreference(name, value) {
  try {
    globalThis.localStorage?.setItem(name, value);
  } catch {
    /* Privacy mode may block storage. */
  }
  if (typeof document === "undefined") return;
  try {
    const secure = globalThis.location?.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${encodeURIComponent(name)}=${encodeURIComponent(value)}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
  } catch {
    /* Preferences remain usable for this mounted page. */
  }
}
export const readStoredHomeTheme = () =>
  readPreference(HOME_THEME_KEY) === "dark" ? "dark" : "light";
export const writeStoredHomeTheme = (theme) =>
  writePreference(HOME_THEME_KEY, theme === "dark" ? "dark" : "light");
export const readStoredSidebarCollapsed = () =>
  readPreference(SIDEBAR_COLLAPSED_KEY) === "1";
export const writeStoredSidebarCollapsed = (collapsed) =>
  writePreference(SIDEBAR_COLLAPSED_KEY, collapsed ? "1" : "0");
