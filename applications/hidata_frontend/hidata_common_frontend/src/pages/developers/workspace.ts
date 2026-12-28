import {
  computed,
  inject,
  ref,
  shallowRef,
  watch,
  type InjectionKey,
} from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, humanError } from "./api";
import { getCachedUser } from "@/shared/api/auth";

/** Discard responses when an account, application or filter changes in flight. */
export function useResource<T>(
  query: () => (() => Promise<T>) | null,
  options: { keepDataOnRefresh?: boolean } = {},
) {
  const version = ref(0);
  const data = shallowRef<T | null>(null);
  const error = ref("");
  const loading = ref(false);
  watch(
    [query, version],
    async ([read], previous, clean) => {
      let current = true;
      clean(() => {
        current = false;
      });
      if (!options.keepDataOnRefresh || !read || read !== previous?.[0])
        data.value = null;
      error.value = "";
      loading.value = !!read;
      if (!read) return;
      try {
        const result = await read();
        if (current) data.value = result;
      } catch (cause) {
        if (current) error.value = humanError(cause);
      } finally {
        if (current) loading.value = false;
      }
    },
    { immediate: true },
  );
  return {
    data,
    error,
    loading,
    refresh: () => {
      version.value++;
    },
  };
}

export type ConsoleThemeMode = "dark";

export function createWorkspace() {
  const preferenceKey = `hidata.developers.ui.v1.${getCachedUser()?.id ?? "anonymous"}`;
  const preferences = ref({
    intent: "create",
    quickHidden: false,
    bannerHidden: false,
    theme: "dark" as ConsoleThemeMode,
    applicationId: "",
    favorites: [] as string[],
  });
  const preferenceError = ref("");
  try {
    const saved = JSON.parse(localStorage.getItem(preferenceKey) || "{}");
    preferences.value = {
      intent: saved.intent === "api" ? "api" : "create",
      quickHidden: saved.quickHidden === true,
      bannerHidden: saved.bannerHidden === true,
      theme: "dark",
      applicationId:
        typeof saved.applicationId === "string" ? saved.applicationId : "",
      favorites: Array.isArray(saved.favorites)
        ? saved.favorites
            .filter((id: unknown) => typeof id === "string")
            .slice(0, 500)
        : [],
    };
  } catch {
    /* Browser storage is optional. */
  }
  const resolvedTheme = computed(() => "dark" as const);
  watch(
    preferences,
    (value) => {
      try {
        localStorage.setItem(preferenceKey, JSON.stringify(value));
      } catch {
        preferenceError.value = "浏览器无法保存偏好，本次操作仍有效。";
      }
    },
    { deep: true },
  );
  function toggleFavorite(id: string) {
    const ids = preferences.value.favorites;
    preferences.value.favorites = ids.includes(id)
      ? ids.filter((item) => item !== id)
      : [...ids, id].slice(-500);
  }
  const route = useRoute();
  const router = useRouter();
  const catalog = useResource(() => api.models);
  const applications = useResource(() => api.apps);
  const wallet = useResource(() => api.balance);
  const entitlement = useResource(() => api.entitlement);
  const models = computed(() => catalog.data.value?.items ?? []);
  const apps = computed(() => applications.data.value?.items ?? []);
  const selectionError = ref("");
  const resolvingTask = ref(false);
  const active = computed(() => {
    if (selectionError.value || resolvingTask.value) return undefined;
    return apps.value.find((app) => app.id === preferences.value.applicationId);
  });
  watch(
    [() => route.query.app, () => applications.data.value],
    ([requested, data]) => {
      if (!data) return;
      if (typeof requested === "string") {
        const owned = data.items.some((app) => app.id === requested);
        selectionError.value = owned
          ? ""
          : "当前账号无法访问此应用，请选择其他应用。";
        preferences.value.applicationId = owned ? requested : "";
        void router.replace({
          name: route.name!,
          params: route.params,
          query: { ...route.query, app: undefined },
          hash: route.hash,
        });
      } else if (
        !selectionError.value &&
        !data.items.some((app) => app.id === preferences.value.applicationId)
      ) {
        preferences.value.applicationId = data.items[0]?.id || "";
      }
    },
    { immediate: true },
  );
  watch(
    [
      () => route.params.taskId || route.query.reuse,
      () => applications.data.value,
    ],
    async ([taskId, data], _previous, clean) => {
      let current = true;
      clean(() => {
        current = false;
      });
      if (!data || typeof taskId !== "string" || !taskId) {
        resolvingTask.value = false;
        return;
      }
      resolvingTask.value = true;
      try {
        const context = await api.taskContext(taskId);
        if (!current) return;
        if (!data.items.some((app) => app.id === context.application_id))
          throw new Error("当前账号无法访问此任务。");
        selectionError.value = "";
        preferences.value.applicationId = context.application_id;
      } catch (cause) {
        if (current) selectionError.value = humanError(cause);
      } finally {
        if (current) resolvingTask.value = false;
      }
    },
    { immediate: true },
  );
  const usage = useResource(() => {
    const id = active.value?.id;
    return id ? () => api.usage(id) : null;
  });
  function go(
    name: string,
    params: Record<string, string> = {},
    query: Record<string, string> = {},
  ) {
    return {
      name,
      params,
      query,
    };
  }
  const applicationSelection = ref(0);
  function selectApp(id: string) {
    applicationSelection.value++;
    selectionError.value = "";
    preferences.value.applicationId = id;
    return router.replace({
      name: route.name,
      params:
        route.name === "developer-history" ? { taskId: "" } : route.params,
      query: { ...route.query, app: undefined, reuse: undefined },
    });
  }
  return {
    catalog,
    preferences,
    preferenceError,
    resolvedTheme,
    toggleFavorite,
    models,
    applications,
    apps,
    active,
    wallet,
    entitlement,
    usage,
    go,
    selectApp,
    applicationSelection,
    selectionError,
  };
}
export const workspaceKey: InjectionKey<ReturnType<typeof createWorkspace>> =
  Symbol("developer-workspace");
export function useWorkspace() {
  const context = inject(workspaceKey);
  if (!context) throw new Error("Developer workspace is missing");
  return context;
}
