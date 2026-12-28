<script setup lang="ts">
import { workspaceUrl } from "@hidata/frontend-sdk/workspace-navigation";
import { isShowcaseProject } from "@hidata/frontend-sdk/showcase";
import { ref, onMounted, onBeforeUnmount, watch } from "vue";
import { authFetch } from "../../../shared/api/auth";
type Material = {
  public_id: string;
  title: string;
  cover_url?: string;
  cover_media_type?: string;
  library_name?: string;
  destination?: string;
  author: { username?: string };
};
const rows = ref<Material[]>([]),
  destination = ref("users"),
  name = ref(""),
  loading = ref(false),
  error = ref(""),
  total = ref(0),
  offset = ref(0);
let version = 0;
function detailUrl(id: string, process = false) {
  return workspaceUrl(`/showcase/${encodeURIComponent(id)}${process ? "/replay" : ""}`);
}
async function load(next = 0) {
  const request = ++version;
  loading.value = true;
  error.value = "";
  rows.value = [];
  try {
    const query = new URLSearchParams({
      destination: destination.value,
      offset: String(next),
      limit: "20",
    });
    if (destination.value === "library" && name.value.trim())
      query.set("library_name", name.value.trim());
    const response = await authFetch(`/api/showcase/materials?${query}`);
    const result = await response.json();
    if (!response.ok || result.code !== 200)
      throw new Error(result.message || "分享素材暂时无法读取");
    if (request !== version) return;
    rows.value = result.data.items.filter(isShowcaseProject);
    total.value = result.data.total;
    offset.value = next;
  } catch (cause) {
    if (request === version)
      error.value = cause instanceof Error ? cause.message : "素材加载失败";
  } finally {
    if (request === version) loading.value = false;
  }
}
watch(destination, () => void load());
onMounted(() => void load());
onBeforeUnmount(() => {
  version++;
});
</script>
<template>
  <div class="shared-library">
    <form @submit.prevent="load()">
      <select v-model="destination" aria-label="分享位置">
        <option value="users">分享给我的</option>
        <option value="library">共享素材库</option>
        <option value="square">素材广场</option></select
      ><input
        v-if="destination === 'library'"
        v-model="name"
        placeholder="素材库名称"
        aria-label="素材库名称"
        maxlength="50"
      /><button :disabled="loading">查找</button>
    </form>
    <p>管理员审核发布的素材。查看制作过程后，可复制为自己的画布项目。</p>
    <p v-if="loading" role="status">正在加载…</p>
    <p v-else-if="error" role="alert">
      {{ error }} <button @click="load()">重试</button>
    </p>
    <p v-else-if="!rows.length">暂无已发布素材</p>
    <article v-for="item in rows" :key="item.public_id">
      <img
        v-if="item.cover_media_type === 'image'"
        :src="item.cover_url"
        :alt="item.title"
        loading="lazy"
      /><video
        v-else-if="item.cover_media_type === 'video'"
        :src="item.cover_url"
        muted
        preload="metadata"
      /><span v-else class="placeholder">◇</span>
      <div>
        <strong>{{ item.title }}</strong
        ><small
          >{{ item.destination === "users" ? "分享给我的" : item.library_name || "作品广场" }} ·
          {{ item.author.username || "创作者" }}</small
        >
        <nav>
          <a :href="detailUrl(item.public_id)" target="_blank" rel="noopener"
            >查看作品</a
          ><a
            :href="detailUrl(item.public_id, true)"
            target="_blank"
            rel="noopener"
            >查看制作过程 ↗</a
          >
        </nav>
      </div>
    </article>
    <footer v-if="total > 20">
      <button :disabled="loading || offset === 0" @click="load(offset - 20)">
        上一页</button
      ><span>{{ offset + 1 }} / {{ total }}</span
      ><button
        :disabled="loading || offset + 20 >= total"
        @click="load(offset + 20)"
      >
        下一页
      </button>
    </footer>
  </div>
</template>
<style scoped>
.shared-library {
  padding: 16px;
  overflow: auto;
  min-height: 0;
  flex: 1;
  color: #ddd;
}
.shared-library form {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.shared-library input {
  width: 140px;
}
.shared-library select,
.shared-library input,
.shared-library button {
  font: inherit;
  color: inherit;
  border: 1px solid #ffffff25;
  background: #242424;
  border-radius: 7px;
  padding: 8px;
  font-size: 12px;
}
.shared-library p,
.shared-library small {
  color: #999;
  font-size: 12px;
  line-height: 1.8;
}
.shared-library article {
  display: flex;
  gap: 12px;
  padding: 16px 0;
  border-bottom: 1px solid #ffffff15;
}
.shared-library article > img,
.shared-library article > video,
.placeholder {
  width: 80px;
  height: 68px;
  border-radius: 8px;
  object-fit: cover;
  background: #333;
  flex-shrink: 0;
}
.placeholder {
  display: grid;
  place-items: center;
}
.shared-library article > div {
  min-width: 0;
}
.shared-library strong {
  display: block;
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.shared-library small {
  display: block;
  margin: 5px 0;
}
.shared-library nav {
  display: flex;
  gap: 12px;
}
.shared-library a {
  font-size: 12px;
  color: #ddd;
  text-decoration: none;
}
.shared-library a:hover {
  text-decoration: underline;
}
.shared-library footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 20px;
}
</style>
