<template>
  <section class="dev-card dev-panel dev-gap gallery" aria-label="最近生成结果">
    <div class="dev-panel-heading">
      <h2>最近生成</h2>
      <div class="gallery-controls">
        <div
          class="dev-segmented"
          role="group"
          aria-label="每行最多显示的结果数"
        >
          <button
            v-for="count in [1, 2, 4]"
            :key="count"
            type="button"
            :class="{ active: columns === count }"
            :aria-pressed="columns === count"
            :title="'每行最多显示 ' + count + ' 个结果'"
            @click="columns = count"
          >
            {{ count }} 列
          </button>
        </div>
        <button
          type="button"
          class="dev-action sm"
          :disabled="(!selectable.length && !multi) || saving"
          :aria-pressed="multi"
          @click="toggleMulti"
        >
          {{ multi ? "退出多选" : "多选" }}
        </button>
        <button
          type="button"
          class="dev-action sm"
          :disabled="loading || saving"
          @click="refresh"
        >
          刷新结果
        </button>
      </div>
    </div>
    <div v-if="multi" class="selection">
      <label>
        <input
          type="checkbox"
          :checked="all"
          :indeterminate="!!chosen.length && !all"
          :disabled="saving || !selectable.length"
          @change="selectPage"
        />
        全选本页
      </label>
      <span>已选 {{ chosen.length }} 项</span>
      <button v-if="saving" type="button" class="dev-action sm" @click="cancel">
        取消下载
      </button>
      <button
        v-else
        type="button"
        class="dev-action primary sm"
        :disabled="!chosen.length"
        @click="save"
      >
        {{ chosen.length > 1 ? "下载 ZIP" : "下载所选" }}
      </button>
      <span class="dev-caption">多文件打包下载，每批最多 256 MiB</span>
    </div>
    <p v-else class="dev-caption">
      当前应用在此模型下的生成结果。可预览、下载或转发。
    </p>
    <p v-if="notice" class="dev-caption" role="status">{{ notice }}</p>
    <p v-if="saveError" class="dev-error" role="alert">{{ saveError }}</p>
    <p v-if="error" class="dev-error" role="alert">{{ error }}</p>
    <p v-if="loading && !data" class="dev-empty">正在读取结果…</p>
    <div
      v-else-if="data?.items.length"
      class="recent-grid"
      :class="'columns-' + columns"
    >
      <article
        v-for="item in data.items"
        :key="item.task_id"
        :class="{ selected: selected.includes(item.task_id) }"
      >
        <div class="recent-head">
          <label v-if="multi">
            <input
              type="checkbox"
              v-model="selected"
              :value="item.task_id"
              :disabled="saving || !canDownload(item)"
              :aria-label="'选择结果 ' + item.task_id"
            />
            选择
          </label>
          <button
            type="button"
            class="dev-action sm"
            :disabled="busy"
            @click="$emit('preview', item)"
          >
            在预览区查看
          </button>
        </div>
        <TaskOutput :task="item" :app="active?.id" lazy />
      </article>
    </div>
    <p v-else-if="!error" class="dev-empty">生成完成后会显示在这里。</p>
    <div v-if="pages > 1" class="gallery-controls pagination">
      <button
        type="button"
        class="dev-action sm"
        :disabled="page <= 1 || saving || loading"
        @click="page--"
      >
        上一页
      </button>
      <span>第 {{ page }} / {{ pages }} 页</span>
      <button
        type="button"
        class="dev-action sm"
        :disabled="page >= pages || saving || loading"
        @click="page++"
      >
        下一页
      </button>
    </div>
  </section>
</template>
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { api, type Generation } from "./api";
import { useResource, useWorkspace } from "./workspace";
import { downloadResults } from "./downloads";
import TaskOutput from "./TaskOutput.vue";
const props = defineProps<{
  model: string;
  refreshKey?: string;
  busy?: boolean;
}>();
defineEmits<{ preview: [task: Generation] }>();
const { active } = useWorkspace();
const pageSize = 8,
  page = ref(1),
  columns = ref(2);
const query = computed(() => {
  const app = active.value?.id,
    model = props.model,
    offset = (page.value - 1) * pageSize;
  return app
    ? (signal: AbortSignal) =>
        api.history(app, {
          model,
          status: "succeeded",
          archived: false,
          offset,
          limit: pageSize,
        }, signal)
    : null;
});
const { data, error, loading, refresh } = useResource(() => query.value, {
  keepDataOnRefresh: true,
});
const pages = computed(() =>
  Math.max(1, Math.ceil((data.value?.total || 0) / pageSize)),
);
const multi = ref(false),
  selected = ref<string[]>([]),
  saving = ref(false),
  notice = ref(""),
  saveError = ref("");
const canDownload = (task: Generation) =>
  task.status === "succeeded" &&
  !!(task.outputs.length || task.text_outputs?.length);
const selectable = computed(() => data.value?.items.filter(canDownload) || []);
const chosen = computed(() =>
  selectable.value.filter((item) => selected.value.includes(item.task_id)),
);
const all = computed(
  () =>
    !!chosen.value.length && chosen.value.length === selectable.value.length,
);
let controller: AbortController | undefined;
function toggleMulti() {
  multi.value = !multi.value;
  selected.value = [];
  notice.value = saveError.value = "";
}
function selectPage() {
  selected.value = all.value
    ? []
    : selectable.value.map((item) => item.task_id);
}
function cancel() {
  controller?.abort();
  controller = undefined;
  saving.value = false;
  notice.value = "下载已取消。";
}
async function save() {
  if (!active.value || saving.value || !chosen.value.length) return;
  const request = (controller = new AbortController());
  saving.value = true;
  notice.value = saveError.value = "";
  try {
    const result = await downloadResults(
      chosen.value,
      request.signal,
      (message) => (notice.value = message),
    );
    if (!request.signal.aborted) {
      selected.value = result.failed;
      notice.value = result.notice;
      saveError.value = result.error;
    }
  } catch {
    if (!request.signal.aborted) {
      notice.value = "";
      saveError.value = "下载失败，请重试或单独下载。";
    }
  } finally {
    if (request === controller) {
      controller = undefined;
      saving.value = false;
    }
  }
}
watch(
  [() => active.value?.id, () => props.model],
  () => {
    cancel();
    multi.value = false;
    page.value = 1;
    selected.value = [];
    notice.value = saveError.value = "";
  },
  { flush: "sync" },
);
watch(page, () => {
  selected.value = [];
  notice.value = saveError.value = "";
});
watch(data, (value) => {
  if (value && page.value > pages.value) page.value = pages.value;
});
watch(
  () => props.refreshKey,
  (id) => {
    if (
      id &&
      page.value === 1 &&
      !data.value?.items.some((task) => task.task_id === id)
    )
      refresh();
  },
);
onBeforeUnmount(() => controller?.abort());
</script>
<style scoped>
.gallery {
  container-type: inline-size;
}
.dev-panel-heading,
.gallery-controls,
.selection,
.recent-head,
label {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.gallery-controls,
.selection,
.recent-head {
  font-size: 13px;
}
.selection {
  gap: 12px;
}
label {
  cursor: pointer;
}
input[type="checkbox"] {
  width: 16px;
  height: 16px;
  margin: 0;
}
.recent-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
  margin-top: 16px;
  align-items: start;
}
@container (min-width: 510px) {
  .columns-2,
  .columns-4 {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@container (min-width: 1020px) {
  .columns-4 {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}
.recent-grid article {
  border: 1px solid var(--ws-line-strong);
  border-radius: 8px;
  padding: 12px;
  min-width: 0;
}
.recent-grid .selected {
  border-color: var(--ws-primary-hover);
}
.recent-head {
  justify-content: space-between;
  margin-bottom: 10px;
}
.pagination {
  justify-content: center;
  margin-top: 16px;
}
</style>
