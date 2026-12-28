<template>
  <section v-if="id" class="dev-card dev-panel dev-gap-bottom">
    <div class="dev-panel-heading compact">
      <h1>预测详情</h1>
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
        <RouterLink
          class="dev-action sm"
          :to="{
            name: 'developer-history',
            params: { taskId: '' },
            query: route.query,
          }"
          >关闭</RouterLink
        >
      </div>
    </div>
    <p v-if="problem" class="dev-alert" role="alert">
      {{ problem }} <button type="button" @click="retry">重试</button>
    </p>
    <p v-else-if="reading" class="dev-empty">正在查询任务…</p>
    <template v-if="task">
      <TaskOutput :task="task" :app="active?.id" />
      <dl class="dev-dl">
        <div>
          <dt>模型</dt>
          <dd>
            <code v-if="visibleIds.has(task.model)">{{ modelPath({ id: task.model }) }}</code>
            <span v-else>其他模型</span>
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
              model: visibleIds.has(task.model) ? task.model : undefined,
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

  <RequestActivity v-else @settled="refreshUsage" />

  <div class="dev-info-banner">
    <span aria-hidden="true">ⓘ</span>
    <span
      >积分消费明细与充值流水可前往
      <RouterLink :to="go('developer-billing')">账单与用量 ↗</RouterLink>
    </span>
  </div>
</template>

<script setup lang="ts">
import { computed, watch } from "vue";
import { useRoute } from "vue-router";
import { Right } from "@element-plus/icons-vue";
import { dateTime, isTerminal } from "./api";
import { isTextModel, modelPath } from "./model-access";
import { useWorkspace } from "./workspace";
import { useTaskReader } from "./task-reader";
import TaskOutput from "./TaskOutput.vue";
import RequestActivity from "./RequestActivity.vue";

const route = useRoute();
const { active, go, models, visibleIds, usage, wallet } = useWorkspace();
const id = computed(() => String(route.params.taskId || ""));
const {
  task,
  problem,
  loading: reading,
  retry,
} = useTaskReader(() => [active.value?.id ?? "", id.value]);

function refreshUsage() {
  usage.refresh();
  wallet.refresh();
}

watch(task, (current, prior) => {
  if (
    prior &&
    current?.task_id === prior.task_id &&
    !isTerminal(prior.status) &&
    isTerminal(current.status)
  )
    refreshUsage();
});
</script>

<style scoped>
.dev-panel-heading {
  flex-wrap: wrap;
}
.dev-dl dd {
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>
