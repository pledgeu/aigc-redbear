<script setup lang="ts">
import { computed, ref } from "vue";
export type ReferencePickerItem = {
  id: string;
  name: string;
  url: string;
  previewUrl?: string;
  nodeId?: string;
};
const props = defineProps<{
  canvasItems: ReferencePickerItem[];
  projectItems: ReferencePickerItem[];
  loading: boolean;
  error?: string;
  selectedUrls: string[];
}>();
const emit = defineEmits<{
  close: [];
  loadProject: [];
  select: [item: ReferencePickerItem];
  upload: [];
}>();
const tab = ref("canvas"),
  query = ref("");
const items = computed(() =>
  (tab.value === "canvas" ? props.canvasItems : props.projectItems).filter(
    (item) =>
      item.name
        .toLocaleLowerCase()
        .includes(query.value.trim().toLocaleLowerCase()),
  ),
);
function selectTab(value: string) {
  tab.value = value;
  query.value = "";
  if (value === "project") emit("loadProject");
}
</script>
<template>
  <div
    class="reference-picker-backdrop"
    @pointerdown.stop
    @mousedown.stop
    @click.self="emit('close')"
  >
    <section
      role="dialog"
      aria-modal="true"
      aria-label="添加参考素材"
      class="reference-picker-dialog"
    >
      <header>
        <strong>添加参考素材</strong
        ><button type="button" @click="emit('close')">关闭</button>
      </header>
      <nav aria-label="参考素材来源">
        <button
          v-for="entry in [
            { id: 'canvas', label: '当前画布' },
            { id: 'project', label: '项目素材' },
            { id: 'upload', label: '本地上传' },
          ]"
          :key="entry.id"
          type="button"
          :aria-pressed="tab === entry.id"
          @click="selectTab(entry.id)"
        >
          {{ entry.label }}
        </button>
      </nav>
      <input
        v-if="tab !== 'upload'"
        v-model="query"
        placeholder="搜索参考素材"
        aria-label="搜索参考素材"
      />
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="loading && tab === 'project'">正在读取项目素材…</p>
      <div v-else-if="tab === 'upload'">
        <p>
          上传图片作为参考，继续使用可恢复的素材上传链路，上传完成前不会提交生成。
        </p>
        <button type="button" @click="emit('upload')">选择本地图片</button>
      </div>
      <div v-else class="reference-picker-grid">
        <button
          v-for="item in items"
          :key="item.id"
          type="button"
          :disabled="selectedUrls.includes(item.url)"
          :aria-label="`引用：${item.name}`"
          @click="emit('select', item)"
        >
          <img
            :src="item.previewUrl || item.url"
            :alt="item.name"
            loading="lazy"
          /><span
            >{{ item.name
            }}{{ selectedUrls.includes(item.url) ? " · 已引用" : "" }}</span
          >
        </button>
        <p v-if="!items.length">暂无可选图片</p>
      </div>
    </section>
  </div>
</template>
<style scoped>
.reference-picker-backdrop {
  position: fixed;
  inset: 0;
  background: #0009;
  z-index: 650;
  display: grid;
  place-items: center;
  padding: 14px;
}
.reference-picker-dialog {
  background: #22242d;
  color: #eee;
  width: min(900px, 100%);
  max-height: 85dvh;
  overflow: auto;
  padding: 24px;
  border: 1px solid #555;
  border-radius: 18px;
}
.reference-picker-dialog header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.reference-picker-dialog button {
  padding: 10px 14px;
  border: 1px solid #555;
  border-radius: 8px;
  background: #333542;
  color: inherit;
  cursor: pointer;
}
.reference-picker-dialog button[aria-pressed="true"] {
  background: #6850b8;
}
.reference-picker-dialog button:disabled {
  opacity: 0.5;
}
.reference-picker-dialog nav {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin: 20px 0;
}
.reference-picker-dialog input {
  box-sizing: border-box;
  width: 100%;
  padding: 12px;
  margin-bottom: 16px;
  background: #14151b;
  color: inherit;
  border: 1px solid #666;
  border-radius: 8px;
}
.reference-picker-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(130px, 1fr));
  gap: 12px;
}
.reference-picker-grid img {
  width: 100%;
  height: 120px;
  object-fit: contain;
}
.reference-picker-grid span {
  display: block;
  overflow-wrap: anywhere;
}
</style>
