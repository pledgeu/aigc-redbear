import {
  computed,
  defineComponent,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";
import { useRoute, useRouter, type LocationQueryRaw } from "vue-router";
import { logoutAuthSession } from "@/shared/api/auth";
import { reviewApi } from "@/features/project-review/api/project-review-api";
import {
  reviewMediaUrl,
  type ReviewUser,
  type ReviewProject,
  type ReviewDetail,
} from "@/features/project-review/model/review-data";
import ReviewFields from "./ui/ReviewFields.vue";

export default defineComponent({
  name: "ProjectReviewPage",
  components: { ReviewFields },
  setup() {
    const route = useRoute(),
      router = useRouter();
    const users = ref<ReviewUser[]>([]),
      owner = ref<ReviewUser>(),
      projects = ref<ReviewProject[]>([]),
      detail = ref<ReviewDetail>();
    const loading = ref(false),
      refreshing = ref(false),
      error = ref(""),
      syncError = ref(""),
      lastSynced = ref(""),
      search = ref(String(route.query.search || ""));
    const total = ref(0),
      hasMore = ref(false),
      detailTab = ref("assets");
    let controller: AbortController | undefined,
      disposed = false,
      timer: ReturnType<typeof setTimeout> | undefined;
    const page = computed(() =>
      Math.max(1, Math.floor(Number(route.query.page) || 1)),
    );
    const category = computed(() => String(route.query.category || ""));
    const categories = [
      {
        key: "canvas",
        label: "画布项目",
        icon: "◈",
        description: "画布、节点、连线、提示词和参数",
      },
    ];
    const categoryLabel = computed(
      () => categories.find((item) => item.key === category.value)?.label || "",
    );
    const detailTabs = [
      { key: "assets", label: "素材与结果" },
      { key: "tasks", label: "提示词与参数" },
    ];
    const navigate = (query: LocationQueryRaw) =>
      router.push({ path: "/project-review", query });
    function schedule() {
      clearTimeout(timer);
      if (!disposed)
        timer = setTimeout(() => {
          if (document.visibilityState === "visible") void load(true);
          else schedule();
        }, 30000);
    }
    async function load(background = false) {
      if (disposed || (background && (loading.value || refreshing.value)))
        return;
      controller?.abort();
      const active = new AbortController();
      controller = active;
      const timeout = setTimeout(() => active.abort(), 25000);
      loading.value = !background;
      refreshing.value = background;
      error.value = "";
      syncError.value = "";
      if (!background) {
        detail.value = undefined;
        projects.value = [];
        owner.value = undefined;
        detailTab.value = "assets";
      }
      try {
        const id = String(route.query.user || "");
        if (!id) {
          const data = await reviewApi<{ items: ReviewUser[]; total: number }>(
            `/api/project-review/users?page=${page.value}&search=${encodeURIComponent(String(route.query.search || ""))}`,
            active.signal,
          );
          if (controller !== active) return;
          users.value = data.items;
          total.value = data.total;
        } else {
          if (!/^\d+$/.test(id)) throw new Error("无效用户编号");
          const identity = await reviewApi<ReviewUser>(
            `/api/project-review/users/${id}`,
            active.signal,
          );
          if (controller !== active) return;
          owner.value = identity;
          if (category.value) {
            if (!categories.some((item) => item.key === category.value))
              throw new Error("未知项目分类");
            const query = new URLSearchParams({
              offset: String((page.value - 1) * 30),
              limit: "30",
            });
            if (route.query.project)
              query.set("project_id", String(route.query.project));
            const data = await reviewApi<
              ReviewDetail | { items: ReviewProject[]; total: number }
            >(
              `/api/project-review/users/${id}/projects/${category.value}?${query}`,
              active.signal,
            );
            if (controller !== active) return;
            if (route.query.project) detail.value = data as ReviewDetail;
            else {
              const list = data as { items: ReviewProject[]; total: number };
              projects.value = list.items;
              hasMore.value = page.value * 30 < list.total;
            }
          }
        }
        lastSynced.value = new Date().toLocaleTimeString("zh-CN");
      } catch (cause) {
        if (controller !== active || disposed) return;
        const message = active.signal.aborted
          ? "加载超时，请重新加载"
          : cause instanceof Error
            ? cause.message
            : "项目加载失败";
        if (background) syncError.value = message;
        else error.value = message;
      } finally {
        clearTimeout(timeout);
        if (controller === active && !disposed) {
          loading.value = false;
          refreshing.value = false;
          schedule();
        }
      }
    }
    const changePage = (delta: number) =>
      navigate({ ...route.query, page: String(page.value + delta) });
    const searchUsers = () => {
      if (String(route.query.search || "") === search.value && page.value === 1)
        void load();
      else void navigate({ search: search.value });
    };
    const openProject = (project: ReviewProject) =>
      navigate({
        user: String(owner.value?.id || ""),
        category: category.value,
        project: String(project.id),
      });
    const logout = async () => {
      await logoutAuthSession();
      await router.replace("/login");
    };
    watch(
      () => route.fullPath,
      () => void load(),
    );
    onMounted(() => {
      document.title = "用户项目总览";
      void load();
    });
    onBeforeUnmount(() => {
      disposed = true;
      controller?.abort();
      clearTimeout(timer);
    });
    return {
      users,
      owner,
      projects,
      detail,
      loading,
      refreshing,
      error,
      syncError,
      lastSynced,
      search,
      total,
      hasMore,
      detailTab,
      detailTabs,
      page,
      category,
      categories,
      categoryLabel,
      navigate,
      changePage,
      searchUsers,
      openProject,
      logout,
      load,
      detailCount: (value: unknown) =>
        Array.isArray(value) ? value.length : 0,
      canvasMediaThumbnailUrl: reviewMediaUrl,
    };
  },
});
