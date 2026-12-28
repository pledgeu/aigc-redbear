<template>
  <section class="activity-section" aria-label="请求与使用记录">
    <div class="activity-heading">
      <h2 v-if="embedded">请求</h2>
      <h1 v-else>请求</h1>
      <div class="activity-controls">
        <select v-model="source" aria-label="按来源筛选">
          <option value="">全部来源</option>
          <option value="api">仅显示 API 请求</option>
          <option value="playground">仅在线体验</option>
        </select>
        <select v-model="model" aria-label="按模型筛选">
          <option value="">所有模型</option>
          <option
            v-if="model && !models.some((item) => item.id === model)"
            :value="model"
          >
            {{ visibleIds.has(model) ? model : "其他模型" }}
          </option>
          <option v-for="item in models" :key="item.id" :value="item.id">
            {{ item.name }}
          </option>
        </select>
        <select v-model="status" aria-label="按状态筛选">
          <option value="">所有状态</option>
          <option
            v-for="(label, value) in statuses"
            :key="value"
            :value="value"
          >
            {{ label }}
          </option>
        </select>
        <select
          v-if="capabilities.archive"
          v-model="archived"
          aria-label="请求列表范围"
        >
          <option :value="false">当前请求</option>
          <option :value="true">回收站</option>
        </select>
        <button
          v-if="capabilities.task_search"
          class="dev-icon-button"
          :aria-pressed="searchOpen"
          aria-label="搜索任务 ID"
          title="搜索任务 ID"
          @click="toggleSearch"
        >
          <Search />
        </button>
        <button
          class="dev-icon-button"
          :aria-pressed="multi"
          :disabled="busy"
          aria-label="多选请求"
          title="多选"
          @click="toggleMulti"
        >
          <Select />
        </button>
        <button
          class="dev-icon-button"
          :disabled="loading"
          aria-label="刷新列表"
          title="刷新列表"
          @click="refresh"
        >
          <Refresh />
        </button>
      </div>
    </div>

    <form
      v-if="searchOpen"
      class="activity-search"
      @submit.prevent="applySearch"
    >
      <label
        ><span>任务 ID</span
        ><input
          v-model.trim="taskDraft"
          maxlength="64"
          placeholder="输入完整或部分任务 ID"
          aria-label="任务 ID 搜索内容"
      /></label>
      <button class="dev-action sm" type="submit">搜索</button>
      <button class="dev-action sm" type="button" @click="clearSearch">
        清空
      </button>
    </form>
    <div
      v-if="model || status || source || taskId"
      class="activity-filter-summary"
    >
      <span
        >当前筛选：{{ model ? (visibleIds.has(model) ? model : "其他模型") : "所有模型" }} ·
        {{ statuses[status] || "所有状态"
        }}{{
          source === "playground"
            ? " · 仅在线体验"
            : source === "api"
              ? " · 仅 API"
              : ""
        }}{{ taskId ? " · ID 包含 " + taskId : "" }}</span
      >
      <button class="dev-link" @click="clearFilters">清除筛选</button>
    </div>
    <div v-if="multi" class="activity-bulk">
      <label
        ><input
          type="checkbox"
          :checked="allSelected"
          :indeterminate="selected.length > 0 && !allSelected"
          :disabled="!selectable.length || busy"
          @change="selectAll"
        />全选本页已结束请求</label
      >
      <span>已选择 {{ selected.length }} 项</span>
      <button
        class="dev-action sm"
        :disabled="busy || !downloadableSelected.length"
        @click="downloadTasks(downloadableSelected, true)"
      >
        <Download />{{ downloadableSelected.length > 1 ? "下载 ZIP" : "下载" }}
      </button>
      <button
        v-if="capabilities.archive"
        class="dev-action sm"
        :disabled="busy || !selectedTasks.length"
        @click="askArchive(selectedTasks)"
      >
        <component :is="archived ? RefreshLeft : Delete" />{{
          archived ? "恢复记录" : "移至回收站"
        }}
      </button>
    </div>
    <p v-if="notice" role="status" class="dev-caption">
      {{ notice }}
      <button
        v-if="downloading"
        type="button"
        class="dev-action sm"
        @click="cancelDownload"
      >
        取消下载
      </button>
    </p>
    <p v-if="actionError" role="alert" class="dev-error">{{ actionError }}</p>
    <p v-if="error" role="alert" class="dev-alert">
      {{ error }} <button @click="refresh">重试</button>
    </p>

    <div class="dev-card activity-card">
      <p v-if="embedded" class="activity-hint">
        点击缩略图预览结果，点击任务 ID 查看详情。记录和费用按当前应用显示。
      </p>
      <p v-if="!active" class="dev-empty padded">
        选择或
        <RouterLink :to="go('developer-keys')">创建应用</RouterLink>
        后即可查看请求。
      </p>
      <p v-else-if="loading && !data" class="dev-empty padded">
        正在读取请求记录…
      </p>
      <div v-else-if="data?.items.length" class="dev-scroll">
        <table class="dev-table activity-table">
          <thead>
            <tr>
              <th v-if="multi">选择</th>
              <th>输出</th>
              <th>ID</th>
              <th>模型</th>
              <th>状态</th>
              <th>创建时间</th>
              <th>费用（积分）</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="item in data.items"
              :key="item.task_id"
              :class="{
                'activity-row-selected': selected.includes(item.task_id),
              }"
            >
              <td v-if="multi">
                <input
                  type="checkbox"
                  v-model="selected"
                  :value="item.task_id"
                  :disabled="busy || !isTerminal(item.status)"
                  :aria-label="'选择请求 ' + item.task_id"
                />
              </td>
              <td>
                <button
                  v-if="hasOutput(item)"
                  class="activity-thumbnail"
                  :aria-label="'预览请求 ' + item.task_id"
                  @click="openPreview(item.task_id)"
                >
                  <img
                    v-if="thumbnail(item)"
                    :src="thumbnail(item)"
                    alt=""
                    loading="lazy"
                    @error="brokenThumbnails.add(item.task_id)"
                  />
                  <VideoPlay v-if="item.outputs[0]?.type === 'video'" />
                  <Headset v-else-if="item.outputs[0]?.type === 'audio'" />
                  <Document v-else-if="!thumbnail(item)" />
                  <small v-if="item.outputs.length > 1"
                    >+{{ item.outputs.length - 1 }}</small
                  >
                </button>
                <span v-else class="activity-no-output">{{
                  isTerminal(item.status) ? "—" : "生成中"
                }}</span>
              </td>
              <td>
                <div class="activity-task-id">
                  <RouterLink
                    class="dev-mono-link"
                    :to="detailLink(item)"
                    :title="item.task_id"
                    >{{ item.task_id }}</RouterLink
                  >
                  <button
                    class="dev-icon-button"
                    aria-label="复制任务 ID"
                    title="复制任务 ID"
                    @click="copyId(item.task_id)"
                  >
                    <CopyDocument />
                  </button>
                </div>
                <span class="dev-source-chip">{{
                  item.source === "api" ? "API" : "在线体验"
                }}</span>
              </td>
              <td>
                <RouterLink
                  v-if="visibleIds.has(item.model)"
                  class="activity-model"
                  :to="
                    models.some((model) => model.id === item.model)
                      ? go('developer-model', { modelId: item.model })
                      : go('developer-history', {}, { model: item.model })
                  "
                  :title="item.model"
                  >{{ modelPath({ id: item.model }) }}</RouterLink
                >
                <span v-else>其他模型</span>
              </td>
              <td>
                <span class="dev-status" :data-state="item.status">{{
                  statuses[item.status] || item.status
                }}</span>
              </td>
              <td class="dev-tabular">{{ dateTime(item.created_at) }}</td>
              <td class="dev-tabular">
                {{
                  isTerminal(item.status)
                    ? points(item.charged_points)
                    : "待结算"
                }}
              </td>
              <td>
                <div class="activity-row-actions">
                  <RouterLink
                    class="dev-icon-button"
                    :to="go('developer-billing', {}, { task: item.task_id })"
                    :aria-label="'查看请求费用 ' + item.task_id"
                    title="请求费用"
                    ><Tickets
                  /></RouterLink>
                  <RouterLink
                    class="dev-icon-button"
                    :to="detailLink(item)"
                    aria-label="查看任务详情"
                    title="查看任务详情"
                    ><TopRight
                  /></RouterLink>
                  <RouterLink
                    v-if="models.some((model) => model.id === item.model)"
                    class="dev-action sm"
                    :to="
                      go(
                        'developer-model',
                        { modelId: item.model },
                        { reuse: item.task_id },
                      )
                    "
                    >复用</RouterLink
                  >
                  <button
                    v-if="hasOutput(item)"
                    class="dev-icon-button"
                    :disabled="busy"
                    :aria-label="'下载请求结果 ' + item.task_id"
                    title="下载结果"
                    @click="downloadTasks([item])"
                  >
                    <Download />
                  </button>
                  <button
                    v-if="capabilities.archive && isTerminal(item.status)"
                    class="dev-icon-button"
                    :disabled="busy"
                    :aria-label="
                      (archived ? '恢复请求 ' : '移至回收站 ') + item.task_id
                    "
                    :title="archived ? '恢复记录' : '移至回收站'"
                    @click="askArchive([item])"
                  >
                    <component :is="archived ? RefreshLeft : Delete" />
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="data" class="dev-empty padded">
        {{
          archived ? "回收站中没有请求记录。" : "当前筛选条件下暂无请求记录。"
        }}
      </p>
    </div>
    <div v-if="data" class="activity-pagination">
      <span>共 {{ points(data.total) }} 条请求</span>
      <div class="dev-actions compact">
        <button
          class="dev-action sm"
          :disabled="page <= 1 || loading"
          @click="page--"
        >
          上一页
        </button>
        <select v-model.number="size" aria-label="每页条数">
          <option :value="10">每页 10 条</option>
          <option :value="20">每页 20 条</option>
          <option :value="50">每页 50 条</option>
        </select>
        <span
          >第 {{ page }} /
          {{ Math.max(1, Math.ceil(data.total / size)) }} 页</span
        >
        <button
          class="dev-action sm"
          :disabled="page * size >= data.total || loading"
          @click="page++"
        >
          下一页
        </button>
      </div>
    </div>

    <dialog
      ref="previewDialog"
      class="activity-dialog"
      aria-label="请求输出预览"
      @cancel="previewId = ''"
      @close="previewId = ''"
      @click.self="closePreview"
    >
      <div class="dev-panel-heading">
        <h2>输出预览</h2>
        <RouterLink
          v-if="previewTask"
          class="dev-action sm"
          :to="detailLink(previewTask)"
          >任务详情</RouterLink
        >
        <button
          class="dev-action sm"
          aria-label="关闭输出预览"
          @click="closePreview"
        >
          关闭 ×
        </button>
      </div>
      <TaskOutput v-if="previewTask" :task="previewTask" :app="active?.id" />
    </dialog>
    <dialog
      ref="archiveDialog"
      class="activity-dialog activity-confirm"
      aria-label="确认移至回收站"
      @cancel="pendingArchive = []"
    >
      <h2>移至回收站</h2>
      <p>
        将
        {{ pendingArchive.length }}
        条已结束的请求移至回收站？生成文件、调用费用和使用统计会保留，可随时恢复记录。
      </p>
      <div class="dev-actions">
        <button class="dev-action" @click="archiveDialog?.close()">取消</button
        ><button
          class="dev-action primary"
          :disabled="busy"
          @click="performArchive(pendingArchive, true)"
        >
          确认移至回收站
        </button>
      </div>
    </dialog>
  </section>
</template>

<script setup lang="ts">
import { modelPath } from "./model-access";
import { useRoute, useRouter } from "vue-router";
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";
import {
  Search,
  Select,
  Refresh,
  Download,
  Delete,
  CopyDocument,
  Tickets,
  TopRight,
  Headset,
  VideoPlay,
  Document,
  RefreshLeft,
} from "@element-plus/icons-vue";
import {
  api,
  ApiError,
  dateTime,
  humanError,
  isTerminal,
  points,
  statuses,
  type Generation,
} from "./api";
import { useResource, useWorkspace } from "./workspace";
import { retryableReadFailure } from "./polling";
import { downloadResults } from "./downloads";
import { lastFrame } from "./output-preview";
import TaskOutput from "./TaskOutput.vue";

const props = defineProps<{ embedded?: boolean }>();
const emit = defineEmits<{ settled: [] }>();
const { active, go, models, visibleIds } = useWorkspace();
const route = useRoute();
const router = useRouter();
// Keep dashboard filters local so a selection never scrolls back to the top.
const localFilters = ref<Record<string, string | undefined>>({});
const filters = computed(() => props.embedded ? localFilters.value : route.query);
const readFilter = (key: string) => {
  const value = filters.value[key];
  return typeof value === "string" ? value : "";
};
function changeFilters(updates: Record<string, string | undefined>) {
  if (props.embedded) {
    localFilters.value = { ...localFilters.value, page: undefined, ...updates };
    return;
  }
  void router.replace({
    query: { ...route.query, page: undefined, ...updates },
  });
}
function filter(key: string) {
  return computed({
    get: () => readFilter(key),
    set: (value: string) => changeFilters({ [key]: value || undefined }),
  });
}
const model = filter("model"),
  status = filter("status"),
  source = filter("source"),
  taskId = filter("task_id");
const archived = computed({
  get: () => readFilter("archived") === "true",
  set: (value: boolean) =>
    changeFilters({ archived: value ? "true" : undefined }),
});
const page = computed({
  get: () => {
    const value = Number(readFilter("page"));
    return Number.isSafeInteger(value) && value > 0 && value <= 1000000
      ? value
      : 1;
  },
  set: (value: number) =>
    changeFilters({ page: value > 1 ? String(value) : undefined }),
});
const size = computed({
  get: () => {
    const value = Number(readFilter("limit"));
    return [10, 20, 50].includes(value) ? value : 10;
  },
  set: (value: number) => changeFilters({ limit: String(value) }),
});
const taskDraft = ref(taskId.value),
  searchOpen = ref(!!taskId.value),
  multi = ref(false),
  selected = ref<string[]>([]);
const busy = ref(false),
  notice = ref(""),
  actionError = ref(""),
  previewId = ref(""),
  previewDialog = ref<HTMLDialogElement | null>(null),
  archiveDialog = ref<HTMLDialogElement | null>(null),
  pendingArchive = ref<Generation[]>([]);
let operation = 0,
  downloadAbort: AbortController | undefined,
  poll: ReturnType<typeof setTimeout> | undefined;
const query = computed(() => {
  const app = active.value?.id,
    filter = {
      offset: (page.value - 1) * size.value,
      limit: size.value,
      model: model.value,
      status: status.value,
      source: source.value,
      task_id: taskId.value,
      archived: archived.value,
    };
  return app ? (signal: AbortSignal) => api.history(app, filter, signal) : null;
});
const { data, error, failure, loading, refresh: readHistory } = useResource(() => query.value, {
  keepDataOnRefresh: true,
});
function refresh() {
  if (Date.now() < retryAt) {
    dueAt = retryAt;
    resumePolling();
    return;
  }
  readHistory();
}
defineExpose({ refresh });
const capabilities = computed(() => data.value?.capabilities || {});
const selectable = computed(
  () => data.value?.items.filter((item) => isTerminal(item.status)) || [],
);
const selectedTasks = computed(() =>
  selectable.value.filter((item) => selected.value.includes(item.task_id)),
);
const downloadableSelected = computed(() =>
  selectedTasks.value.filter(hasOutput),
);
const allSelected = computed(
  () =>
    selectable.value.length > 0 &&
    selectable.value.every((item) => selected.value.includes(item.task_id)),
);
const previewTask = computed(() =>
  data.value?.items.find((item) => item.task_id === previewId.value),
);
const detailLink = (item: Generation) => ({
  name: "developer-history",
  params: { taskId: item.task_id },
  query: { ...filters.value, app: active.value?.id },
});
const brokenThumbnails = ref(new Set<string>());
function thumbnail(item: Generation) {
  if (brokenThumbnails.value.has(item.task_id)) return;
  const first = item.outputs[0];
  return first?.type === "image" ? first.url : lastFrame(item)?.url;
}
function hasOutput(item: Generation) {
  return !!(item.outputs.length || item.text_outputs?.length);
}
function selectAll() {
  selected.value = allSelected.value
    ? []
    : selectable.value.map((item) => item.task_id);
}
function toggleMulti() {
  multi.value = !multi.value;
  selected.value = [];
}
function toggleSearch() {
  searchOpen.value = !searchOpen.value;
  if (!searchOpen.value) clearSearch();
}
function clearSearch() {
  taskDraft.value = "";
  taskId.value = "";
}
function applySearch() {
  taskId.value = taskDraft.value;
}
function clearFilters() {
  taskDraft.value = "";
  changeFilters({
    model: undefined,
    status: undefined,
    source: undefined,
    task_id: undefined,
  });
}
function closePreview() {
  previewDialog.value?.close();
  previewId.value = "";
}
async function openPreview(id: string) {
  previewId.value = id;
  await nextTick();
  previewDialog.value?.showModal();
}
async function copyId(id: string) {
  try {
    await navigator.clipboard.writeText(id);
    notice.value = "任务 ID 已复制。";
  } catch {
    actionError.value = "浏览器未允许复制，请选择任务 ID 后手动复制。";
  }
}

const downloading = ref(false);
function cancelDownload() {
  if (!downloadAbort) return;
  operation++;
  downloadAbort.abort();
  downloadAbort = undefined;
  downloading.value = busy.value = false;
  notice.value = "下载已取消。";
}
async function downloadTasks(tasks: Generation[], bulk = false) {
  if (!active.value?.id || busy.value || !tasks.length) return;
  const current = ++operation;
  downloadAbort = new AbortController();
  downloading.value = busy.value = true;
  actionError.value = "";
  try {
    const result = await downloadResults(
      tasks,
      downloadAbort.signal,
      (message) => (notice.value = message),
    );
    if (current !== operation) return;
    notice.value = result.notice;
    actionError.value = result.error;
    if (bulk && result.failed.length) selected.value = result.failed;
  } catch {
    if (current === operation) {
      notice.value = "";
      actionError.value = "下载失败，请重试或单独下载。";
    }
  } finally {
    if (current === operation) {
      downloadAbort = undefined;
      downloading.value = busy.value = false;
    }
  }
}
function askArchive(tasks: Generation[]) {
  if (archived.value) {
    void performArchive(tasks, false);
    return;
  }
  pendingArchive.value = tasks;
  archiveDialog.value?.showModal();
}
async function performArchive(tasks: Generation[], desired: boolean) {
  const app = active.value?.id;
  if (!app || busy.value) return;
  const current = ++operation;
  busy.value = true;
  actionError.value = "";
  notice.value = "";
  archiveDialog.value?.close();
  let completed = 0;
  try {
    for (const task of tasks) {
      if (current !== operation) return;
      await api.archive(app, task.task_id, desired);
      completed++;
    }
    if (current === operation) {
      selected.value = [];
      notice.value = desired
        ? `已移入回收站 ${completed} 条记录，可切换到回收站恢复。`
        : `已恢复 ${completed} 条记录。`;
    }
  } catch (cause) {
    if (current === operation)
      actionError.value = `已处理 ${completed} 项。` + humanError(cause);
  } finally {
    if (current === operation) {
      busy.value = false;
      refresh();
    }
  }
}

watch(taskId, (value) => {
  taskDraft.value = value;
  if (value) searchOpen.value = true;
});
watch(
  [model, status, source, taskId, archived, size, page, () => active.value?.id],
  () => {
    operation++;
    cancelDownload();
    busy.value = false;
    selected.value = [];
    notice.value = "";
    actionError.value = "";
    brokenThumbnails.value.clear();
    closePreview();
    pendingArchive.value = [];
    archiveDialog.value?.close();
  },
);
let priorActive = new Set<string>();
watch(data, (value) => {
  clearTimeout(poll);
  if (previewId.value && !previewTask.value) closePreview();
  if (!value) {
    priorActive.clear();
    return;
  }
  selected.value = selected.value.filter((id) =>
    value.items.some((item) => item.task_id === id && isTerminal(item.status)),
  );
  // A terminal task disappears under a running/queued filter. Ask the
  // workspace for the current balance once, even if several tasks moved.
  const currentActive = new Set(
    value.items.filter((item) => !isTerminal(item.status)).map((item) => item.task_id),
  );
  if ([...priorActive].some((id) => !currentActive.has(id))) emit("settled");
  priorActive = currentActive;
  if (
    page.value > 1 &&
    page.value > Math.max(1, Math.ceil(value.total / size.value))
  )
    page.value = Math.max(1, Math.ceil(value.total / size.value));
});
let dueAt: number | null = null;
let retryAt = 0;
let failures = 0;
function resumePolling() {
  clearTimeout(poll);
  if (document.visibilityState === "visible" && dueAt !== null)
    poll = setTimeout(refresh, Math.max(0, dueAt - Date.now()));
}
watch(query, () => {
  failures = 0;
  retryAt = 0;
});
watch([data, loading, failure], () => {
  clearTimeout(poll);
  dueAt = null;
  if (loading.value || !query.value) return;
  const activeTasks = data.value?.items.some((item) => !isTerminal(item.status));
  const cause = failure.value;
  let delay = 5000;
  if (cause) {
    const http = cause instanceof ApiError ? cause : null;
    if (http && !retryableReadFailure(http.status)) return;
    retryAt = Date.now() + (http?.retryAfterMs ?? 0);
    // A first load can fail before we know whether tasks are running.
    // Bound retries when we have no evidence of active work.
    if (++failures > 3 && !activeTasks) return;
    delay = Math.max(http?.retryAfterMs ?? 0, Math.min(30000, 2500 * 2 ** failures));
  } else {
    failures = 0;
    if (!activeTasks) return;
  }
  dueAt = Date.now() + delay;
  resumePolling();
});
onMounted(() => document.addEventListener("visibilitychange", resumePolling));
onBeforeUnmount(() => {
  operation++;
  downloadAbort?.abort();
  clearTimeout(poll);
  document.removeEventListener("visibilitychange", resumePolling);
});
</script>

<style scoped>
.activity-section {
  min-width: 0;
}
.activity-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  margin-bottom: 18px;
  flex-wrap: wrap;
}
.activity-heading h1,
.activity-heading h2 {
  font-size: 24px;
  margin: 0;
  font-weight: 650;
}
.activity-heading h2 {
  font-size: 18px;
}
.activity-hint {
  margin: 0;
  padding: 10px 16px;
  color: var(--ws-muted);
  font-size: 12.5px;
  border-bottom: 1px solid var(--ws-line);
}
.activity-controls {
  min-width: 0;
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.activity-controls select,
.activity-pagination select {
  background: var(--ws-control-bg);
  border: 1px solid var(--ws-line-strong);
  padding: 8px 10px;
  border-radius: 4px;
  max-width: min(100%, 210px);
  font-size: 12px;
  min-height: 34px;
}
.activity-card {
  overflow: hidden;
}
.activity-table {
  min-width: 960px;
}
.activity-table td {
  vertical-align: middle;
}
.activity-thumbnail {
  width: 60px;
  height: 60px;
  border: 1px solid var(--ws-line);
  padding: 0;
  border-radius: 4px;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--ws-control-bg);
  color: var(--ws-muted);
  position: relative;
}
.activity-thumbnail img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.activity-thumbnail:hover,
.activity-thumbnail:focus-visible {
  border-color: var(--ws-primary-hover);
}
.activity-thumbnail img + svg {
  position: absolute;
  color: white;
  background: #0009;
  border-radius: 50%;
}
.activity-thumbnail svg {
  width: 27px;
  height: 27px;
}
.activity-thumbnail small {
  position: absolute;
  right: 2px;
  bottom: 2px;
  background: #000a;
  color: white;
  padding: 0 3px;
  border-radius: 2px;
}
.activity-no-output {
  color: var(--ws-muted);
  font-size: 12px;
}
.activity-task-id {
  display: flex;
  align-items: center;
  gap: 5px;
}
.activity-task-id a {
  max-width: 220px;
  text-overflow: ellipsis;
  overflow: hidden;
  white-space: nowrap;
  font-size: 12px;
}
.activity-model {
  display: block;
  max-width: 230px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-decoration: underline;
  text-underline-offset: 3px;
  font-size: 12px;
}
.activity-row-actions {
  display: flex;
  gap: 4px;
  align-items: center;
}
.activity-row-actions .dev-icon-button,
.activity-task-id .dev-icon-button,
.activity-controls .dev-icon-button {
  border: 1px solid var(--ws-line-strong);
  width: 32px;
  height: 32px;
  border-radius: 3px;
  flex-shrink: 0;
}
.activity-row-actions svg,
.activity-task-id svg {
  width: 15px;
  height: 15px;
}
.activity-row-selected {
  background: var(--ws-primary-soft);
}
.activity-search,
.activity-bulk,
.activity-filter-summary {
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.activity-search label {
  min-width: 0;
  flex-wrap: wrap;
  display: flex;
  align-items: center;
  gap: 10px;
}
.activity-search input {
  background: var(--ws-input-bg);
  border: 1px solid var(--ws-line-strong);
  border-radius: 4px;
  padding: 8px 10px;
  width: min(260px, 100%);
  min-width: 0;
}
.activity-bulk {
  background: var(--ws-surface);
  border: 1px solid var(--ws-line);
  padding: 12px;
  font-size: 12px;
}
.activity-bulk label {
  display: flex;
  gap: 6px;
  align-items: center;
}
.activity-bulk svg {
  width: 14px;
  height: 14px;
}
.activity-filter-summary {
  overflow-wrap: anywhere;
  font-size: 12px;
  color: var(--ws-muted);
}
.activity-pagination {
  display: flex;
  gap: 12px;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  padding-top: 14px;
  font-size: 12px;
  color: var(--ws-muted);
}
.activity-dialog {
  color: var(--ws-ink);
  background: var(--ws-surface);
  border: 1px solid var(--ws-line-strong);
  border-radius: 8px;
  padding: 22px;
  width: min(900px, 92vw);
  max-height: 90vh;
  overflow: auto;
}
.activity-dialog::backdrop {
  background: #000a;
}
.activity-dialog .dev-panel-heading {
  flex-wrap: wrap;
}
.activity-dialog .dev-panel-heading h2 {
  margin: 0 auto 0 0;
  font-size: 18px;
}
.activity-confirm {
  width: min(520px, 92vw);
}
.activity-confirm h2 {
  margin-top: 0;
}
.activity-confirm p {
  line-height: 1.8;
  color: var(--ws-muted);
}
.activity-confirm .dev-actions {
  justify-content: flex-end;
  margin-top: 22px;
}
input[type="checkbox"] {
  width: 16px;
  height: 16px;
  cursor: pointer;
}
.activity-table td a:not(.dev-action) {
  color: #93baff;
}
.activity-table td {
  padding-inline: 10px;
}
.activity-controls button[aria-pressed="true"] {
  background: var(--ws-primary-soft);
  border-color: var(--ws-primary-hover);
  color: var(--ws-ink);
}
@media (max-width: 1060px) {
  .activity-table,
  .activity-table tbody {
    display: block;
    min-width: 0;
  }
  .activity-table thead {
    position: absolute;
    width: 1px;
    height: 1px;
    clip-path: inset(50%);
    overflow: hidden;
  }
  .activity-table tr {
    display: grid;
    grid-template-columns: 64px minmax(0, 1fr);
    gap: 8px;
    padding: 14px;
    border-bottom: 1px solid var(--ws-line);
  }
  .activity-table tr:last-child {
    border-bottom: 0;
  }
  .activity-table td {
    display: block;
    grid-column: 2;
    min-width: 0;
    padding: 0;
    border: 0;
  }
  .activity-table td:has(.activity-thumbnail, .activity-no-output) {
    grid-column: 1;
    grid-row: 1;
  }
  .activity-table td:has(input[type="checkbox"]) {
    grid-column: 1;
    grid-row: 2;
    text-align: center;
  }
  .activity-table td:has(.dev-status) {
    grid-column: 1;
    grid-row: 3;
  }
  .activity-table td:has(.activity-row-actions) {
    grid-column: 1 / -1;
  }
  .activity-table .activity-row-actions {
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 8px;
  }
  .activity-table .activity-row-actions .dev-icon-button {
    width: 36px;
    height: 36px;
  }
  .activity-table .activity-model,
  .activity-table .activity-task-id a {
    max-width: 100%;
  }
  .activity-table td.dev-tabular {
    font-size: 12px;
    color: var(--ws-muted);
  }
  .activity-table td.dev-tabular + td.dev-tabular::before {
    content: "实扣积分 ";
  }
}
@media (max-width: 700px) {
  .activity-controls {
    width: 100%;
  }
  .activity-controls select {
    max-width: 150px;
  }
  .activity-pagination .dev-actions {
    gap: 6px;
    flex-wrap: wrap;
  }
  .activity-search input {
    min-width: 0;
    width: 100%;
  }
  .activity-search label {
    flex: 1;
  }
}
</style>
