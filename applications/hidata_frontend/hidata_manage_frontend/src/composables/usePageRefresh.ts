import { onActivated, onBeforeUnmount, onDeactivated, onMounted, watch, type Ref } from "vue";

/** Pages own the first read. A cached or hidden page resumes only when its data is due. */
export function usePageRefresh(
  intervalMs: number,
  loading: Readonly<Ref<boolean>>,
  refresh: () => void,
) {
  let active = false;
  let timer: number | undefined;
  let due = Date.now() + intervalMs;

  function schedule() {
    window.clearTimeout(timer);
    if (!active || document.hidden || loading.value) return;
    timer = window.setTimeout(() => {
      if (!active || document.hidden || loading.value) return;
      due = Date.now() + intervalMs;
      refresh();
      schedule();
    }, Math.max(0, due - Date.now()));
  }

  // Manual refreshes, searches and pagination start a fresh interval too.
  watch(loading, (busy) => {
    if (!busy) due = Date.now() + intervalMs;
    schedule();
  }, { flush: "sync" });

  function start() {
    if (active) return;
    active = true;
    document.addEventListener("visibilitychange", schedule);
    schedule();
  }
  function stop() {
    active = false;
    document.removeEventListener("visibilitychange", schedule);
    window.clearTimeout(timer);
  }
  onMounted(start);
  onActivated(start);
  onDeactivated(stop);
  onBeforeUnmount(stop);
}
