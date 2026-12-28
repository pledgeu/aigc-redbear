<template>
  <section class="activity-section" aria-label="请求与使用记录">
    <div class="activity-heading">
      <h2>请求</h2>
      <div class="activity-controls">
        <label v-if="capabilities.source_filter" class="activity-switch">
          <span>显示 API 请求</span
          ><input
            type="checkbox"
            v-model="showApi"
            role="switch"
            aria-label="显示 API 请求"
          />
        </label>
        <select v-model="model" aria-label="筛选请求模型">
          <option value="">所有模型</option>
          <option
            v-if="model && !models.some((item) => item.id === model)"
            :value="model"
          >
            {{ model }}
          </option>
          <option v-for="item in models" :key="item.id" :value="item.id">
            {{ item.name }}
          </option>
        </select>
        <select v-model="status" aria-label="筛选请求状态">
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
          aria-label="多选请求"
          title="多选"
          @click="toggleMulti"
        >
          <Select />
        </button>
        <button
          class="dev-icon-button"
          :disabled="loading"
          aria-label="刷新请求"
          title="刷新请求"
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
        >当前筛选：{{ model || "所有模型" }} ·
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
        @click="downloadTasks(downloadableSelected)"
      >
        <Download />下载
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
    <p v-if="notice" role="status" class="dev-caption">{{ notice }}</p>
    <p v-if="actionError" role="alert" class="dev-error">{{ actionError }}</p>
    <p v-if="error" role="alert" class="dev-alert">
      {{ error }} <button @click="refresh">重试</button>
    </p>

    <div class="dev-card activity-card">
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
                    v-if="item.outputs[0]?.type === 'image'"
                    :src="item.outputs[0].url"
                    :alt="item.model + ' 输出'"
                    loading="lazy"
                  />
                  <component
                    v-else
                    :is="
                      item.outputs[0]?.type === 'audio'
                        ? Headset
                        : item.outputs[0]?.type === 'video'
                          ? VideoPlay
                          : Document
                    "
                  />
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
                    :aria-label="'复制任务 ID ' + item.task_id"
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
                  class="activity-model"
                  :to="
                    models.some((model) => model.id === item.model)
                      ? go('developer-model', { modelId: item.model })
                      : go('developer-history', {}, { model: item.model })
                  "
                  :title="item.model"
                  >{{ item.model }}</RouterLink
                >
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
                    :aria-label="'查看请求详情 ' + item.task_id"
                    title="请求详情"
                    ><TopRight
                  /></RouterLink>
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
        <select v-model.number="size" aria-label="每页请求数">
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
        <button
          class="dev-action sm"
          aria-label="关闭输出预览"
          @click="closePreview"
        >
          关闭 ×
        </button>
      </div>
      <TaskOutput v-if="previewTask" :task="previewTask" />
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
        {{
          pendingArchive.length
        }}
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
  dateTime,
  humanError,
  isTerminal,
  points,
  statuses,
  type Generation,
} from "./api";
import { useResource, useWorkspace } from "./workspace";
import { downloadGeneration } from "./downloads";
import TaskOutput from "./TaskOutput.vue";

const props = defineProps<{
  initialModel?: string;
  initialStatus?: string;
  initialSource?: string;
  initialTaskId?: string;
}>();
const emit = defineEmits<{
  filters: [
    filters: { model: string; status: string; source: string; task_id: string },
  ];
  settled: [];
}>();
const { active, go, models } = useWorkspace();
const model = ref(props.initialModel || ""),
  status = ref(props.initialStatus || ""),
  source = ref(props.initialSource || ""),
  taskId = ref(props.initialTaskId || "");
const taskDraft = ref(taskId.value),
  searchOpen = ref(!!taskId.value),
  archived = ref(false),
  page = ref(1),
  size = ref(10),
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
  return app ? () => api.history(app, filter) : null;
});
const { data, error, loading, refresh } = useResource(() => query.value, {
  keepDataOnRefresh: true,
});
defineExpose({ refresh });
const capabilities = computed(() => data.value?.capabilities || {});
const showApi = computed({
  get: () => source.value !== "playground",
  set: (value: boolean) => {
    source.value = value ? "" : "playground";
  },
});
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
const detailLink = (item: Generation) =>
  go(
    "developer-history",
    { taskId: item.task_id },
    {
      ...(model.value ? { model: model.value } : {}),
      ...(status.value ? { status: status.value } : {}),
    },
  );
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
  model.value = "";
  status.value = "";
  source.value = "";
  clearSearch();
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

async function downloadTasks(tasks: Generation[]) {
  const app = active.value?.id;
  if (!app || busy.value) return;
  const current = ++operation;
  downloadAbort = new AbortController();
  busy.value = true;
  actionError.value = "";
  notice.value = "正在下载请求结果…";
  let completed = 0;
  try {
    for (const item of tasks) {
      if (current !== operation) return;
      await downloadGeneration(item, downloadAbort.signal);
      completed++;
    }
    if (current === operation)
      notice.value = `已下载 ${completed} 个请求的结果。`;
  } catch (cause) {
    if (current === operation) {
      actionError.value = humanError(cause);
      notice.value = completed
        ? `已下载 ${completed} 个请求，其余可重试。`
        : "";
    }
  } finally {
    if (current === operation) busy.value = false;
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

watch(
  () => [
    props.initialModel,
    props.initialStatus,
    props.initialSource,
    props.initialTaskId,
  ],
  () => {
    model.value = props.initialModel || "";
    status.value = props.initialStatus || "";
    source.value = props.initialSource || "";
    taskId.value = props.initialTaskId || "";
    taskDraft.value = taskId.value;
  },
);
watch([model, status, source, taskId, archived, size], () => {
  page.value = 1;
  selected.value = [];
  closePreview();
  emit("filters", {
    model: model.value,
    status: status.value,
    source: source.value,
    task_id: taskId.value,
  });
});
watch(page, () => {
  selected.value = [];
  closePreview();
});
watch(
  () => active.value?.id,
  () => {
    operation++;
    downloadAbort?.abort();
    busy.value = false;
    selected.value = [];
    page.value = 1;
    notice.value = "";
    actionError.value = "";
    closePreview();
    archiveDialog.value?.close();
  },
);
let priorStatuses = new Map<string, string>();
watch(data, (value) => {
  clearTimeout(poll);
  if (!value) {
    priorStatuses = new Map();
    return;
  }
  if (
    value.items.some(
      (item) =>
        priorStatuses.has(item.task_id) &&
        !isTerminal(priorStatuses.get(item.task_id)!) &&
        isTerminal(item.status),
    )
  )
    emit("settled");
  priorStatuses = new Map(
    value.items.map((item) => [item.task_id, item.status]),
  );
  if (
    page.value > 1 &&
    page.value > Math.max(1, Math.ceil(value.total / size.value))
  )
    page.value = Math.max(1, Math.ceil(value.total / size.value));
  if (
    value.items.some((item) => !isTerminal(item.status)) &&
    document.visibilityState === "visible"
  )
    poll = setTimeout(refresh, 5000);
});
function resumePolling() {
  clearTimeout(poll);
  if (
    document.visibilityState === "visible" &&
    data.value?.items.some((item) => !isTerminal(item.status))
  )
    refresh();
}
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
  margin-top: 38px;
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
.activity-heading h2 {
  font-size: 24px;
  margin: 0;
  font-weight: 650;
}
.activity-controls {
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
  max-width: 210px;
  font-size: 12px;
  min-height: 34px;
}
.activity-switch {
  display: flex;
  gap: 10px;
  align-items: center;
  font-size: 12px;
  color: var(--ws-muted);
  cursor: pointer;
}
.activity-switch input {
  appearance: none;
  width: 34px;
  height: 20px;
  border-radius: 12px;
  background: var(--ws-line-strong);
  border: 1px solid var(--ws-line-strong);
  position: relative;
  cursor: pointer;
}
.activity-switch input:checked {
  background: var(--ws-solid-bg);
}
.activity-switch input:before {
  content: "";
  position: absolute;
  width: 14px;
  height: 14px;
  top: 2px;
  left: 2px;
  border-radius: 50%;
  background: var(--ws-solid-ink);
  transition: transform 0.15s;
}
.activity-switch input:checked:before {
  transform: translateX(14px);
}
.activity-switch input:focus-visible {
  outline: 2px solid var(--ws-primary);
  outline-offset: 3px;
}
.activity-card {
  overflow: hidden;
}
.activity-table {
  min-width: 1020px;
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
  display: flex;
  align-items: center;
  gap: 10px;
}
.activity-search input {
  background: var(--ws-input-bg);
  border: 1px solid var(--ws-line-strong);
  border-radius: 4px;
  padding: 8px 10px;
  min-width: 260px;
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
