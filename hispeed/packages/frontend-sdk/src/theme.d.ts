export const HOME_THEME_KEY: "hidataai.home.theme.v1";
export const SIDEBAR_COLLAPSED_KEY: "hidataai.home.sidebar-collapsed.v1";

export function readStoredHomeTheme(): "light" | "dark";
export function writeStoredHomeTheme(theme: "light" | "dark"): void;
export function readStoredSidebarCollapsed(): boolean;
export function writeStoredSidebarCollapsed(collapsed: boolean): void;
