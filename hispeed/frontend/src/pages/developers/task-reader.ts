import { ref, shallowRef, watch } from "vue";
import { api, ApiError, humanError, isTerminal, type Generation } from "./api";
import { nextTaskPollDelay, retryableReadFailure, taskPollingHint } from "./polling";

export function useTaskReader(
  identity: () => [string, string],
  accepted?: () => { app: string; task: Generation } | null,
) {
  const task = shallowRef<Generation | null>(null);
  const problem = ref(""),
    loading = ref(false);
  let retry: (() => void) | undefined;
  watch(
    identity,
    async ([app, id], previous, clean) => {
      let live = true,
        inFlight = false,
        retryAt = 0,
        timer = 0,
        failures = 0;
      const controller = new AbortController();
      // Hidden tabs poll less often. When the tab becomes visible, only
      // recover the extra background delay, never a server's Retry-After.
      let dueAt: number | null = null;
      let hiddenDueAt = 0;
      function armPoll(now: number) {
        if (!live || dueAt === null) return;
        window.clearTimeout(timer);
        const due = document.hidden ? hiddenDueAt : dueAt;
        timer = window.setTimeout(poll, Math.max(0, due - now));
      }
      function onVisibility() {
        armPoll(Date.now());
      }
      function schedule(result: Generation) {
        const now = Date.now();
        retryAt = now + taskPollingHint(result);
        dueAt = now + nextTaskPollDelay(result);
        hiddenDueAt = now + nextTaskPollDelay(result, true);
        armPoll(now);
      }
      clean(() => {
        retry = undefined;
        document.removeEventListener?.("visibilitychange", onVisibility);
        live = false;
        window.clearTimeout(timer);
        controller.abort();
      });
      problem.value = "";
      const sameTask = previous?.[0] === app && previous?.[1] === id;
      const seed = accepted?.();
      task.value = sameTask
        ? task.value
        : seed?.app === app && seed.task.task_id === id
          ? seed.task
          : null;
      loading.value = !!(app && id);
      if (!app || !id) return;
      document.addEventListener?.("visibilitychange", onVisibility);
      retry = () => {
        if (!live || inFlight || Date.now() < retryAt) return;
        window.clearTimeout(timer);
        problem.value = "";
        loading.value = true;
        void poll();
      };
      async function poll() {
        dueAt = null;
        inFlight = true;
        try {
          const result = await api.task(app, id, controller.signal);
          if (!live) return;
          task.value = result;
          problem.value = "";
          failures = 0;
          if (!isTerminal(result.status)) schedule(result);
        } catch (e) {
          if (!live) return;
          problem.value = humanError(e);
          if (!(e instanceof ApiError) || retryableReadFailure(e.status)) {
            const hint = e instanceof ApiError ? e.retryAfterMs ?? 0 : 0;
            retryAt = Date.now() + hint;
            timer = window.setTimeout(
              poll,
              Math.max(
                hint,
                Math.min(30000, 2500 * 2 ** ++failures),
              ),
            );
          }
        } finally {
          inFlight = false;
          if (live) loading.value = false;
        }
      }
      if (!sameTask && task.value) {
        loading.value = false;
        if (!isTerminal(task.value.status)) schedule(task.value);
      } else await poll();
    },
    { immediate: true },
  );
  return {
    task,
    problem,
    loading,
    retry: () => retry?.(),
  };
}
