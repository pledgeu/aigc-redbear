<template>
  <section class="dev-card dev-panel dev-gap" aria-label="最近生成结果">
    <div class="dev-panel-heading">
      <h2>最近生成</h2>
      <button class="dev-action sm" @click="refresh">刷新结果</button>
    </div>
    <p class="dev-caption">
      当前应用在此模型下的生成结果。图片可放大，音视频可播放，所有结果均可下载。
    </p>
    <p v-if="loading" class="dev-empty">正在读取结果…</p>
    <p v-else-if="error" class="dev-error">{{ error }}</p>
    <div v-else-if="data?.items.length" class="recent-grid">
      <article v-for="item in data.items" :key="item.task_id">
        <button
          type="button"
          class="dev-action sm"
          :disabled="busy"
          @click="$emit('preview', item)"
        >
          在预览区查看
        </button>
        <TaskOutput :task="item" />
      </article>
    </div>
    <p v-else class="dev-empty">生成完成后会显示在这里。</p>
  </section>
</template>
<script setup lang="ts">
import { watch } from "vue";
import { api, type Generation } from "./api";
import { useResource, useWorkspace } from "./workspace";
import TaskOutput from "./TaskOutput.vue";
const props = defineProps<{
  model: string;
  refreshKey?: string;
  busy?: boolean;
}>();
defineEmits<{ preview: [task: Generation] }>();
const { active } = useWorkspace();
const { data, error, loading, refresh } = useResource(() =>
  active.value
    ? () =>
        api.history(active.value!.id, {
          model: props.model,
          status: "succeeded",
          offset: 0,
          limit: 6,
        })
    : null,
);
watch(
  () => props.refreshKey,
  () => refresh(),
);
</script>
<style scoped>
.recent-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr));
  gap: 20px;
}
.recent-grid article {
  border: 1px solid #303036;
  padding: 16px;
  min-width: 0;
}
</style>
