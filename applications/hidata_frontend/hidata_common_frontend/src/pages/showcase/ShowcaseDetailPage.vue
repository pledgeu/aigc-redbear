<template>
  <div class="showcase-detail-page">
    <header class="showcase-detail-header">
      <button type="button" @click="router.push('/home')">返回首页</button>
      <span>作品广场</span>
    </header>

    <p v-if="mockEnabled" class="showcase-demo-notice" role="status">
      本地作品演示 · “做同款”仅加入当前会话的演示项目，不创建真实画布。
    </p>
    <main v-if="project" class="showcase-detail-main">
      <div class="showcase-detail-titlebar">
        <div>
          <small>画布作品</small>
          <h1>{{ project.title }}</h1>
        </div>
        <div class="showcase-detail-actions">
          <button type="button" @click="openReplay">查看制作过程</button>
          <button
            class="is-primary"
            type="button"
            :disabled="remixing"
            @click="remix"
          >
            {{ remixing ? "正在复制…" : "复制项目" }}
          </button>
        </div>
      </div>

      <p v-if="replayError" class="showcase-replay-warning" role="alert">
        {{ replayError
        }}<button type="button" @click="load">重试加载回放</button>
      </p>
      <section class="showcase-final-work" aria-label="最终作品">
        <video
          v-if="finalVideo"
          :src="finalVideo"
          :poster="finalPoster || undefined"
          controls
          playsinline
          preload="metadata"
        />
        <img
          v-else-if="finalPoster"
          :src="finalPoster"
          :alt="project.title"
          decoding="async"
        />
        <audio v-else-if="finalAudio" :src="finalAudio" controls />
        <pre
          v-else-if="finalText"
          style="white-space: pre-wrap; padding: 32px; line-height: 1.8"
          >{{ finalText }}</pre>
        <div v-else class="showcase-final-empty">
          <strong>该作品暂无媒体预览</strong>
          <span>可以查看制作过程了解完整创作流程。</span>
        </div>
      </section>
    </main>

    <main
      v-else
      class="showcase-detail-state"
      :role="loading ? 'status' : 'alert'"
    >
      <span v-if="loading">正在加载作品…</span>
      <template v-else>
        <strong>作品加载失败</strong>
        <span>{{ error }}</span>
        <button type="button" @click="load">重新加载</button>
      </template>
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { mockEnabled } from "@/shared/config/runtime";
import { useShowcaseRemix } from "./model/use-showcase-remix";
import { useRoute, useRouter } from "vue-router";
import {
  showcaseApi,
  hydrateShowcaseSnapshot,
  type ShowcaseProject,
  type ShowcaseReplay,
} from "@/shared/api/showcase";

const route = useRoute();
const router = useRouter();
const loading = ref(true);
const replayError = ref("");
let active = true,
  loadVersion = 0;
const error = ref("");
const project = ref<ShowcaseProject | null>(null);
const replay = ref<ShowcaseReplay | null>(null);

const publicId = computed(() => String(route.params.publicId || ""));
const finalNode = computed(() => {
  if (!replay.value) return null;
  const snapshot = hydrateShowcaseSnapshot(replay.value);
  const payload = snapshot.project || snapshot;
  return (
    payload.nodes?.find(
      (node: Record<string, any>) => node.id === payload.shared_node_id,
    ) || null
  );
});
const finalVideo = computed(() =>
  project.value?.cover_media_type === "video"
    ? project.value.cover_url || ""
    : project.value?.share_scope === "node"
      ? ""
      : [...(replay.value?.resources || [])]
          .reverse()
          .find((item) => item.media_type === "video")?.access_url || "",
);
const finalAudio = computed(() =>
  project.value?.cover_media_type === "audio" ? project.value.cover_url : "",
);
const finalText = computed(() =>
  finalNode.value?.type === "text"
    ? finalNode.value.outputText || finalNode.value.outputs?.text || finalNode.value.inputs?.prompt || ""
    : "",
);
const finalPoster = computed(() =>
  project.value?.cover_media_type === "image"
    ? project.value.cover_url || ""
    : "",
);

const load = async () => {
  const version = ++loadVersion;
  loading.value = true;
  error.value = "";
  replayError.value = "";
  project.value = null;
  replay.value = null;
  const [detail, snapshot] = await Promise.allSettled([
    showcaseApi.getProject(publicId.value),
    showcaseApi.getReplay(publicId.value),
  ]);
  if (!active || version !== loadVersion) return;
  if (detail.status === "fulfilled") {
    project.value = detail.value;
    if (snapshot.status === "fulfilled") replay.value = snapshot.value;
    else replayError.value = "作品已加载，创作回放暂时不可用。请稍后重试。";
  } else
    error.value =
      detail.reason instanceof Error
        ? detail.reason.message
        : "作品不存在或已下架";
  loading.value = false;
};

const openReplay = () =>
  router.push(`/showcase/${encodeURIComponent(publicId.value)}/replay`);

const { remixing, remix } = useShowcaseRemix(
  () => publicId.value,
  () => project.value?.title || "作品",
);
watch(publicId, () => void load(), { immediate: true });
onBeforeUnmount(() => {
  active = false;
  loadVersion++;
});
</script>

<style scoped src="./showcase-detail.css"></style>
<style>
body:has(.showcase-detail-page) {
  margin: 0;
}
</style>
