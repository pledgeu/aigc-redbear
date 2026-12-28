import { ref, shallowRef, watch } from "vue";
import { api, ApiError, humanError, isTerminal, type Generation } from "./api";
import { nextTaskPollDelay } from "./polling";

export function useTaskReader(
  identity: () => [string, string],
  accepted?: () => { app: string; task: Generation } | null,
) {
  const task = shallowRef<Generation | null>(null);
  const problem = ref(""),
    loading = ref(false),
    version = ref(0);
  watch(
    [identity, version],
    async ([[app, id]], previous, clean) => {
      let live = true,
        timer = 0,
        failures = 0;
      const controller = new AbortController();
      clean(() => {
        live = false;
        window.clearTimeout(timer);
        controller.abort();
      });
      problem.value = "";
      const sameTask = previous?.[0]?.[0] === app && previous?.[0]?.[1] === id;
      const seed = accepted?.();
      task.value = sameTask
        ? task.value
        : seed?.app === app && seed.task.task_id === id
          ? seed.task
          : null;
      loading.value = !!(app && id);
      if (!app || !id) return;
      async function poll() {
        try {
          const result = await api.task(app, id, controller.signal);
          if (!live) return;
          task.value = result;
          problem.value = "";
          failures = 0;
          if (!isTerminal(result.status))
            timer = window.setTimeout(
              poll,
              nextTaskPollDelay(result, document.hidden),
            );
        } catch (e) {
          if (!live) return;
          problem.value = humanError(e);
          if (!(e instanceof ApiError) || e.status === 429 || e.status >= 500) {
            timer = window.setTimeout(
              poll,
              Math.max(
                e instanceof ApiError ? e.retryAfterMs : 0,
                Math.min(30000, 2500 * 2 ** ++failures),
              ),
            );
          }
        } finally {
          if (live) loading.value = false;
        }
      }
      if (!sameTask && task.value) {
        loading.value = false;
        if (!isTerminal(task.value.status)) {
          timer = window.setTimeout(
            poll,
            nextTaskPollDelay(task.value, document.hidden),
          );
        }
      } else await poll();
    },
    { immediate: true },
  );
  return {
    task,
    problem,
    loading,
    retry: () => {
      version.value++;
    },
  };
}
