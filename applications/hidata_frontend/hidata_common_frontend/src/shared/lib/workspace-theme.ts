import { ref } from "vue";
import {
  readStoredHomeTheme,
  writeStoredHomeTheme,
} from "@hidata/frontend-sdk/theme";
export const workspaceTheme = ref(readStoredHomeTheme());
export function toggleWorkspaceTheme() {
  workspaceTheme.value = workspaceTheme.value === "dark" ? "light" : "dark";
  writeStoredHomeTheme(workspaceTheme.value);
  window.dispatchEvent(new Event("hidata:theme-change"));
}
window.addEventListener("storage", () => {
  workspaceTheme.value = readStoredHomeTheme();
});
