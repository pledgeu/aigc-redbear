import { defineComponent, onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ElIcon, ElMessage } from "element-plus";
import { ArrowLeft, Headset } from "@element-plus/icons-vue";
import { frontendEnvironment, mockEnabled } from "@/shared/config/runtime";
import { getCachedUser, hasAuthSession } from "@/shared/api/auth";
import { useHomeTheme } from "@/shared/lib/use-home-theme";
import {
  PROJECT_PAGE_SIZE,
  listProjects,
  prefetchProject as prefetch,
  deleteProject as removeProject,
} from "@/features/project-library/api/project-api";
import {
  readProjectCache,
  type ProjectSummary,
} from "@/features/project-library/model/project-list";
const HOME_CACHE = "hidataai.home.cache.v1";
const PROJECT_CACHE = "hidataai.projects.cache.v1";
export default defineComponent({
  name: "ProjectsPage",
  components: { ElIcon, ArrowLeft, Headset },
  setup() {
    const router = useRouter();
    const theme = useHomeTheme();
    const projects = ref<ProjectSummary[]>([]),
      loading = ref(false),
      errorMessage = ref(""),
      deletingId = ref("");
    let active = true;
    const cacheKey = (prefix: string) => {
      const id = Number(getCachedUser()?.id || 0);
      return !mockEnabled && id > 0
        ? `${prefix}.${frontendEnvironment.environment}.${id}`
        : "";
    };
    function persist() {
      const key = cacheKey(PROJECT_CACHE);
      if (!key) return;
      try {
        sessionStorage.setItem(
          key,
          JSON.stringify({ cachedAt: Date.now(), projects: projects.value }),
        );
        sessionStorage.removeItem(cacheKey(HOME_CACHE));
      } catch {
        /* Storage availability does not affect the live list. */
      }
    }
    function restore() {
      if (mockEnabled) return;
      try {
        projects.value = readProjectCache(
          sessionStorage.getItem(cacheKey(PROJECT_CACHE)),
          30 * 60_000,
        );
        if (!projects.value.length)
          projects.value = readProjectCache(
            sessionStorage.getItem(cacheKey(HOME_CACHE)),
            24 * 60 * 60_000,
            Date.now(),
            "recentTasks",
          );
      } catch {
        /* Load the live list when storage is blocked. */
      }
    }
    async function loadProjects() {
      if (loading.value) return;
      loading.value = true;
      errorMessage.value = "";
      try {
        const rows = await listProjects();
        if (!active) return;
        projects.value = rows;
        persist();
      } catch (error) {
        if (active)
          errorMessage.value = `${projects.value.length ? "当前显示缓存项目，最新列表同步失败：" : ""}${error instanceof Error ? error.message : "项目列表加载失败"}`;
      } finally {
        if (active) loading.value = false;
      }
    }
    function createProject() {
      for (const key of [
        "hidataai.canvas.home-handoff.v1",
        "hidataai.canvas.draft.v1",
      ]) {
        try {
          localStorage.removeItem(key);
        } catch {
          /* Canvas also validates its own drafts. */
        }
      }
      const id = getCachedUser()?.id;
      if (id) {
        try {
          localStorage.removeItem(`hidataai.canvas.draft.v1.${id}`);
        } catch {}
      }
      void router.push({ path: "/canvas", query: { new: String(Date.now()) } });
    }
    function prefetchProject(project: ProjectSummary) {
      prefetch(String(project.id));
    }
    function openProject(project: ProjectSummary) {
      if (deletingId.value === String(project.id)) return;
      prefetchProject(project);
      void router.push(`/canvas/${encodeURIComponent(String(project.id))}`);
    }
    async function deleteProject(project: ProjectSummary) {
      if (deletingId.value) return;
      if (
        !window.confirm(
          `确定删除「${project.title?.trim() || "未命名项目"}」吗？`,
        )
      )
        return;
      if (!hasAuthSession() && !mockEnabled) {
        ElMessage.warning("请先登录");
        return;
      }
      deletingId.value = String(project.id);
      try {
        await removeProject(project);
        if (!active) return;
        projects.value = projects.value.filter(
          (item) => String(item.id) !== String(project.id),
        );
        persist();
        ElMessage.success(mockEnabled ? "本地演示项目已删除" : "项目已删除");
      } catch (error) {
        if (active)
          ElMessage.error(
            error instanceof Error ? error.message : "删除项目失败",
          );
      } finally {
        if (active) deletingId.value = "";
      }
    }
    function projectPreview(project: ProjectSummary) {
      const url = String(project.preview_url || "").trim();
      if (
        !url ||
        project.preview_type === "audio" ||
        project.preview_type === "music"
      )
        return "";
      if (project.preview_type === "video")
        return url.includes("/api/upload/content/")
          ? `${url}${url.includes("?") ? "&" : "?"}thumbnail=true`
          : `/api/upload/thumbnail?url=${encodeURIComponent(url)}`;
      return url.includes("/api/upload/content/") && !/[?&]thumbnail=/.test(url)
        ? `${url}${url.includes("?") ? "&" : "?"}thumbnail=true`
        : url;
    }
    function formatUpdatedAt(value?: string) {
      const date = new Date(value || "");
      return Number.isNaN(date.getTime())
        ? "最近更新"
        : `更新于 ${date.toLocaleDateString("zh-CN", { year: "numeric", month: "short", day: "numeric" })}`;
    }
    restore();
    onMounted(() => void loadProjects());
    onBeforeUnmount(() => {
      active = false;
    });
    return {
      theme,
      mockEnabled,
      PROJECT_PAGE_SIZE,
      projects,
      loading,
      errorMessage,
      deletingId,
      loadProjects,
      createProject,
      prefetchProject,
      openProject,
      deleteProject,
      projectPreview,
      formatUpdatedAt,
    };
  },
});
