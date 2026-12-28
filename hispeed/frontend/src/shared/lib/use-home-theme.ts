import { onBeforeUnmount, onMounted, readonly, ref } from "vue";
import { readStoredHomeTheme } from "@hidata/frontend-sdk/theme";
/** Follow the creator preference without mutating global styles on other pages. */
export function useHomeTheme() {
  const theme = ref(readStoredHomeTheme());
  const sync = () => {
    theme.value = readStoredHomeTheme();
  };
  const onVisibility = () => {
    if (!document.hidden) sync();
  };
  onMounted(() => {
    sync();
    window.addEventListener("storage", sync);
    window.addEventListener("hidata:theme-change", sync);
    window.addEventListener("focus", sync);
    document.addEventListener("visibilitychange", onVisibility);
  });
  onBeforeUnmount(() => {
    window.removeEventListener("storage", sync);
    window.removeEventListener("hidata:theme-change", sync);
    window.removeEventListener("focus", sync);
    document.removeEventListener("visibilitychange", onVisibility);
  });
  return readonly(theme);
}
