<template>
  <div class="review-fields">
    <template v-if="entries">
      <template v-for="[key, item] in entries" :key="key">
        <details
          v-if="item !== null && typeof item === 'object'"
          :open="depth < 1"
          :class="{ 'record-card': Array.isArray(value) }"
        >
          <summary>
            {{ recordTitle(item, key)
            }}<small v-if="Array.isArray(item)">（{{ item.length }} 项）</small>
          </summary>
          <ReviewFields :value="item" :depth="depth + 1" :field="key" />
        </details>
        <label v-else class="review-field"
          ><span>{{ labels[key] || key }}</span
          ><ReviewFields :value="item" :depth="depth + 1" :field="key"
        /></label>
      </template>
      <p v-if="!entries.length" class="empty-field">暂无已保存内容</p>
    </template>
    <template v-else>
      <video v-if="media === 'video'" :src="safeUrl" controls preload="none" />
      <audio
        v-else-if="media === 'audio'"
        :src="safeUrl"
        controls
        preload="none"
      />
      <a
        v-else-if="media === 'image'"
        :href="safeUrl"
        target="_blank"
        rel="noopener noreferrer"
        ><img :src="safeUrl" loading="lazy" alt="项目素材"
      /></a>
      <textarea
        v-if="
          typeof value === 'string' &&
          (value.length > 100 || /prompt|script|text|description/i.test(field))
        "
        :value="value"
        readonly
        :aria-label="labels[field] || field"
        :rows="Math.min(12, Math.max(3, value.split('\n').length))"
      />
      <input
        v-else
        :value="value == null ? '—' : String(value)"
        readonly
        :aria-label="labels[field] || field"
      />
    </template>
  </div>
</template>
<script setup lang="ts">
import { computed } from "vue";
import { reviewMediaUrl } from "@/features/project-review/model/review-data";
const props = withDefaults(
  defineProps<{ value: unknown; depth?: number; field?: string }>(),
  { depth: 0, field: "" },
);
const entries = computed(() =>
  props.value !== null && typeof props.value === "object"
    ? Object.entries(props.value)
    : undefined,
);
const labels: Record<string, string> = {
  id: "编号",
  name: "名称",
  title: "名称",
  prompt: "提示词",
  params: "生成参数",
  settings: "项目设置",
  assets: "素材",
  tasks: "生成任务",
  shots: "分镜",
  nodes: "节点",
  edges: "连线",
  metadata: "详细信息",
  status: "状态",
  duration: "时长",
  model: "模型",
  ratio: "画面比例",
};
const safeUrl = computed(() => reviewMediaUrl(props.value));
const media = computed(() =>
  !safeUrl.value
    ? ""
    : /video|\.mp4|\.webm/i.test(props.field + safeUrl.value)
      ? "video"
      : /audio|\.mp3|\.wav/i.test(props.field + safeUrl.value)
        ? "audio"
        : /image|thumbnail|preview|cover|\.png|\.jpe?g|\.webp/i.test(
              props.field + safeUrl.value,
            )
          ? "image"
          : "",
);
function recordTitle(item: object, key: string) {
  const record = item as Record<string, unknown>;
  return String(
    record.title ||
      record.name ||
      labels[key] ||
      (Array.isArray(props.value) ? `第 ${Number(key) + 1} 项` : key),
  );
}
</script>
<style scoped src="./review-fields.css"></style>
