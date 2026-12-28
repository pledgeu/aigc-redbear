<script setup lang="ts">
import { isShowcaseProject } from "@hidata/frontend-sdk/showcase";
import { onBeforeUnmount, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { authFetch, hasAuthSession } from "../../shared/api/auth";
import { showcaseApi, type ShowcaseProject } from "../../shared/api/showcase";
import { mockEnabled } from "../../shared/config/runtime";
const router = useRouter();
const destination = ref("square"),
  library = ref(""),
  rows = ref<ShowcaseProject[]>([]);
const loading = ref(false),
  error = ref(""),
  total = ref(0),
  offset = ref(0);
let version = 0;
async function load(next = 0) {
  const current = ++version;
  loading.value = true;
  error.value = "";
  rows.value = [];
  try {
    if (mockEnabled) {
      const data = await showcaseApi.listProjects(12);
      if (current !== version) return;
      rows.value = destination.value === "square" ? data.items : [];
      total.value = rows.value.length;
      offset.value = 0;
      return;
    }
    if (!hasAuthSession()) throw new Error("登录后可浏览分享素材");
    const params = new URLSearchParams({
      destination: destination.value,
      offset: String(next),
      limit: "12",
    });
    if (destination.value === "library" && library.value.trim())
      params.set("library_name", library.value.trim());
    const response = await authFetch(`/api/showcase/materials?${params}`);
    const result = await response.json();
    if (!response.ok || result.code !== 200)
      throw new Error(result.message || "素材加载失败，请重试");
    if (current !== version) return;
    rows.value = result.data.items.filter(isShowcaseProject);
    total.value = result.data.total;
    offset.value = next;
  } catch (cause) {
    if (current === version)
      error.value = cause instanceof Error ? cause.message : "素材加载失败";
  } finally {
    if (current === version) loading.value = false;
  }
}
watch(destination, () => void load(), { immediate: true });
onBeforeUnmount(() => {
  version++;
});
</script>
<template>
  <section
    id="shared-materials"
    class="shared-gallery"
    aria-labelledby="shared-gallery-title"
  >
    <header>
      <div>
        <h2 id="shared-gallery-title">素材广场</h2>
        <p>发现创作灵感，查看制作过程，复制项目继续创作</p>
      </div>
      <button :disabled="loading" @click="load(0)">刷新</button>
    </header>
    <p v-if="mockEnabled">本地演示内容</p>
    <nav aria-label="分享素材位置">
      <button
        :class="{ active: destination === 'square' }"
        @click="destination = 'square'"
      >
        素材广场</button
      ><button
        :class="{ active: destination === 'library' }"
        @click="destination = 'library'"
      >
        共享素材库
      </button>
      <button :class="{ active: destination === 'users' }" @click="destination = 'users'">分享给我的</button>
    </nav>
    <form v-if="destination === 'library'" @submit.prevent="load(0)">
      <input
        v-model="library"
        aria-label="素材库名称"
        maxlength="50"
        placeholder="输入素材库名称；留空查看全部"
      /><button :disabled="loading">查找素材库</button>
    </form>
    <p v-if="loading" role="status">正在加载分享素材…</p>
    <p v-else-if="error" role="alert">
      {{ error }} <button @click="load(0)">重试</button>
    </p>
    <p v-else-if="!rows.length" class="empty">
      {{
        destination === "square"
          ? "还没有已审核发布的分享，去画布分享你的创作吧。"
          : destination === "users" ? "暂无管理员分享给你的画布或节点。" : "该素材库暂无已发布内容。"
      }}
    </p>
    <div v-else class="shared-gallery-grid">
      <article v-for="row in rows" :key="row.public_id">
        <button
          class="shared-cover"
          :aria-label="`查看 ${row.title}`"
          @click="router.push(`/showcase/${row.public_id}`)"
        >
          <video
            v-if="row.cover_media_type === 'video'"
            :src="row.cover_url || undefined"
            preload="metadata"
            muted
            playsinline
          />
          <img
            v-else-if="row.cover_url && row.cover_media_type === 'image'"
            :src="row.cover_url"
            :alt="row.title"
            loading="lazy"
          />
          <span v-else class="shared-placeholder">{{
            row.cover_media_type === "audio" ? "♫ 音频作品" : "◇ 创作画布"
          }}</span
          ><span class="shared-open">查看作品 ↗</span>
        </button>
        <h3>{{ row.title }}</h3>
        <p>
          {{ row.author.username || "创作者" }} ·
          {{ row.library_name || row.category || "画布创作" }}
        </p>
        <button
          class="process-link"
          @click="router.push(`/showcase/${row.public_id}/replay`)"
        >
          查看制作过程 →
        </button>
      </article>
    </div>
    <footer v-if="total > 12">
      <button :disabled="loading || offset === 0" @click="load(offset - 12)">
        上一页</button
      ><span
        >{{ offset + 1 }}–{{ Math.min(offset + 12, total) }} / {{ total }}</span
      ><button
        :disabled="loading || offset + 12 >= total"
        @click="load(offset + 12)"
      >
        下一页
      </button>
    </footer>
  </section>
</template>
<style scoped>
.shared-gallery {
  padding: 32px 0;
  color: inherit;
}
.shared-gallery header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 20px;
}
.shared-gallery h2 {
  font-size: 26px;
  margin: 0;
}
.shared-gallery p {
  opacity: 0.65;
  font-size: 13px;
  line-height: 1.7;
}
.shared-gallery button,
.shared-gallery input {
  font: inherit;
  color: inherit;
  border: 1px solid #8884;
  background: transparent;
  border-radius: 10px;
  padding: 10px 14px;
  cursor: pointer;
}
.shared-gallery button:disabled {
  opacity: 0.4;
  cursor: default;
}
.shared-gallery nav {
  display: flex;
  gap: 10px;
  margin: 20px 0;
}
.shared-gallery .active {
  background: #eceef5;
  color: #25262a;
}
.shared-gallery form {
  display: flex;
  gap: 10px;
  margin-bottom: 20px;
}
.shared-gallery input {
  width: 320px;
  max-width: 60%;
}
.shared-gallery-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 24px;
}
.shared-gallery-grid article {
  min-width: 0;
}
.shared-gallery .shared-cover {
  position: relative;
  padding: 0;
  width: 100%;
  aspect-ratio: 4/3;
  border: 0;
  overflow: hidden;
  background: #25272d;
}
.shared-cover img,
.shared-cover video {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.shared-placeholder {
  display: grid;
  place-items: center;
  height: 100%;
  color: #bbc0cc;
}
.shared-open {
  position: absolute;
  bottom: 12px;
  right: 12px;
  padding: 6px 10px;
  border-radius: 7px;
  background: #111b;
  color: white;
  font-size: 12px;
}
.shared-gallery h3 {
  font-size: 15px;
  margin: 12px 0 4px;
  min-height: 2.7em;
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.shared-gallery .process-link {
  border: 0;
  padding: 4px 0;
  font-size: 13px;
}
.shared-gallery footer {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 20px;
  margin: 24px;
}
.empty {
  padding: 36px;
  text-align: center;
  border: 1px dashed #8884;
  border-radius: 12px;
}
@media (max-width: 1100px) {
  .shared-gallery-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 700px) {
  .shared-gallery-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
