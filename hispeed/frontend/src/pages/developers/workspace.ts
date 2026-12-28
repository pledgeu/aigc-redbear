import {
  computed,
  inject,
  onMounted,
  onUnmounted,
  ref,
  shallowRef,
  watch,
  type InjectionKey,
} from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, humanError } from "./api";
import { getCachedUser } from "@/shared/api/auth";
import { isMediaModel, modelTitle, customerModelId } from "./model-access";
import { groupUsage } from "./dashboard-data";
import { syncSharedWallet } from "./shared-wallet";

/** Discard responses when an account, application or filter changes in flight. */
export function useResource<T>(
  query: () => ((signal: AbortSignal) => Promise<T>) | null,
  options: { keepDataOnRefresh?: boolean } = {},
) {
  const version = ref(0);
  const data = shallowRef<T | null>(null);
  const error = ref("");
  const failure = shallowRef<unknown>(null);
  const loading = ref(false);
  let refreshPending = false;
  watch(
    [query, version],
    async ([read], previous, clean) => {
      let current = true;
      refreshPending = false;
      const controller = new AbortController();
      clean(() => {
        current = false;
        controller.abort();
      });
      if (!options.keepDataOnRefresh || !read || read !== previous?.[0])
        data.value = null;
      error.value = "";
      failure.value = null;
      loading.value = !!read;
      if (!read) return;
      try {
        const result = await read(controller.signal);
        if (current) {
          data.value = result;
          // Only follow a successful read. Failures belong to the caller's
          // retry policy, which may require backoff or renewed credentials.
          if (refreshPending) version.value++;
        }
      } catch (cause) {
        if (current) {
          failure.value = cause;
          error.value = humanError(cause);
        }
      } finally {
        if (current) loading.value = false;
      }
    },
    { immediate: true },
  );
  return {
    data,
    error,
    failure,
    loading,
    refresh: () => {
      // Keep the in-flight snapshot and read once more for changes that
      // happened during the request (including wallet settlements).
      if (loading.value && options.keepDataOnRefresh) refreshPending = true;
      else version.value++;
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
            .map(customerModelId)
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
  const visibleIds = computed(() =>
    new Set(catalog.data.value?.items.map((model) => model.id)),
  );
  const applications = useResource(() => api.apps);
  const wallet = useResource(() => api.balance, { keepDataOnRefresh: true });
  let stopWalletSync: (() => void) | undefined;
  onMounted(() => {
    stopWalletSync = syncSharedWallet(wallet.refresh);
  });
  onUnmounted(() => stopWalletSync?.());
  const entitlement = useResource(() => api.entitlement, { keepDataOnRefresh: true });
  const models = computed(() =>
    (catalog.data.value?.items ?? [])
      .filter(isMediaModel)
      .map((model) => ({ ...model, name: modelTitle(model) })),
  );
  const favoriteModels = computed(() =>
    models.value.filter((model) => preferences.value.favorites.includes(model.id)),
  );
  const apps = computed(() => applications.data.value?.items ?? []);
  const applicationError = ref("");
  const taskError = ref("");
  const applicationSelection = ref(0);
  const selectionError = computed(() => taskError.value || applicationError.value);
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
        applicationError.value = owned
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
        !applicationError.value &&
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
      const controller = new AbortController();
      clean(() => {
        current = false;
        controller.abort();
      });
      taskError.value = "";
      if (!data || typeof taskId !== "string" || !taskId) {
        resolvingTask.value = false;
        return;
      }
      resolvingTask.value = true;
      // A manual app switch can start before the router has finished its
      // session check and removed the old task ID from the URL.
      const selection = applicationSelection.value;
      const isCurrent = () => current && selection === applicationSelection.value;
      try {
        const context = await api.taskContext(taskId, controller.signal);
        if (!isCurrent()) return;
        if (!data.items.some((app) => app.id === context.application_id))
          throw new Error("当前账号无法访问此任务。");
        applicationError.value = "";
        preferences.value.applicationId = context.application_id;
      } catch (cause) {
        if (isCurrent()) taskError.value = humanError(cause);
      } finally {
        if (isCurrent()) resolvingTask.value = false;
      }
    },
    { immediate: true },
  );
  const usageQuery = computed(() => {
    const id = active.value?.id;
    return id ? (signal: AbortSignal) => api.usage(id, 30, signal) : null;
  });
  const usage = useResource(() => usageQuery.value, { keepDataOnRefresh: true });
  const usageRows = computed(() => {
    const report = usage.data.value;
    return groupUsage(report?.models ?? report?.top_models ?? [], visibleIds.value)
      .sort((a, b) => b.request_count - a.request_count)
      .slice(0, 10);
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
  function selectApp(id: string) {
    applicationSelection.value++;
    applicationError.value = "";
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
    visibleIds,
    favoriteModels,
    applications,
    apps,
    active,
    wallet,
    entitlement,
    usage,
    usageRows,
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
