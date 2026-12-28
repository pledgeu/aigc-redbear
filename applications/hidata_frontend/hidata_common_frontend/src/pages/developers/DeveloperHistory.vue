<template>
  <div class="dev-section-bar">
    <h1>请求</h1>
    <div class="dev-request-controls">
      <label class="dev-switch-label">
        <span>仅显示 API 请求</span>
        <button
          type="button"
          role="switch"
          class="dev-switch"
          :aria-checked="showApiOnly"
          :data-checked="showApiOnly"
          @click="showApiOnly = !showApiOnly"
        >
          <span></span>
        </button>
      </label>
      <select
        :value="model"
        aria-label="按模型筛选"
        @change="setFilter('model', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">所有模型</option>
        <option
          v-if="model && !models.some((m) => m.id === model)"
          :value="model"
        >
          {{ model }}
        </option>
        <option v-for="m in models" :key="m.id" :value="m.id">
          {{ m.name }}
        </option>
      </select>
      <select
        :value="status"
        aria-label="按状态筛选"
        @change="
          setFilter('status', ($event.target as HTMLSelectElement).value)
        "
      >
        <option value="">All</option>
        <option v-for="(label, code) in statuses" :key="code" :value="code">
          {{ label }}
        </option>
      </select>
      <button
        type="button"
        class="dev-icon-button"
        title="刷新列表"
        aria-label="刷新列表"
        @click="refresh"
      >
        <Refresh />
      </button>
    </div>
  </div>

  <section v-if="id" class="dev-card dev-panel dev-gap-bottom">
    <div class="dev-panel-heading compact">
      <h2>预测详情</h2>
      <div class="dev-actions compact">
        <RouterLink
          v-if="
            task && models.some((m) => m.id === task?.model && !isTextModel(m))
          "
          :to="
            go(
              'developer-model',
              { modelId: task.model },
              { reuse: task.task_id },
            )
          "
          class="dev-action primary sm"
          >复用参数 <Right
        /></RouterLink>
        <RouterLink class="dev-action sm" :to="go('developer-history')"
          >关闭</RouterLink
        >
      </div>
    </div>
    <p v-if="problem" class="dev-alert" role="alert">
      {{ problem }} <button type="button" @click="retry">重试</button>
    </p>
    <p v-else-if="reading" class="dev-empty">正在查询任务…</p>
    <template v-if="task">
      <TaskOutput :task="task" />
      <dl class="dev-dl">
        <div>
          <dt>模型</dt>
          <dd>
            <code>{{ task.model }}</code>
          </dd>
        </div>
        <div>
          <dt>请求来源</dt>
          <dd>{{ task.source === "api" ? "API" : "在线体验" }}</dd>
        </div>
        <div>
          <dt>创建时间</dt>
          <dd>{{ dateTime(task.created_at) }}</dd>
        </div>
        <div>
          <dt>完成时间</dt>
          <dd>{{ dateTime(task.finished_at) }}</dd>
        </div>
      </dl>
      <details class="dev-schema-details">
        <summary>查看请求 JSON</summary>
        <pre>{{
          JSON.stringify(
            {
              model: task.model,
              prompt: task.prompt,
              parameters: task.parameters,
              ...(task.input_files?.length
                ? { input_files: task.input_files }
                : {}),
            },
            null,
            2,
          )
        }}</pre>
      </details>
    </template>
  </section>

  <section class="dev-card dev-panel flush-table">
    <div class="dev-amber-notice">
      <span aria-hidden="true">ⓘ</span>
      <span
        >输出媒体文件支持在线预览与下载；预测历史与积分结算记录按当前工作空间应用独立保存。</span
      >
    </div>

    <p v-if="!active" class="dev-empty padded">
      选择或
      <RouterLink :to="go('developer-keys')">创建应用</RouterLink> 后查看历史。
    </p>
    <p v-else-if="loading" class="dev-empty padded">正在读取历史…</p>
    <p v-else-if="error" role="alert" class="dev-alert dev-inline-banner">
      {{ error }} <button type="button" @click="refresh">重试</button>
    </p>
    <div v-else-if="displayedItems.length" class="dev-scroll">
      <table class="dev-table">
        <thead>
          <tr>
            <th>输出</th>
            <th>ID</th>
            <th>模型</th>
            <th>状态</th>
            <th>实际积分</th>
            <th>创建时间</th>
            <th class="dev-col-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in displayedItems" :key="item.task_id">
            <td>
              <RouterLink
                class="dev-req-thumb"
                :to="{
                  name: 'developer-history',
                  params: { taskId: item.task_id },
                  query: { ...route.query, app: active.id },
                }"
              >
                <img
                  v-if="item.outputs?.[0]?.type === 'image'"
                  :src="item.outputs[0].url"
                  alt=""
                />
                <span v-else-if="item.outputs?.length">{{
                  item.outputs[0]!.type.toUpperCase()
                }}</span>
                <span v-else>—</span>
              </RouterLink>
            </td>
            <td>
              <div class="dev-id-cell">
                <code>{{ item.task_id }}</code>
                <RouterLink
                  class="dev-cell-icon"
                  title="查看任务详情"
                  aria-label="查看任务详情"
                  :to="{
                    name: 'developer-history',
                    params: { taskId: item.task_id },
                    query: { ...route.query, app: active.id },
                  }"
                  >↗</RouterLink
                >
                <button
                  type="button"
                  class="dev-cell-icon"
                  title="复制任务 ID"
                  aria-label="复制任务 ID"
                  @click="copyId(item.task_id)"
                >
                  <CopyDocument />
                </button>
              </div>
            </td>
            <td>
              <RouterLink
                class="dev-underlined-link"
                :to="
                  models.some((m) => m.id === item.model)
                    ? go('developer-model', { modelId: item.model })
                    : go('developer-history', {}, { model: item.model })
                "
                >{{ item.model }}</RouterLink
              >
            </td>
            <td>
              <span class="dev-status pill" :data-state="item.status">{{
                statuses[item.status] || item.status
              }}</span>
            </td>
            <td class="dev-tabular">
              {{
                isTerminal(item.status) ? points(item.charged_points) : "待结算"
              }}
            </td>
            <td class="dev-tabular">{{ dateTime(item.created_at) }}</td>
            <td class="dev-col-right">
              <div class="dev-inline-ops">
                <RouterLink
                  class="dev-op-btn"
                  :to="{
                    name: 'developer-history',
                    params: { taskId: item.task_id },
                    query: { ...route.query, app: active.id },
                  }"
                  >详情</RouterLink
                >
                <RouterLink
                  v-if="
                    models.some((m) => m.id === item.model && !isTextModel(m))
                  "
                  class="dev-op-btn"
                  :to="
                    go(
                      'developer-model',
                      { modelId: item.model },
                      { reuse: item.task_id },
                    )
                  "
                  >复用</RouterLink
                >
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="dev-empty padded">当前筛选条件下没有预测请求记录。</p>
    <div v-if="data && data.total > 0" class="dev-pager padded-bar">
      <button type="button" :disabled="page === 1" @click="page--">
        ‹ 上一个
      </button>
      <select v-model.number="size" aria-label="每页条数">
        <option :value="10">每页 10 条</option>
        <option :value="20">每页 20 条</option>
      </select>
      <button
        type="button"
        :disabled="page * size >= data.total"
        @click="page++"
      >
        下一个 ›
      </button>
    </div>
  </section>

  <div class="dev-info-banner">
    <span aria-hidden="true">ⓘ</span>
    <span
      >积分消费明细与充值流水可前往
      <RouterLink :to="go('developer-billing')">账单与用量 ↗</RouterLink>
    </span>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { CopyDocument, Refresh, Right } from "@element-plus/icons-vue";
import { api, dateTime, isTerminal, points, statuses } from "./api";
import { isTextModel } from "./model-access";
import { useResource, useWorkspace } from "./workspace";
import { useTaskReader } from "./task-reader";
import TaskOutput from "./TaskOutput.vue";

const route = useRoute();
const router = useRouter();
const { active, go, models, usage, wallet } = useWorkspace();

const page = ref(1);
const size = ref(10);
const showApiOnly = ref(false);
const id = computed(() => String(route.params.taskId || ""));
const model = computed(() => String(route.query.model || ""));
const status = computed(() => String(route.query.status || ""));

watch([active, model, status, size, showApiOnly], () => {
  page.value = 1;
});

const {
  task,
  problem,
  loading: reading,
  retry,
} = useTaskReader(() => [active.value?.id ?? "", id.value]);

const { data, error, loading, refresh } = useResource(() => {
  const app = active.value?.id;
  const filter = {
    limit: size.value,
    offset: (page.value - 1) * size.value,
    model: model.value,
    status: status.value,
    source: showApiOnly.value ? "api" : undefined,
  };
  return app ? () => api.history(app, filter) : null;
});

const displayedItems = computed(() => data.value?.items ?? []);

watch(
  () => task.value?.status,
  (current, prior) => {
    if (prior && current && !isTerminal(prior) && isTerminal(current)) {
      refresh();
      usage.refresh();
      wallet.refresh();
    }
  },
);

function setFilter(name: string, value: string) {
  void router.replace({
    name: "developer-history",
    params: { taskId: "" },
    query: { ...route.query, [name]: value || undefined },
  });
}

async function copyId(val: string) {
  try {
    await navigator.clipboard.writeText(val);
  } catch {
    /* Clipboard is optional. */
  }
}
</script>
