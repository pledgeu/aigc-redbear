import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from "vue";

export type FetchItems<T, Summary = never> = (params: {
  page: number;
  pageSize: number;
  keyword: string;
  signal?: AbortSignal;
}) => Promise<{ items: T[]; total: number; summary?: Summary }>;

export interface ToastState {
  kind: "info" | "warn";
  text: string;
}

export interface ToastStateHolder {
  toast: import("vue").Ref<ToastState | null>;
  show: (kind: ToastState["kind"], text: string) => void;
}

/** 轻量可复用的管理列表加载/分页/空态逻辑 */
export function useAdminList<T, Summary = never>(
  fetchItems: FetchItems<T, Summary>,
  initialPageSize = 20,
) {
  const rows = ref<T[]>([]);
  const summary = shallowRef<Summary>();
  const total = ref(0);
  const page = ref(1);
  const keyword = ref("");
  const loading = ref(false);
  const notFound = ref(false); // 接口尚未实现（后端 404）
  const error = ref("");
  const pageSize = initialPageSize;
  let loadVersion = 0; // 请求版本号，用于丢弃过期响应，避免快速切换/翻页乱序覆盖
  let activeController: AbortController | null = null;

  const totalPages = computed(() =>
    Math.max(1, Math.ceil(total.value / pageSize)),
  );

  async function load() {
    activeController?.abort();
    activeController = new AbortController();
    const requestVersion = ++loadVersion;
    loading.value = true;
    error.value = "";
    notFound.value = false;
    try {
      const data = await fetchItems({
        page: page.value,
        pageSize,
        keyword: keyword.value.trim(),
        signal: activeController.signal,
      });
      if (requestVersion !== loadVersion) return; // 已发起更新的请求，丢弃过期结果
      rows.value = data.items;
      total.value = data.total;
      summary.value = data.summary;
    } catch (err) {
      if (requestVersion !== loadVersion) return;
      if (isNotFound(err)) {
        notFound.value = true;
      } else {
        error.value = err instanceof Error ? err.message : "加载失败";
      }
    } finally {
      if (requestVersion === loadVersion) loading.value = false;
    }
  }

  function search() {
    page.value = 1;
    void load();
  }

  function changePage(next: number) {
    if (next < 1 || next > totalPages.value || next === page.value) return;
    page.value = next;
    void load();
  }

  onMounted(() => void load());
  onBeforeUnmount(() => activeController?.abort());

  return {
    rows,
    summary,
    total,
    totalPages,
    page,
    keyword,
    loading,
    notFound,
    error,
    search,
    changePage,
    refresh: load,
  };
}

export function isNotFound(err: unknown): boolean {
  return (
    !!err &&
    typeof err === "object" &&
    "isNotFound" in err &&
    (err as { isNotFound: boolean }).isNotFound
  );
}

/** 表示后端接口尚未实现 */
export function notFoundError(): Error & { isNotFound: true } {
  return Object.assign(new Error("接口待后端实现"), {
    isNotFound: true as const,
  });
}

/** 简易顶部提示 */
export function useAdminToast(): ToastStateHolder {
  const toast = ref<ToastState | null>(null);
  let timer: ReturnType<typeof setTimeout> | null = null;
  function show(kind: ToastState["kind"], text: string) {
    toast.value = { kind, text };
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      toast.value = null;
    }, 3000);
  }
  return { toast, show };
}
