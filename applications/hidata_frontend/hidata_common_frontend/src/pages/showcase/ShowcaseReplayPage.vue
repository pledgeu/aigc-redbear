<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { hydrateShowcaseSnapshot, showcaseApi } from "@/shared/api/showcase";
import { useShowcaseRemix } from "./model/use-showcase-remix";
import CanvasProcessViewer from "@/features/showcase/ui/CanvasProcessViewer.vue";
const route = useRoute(),
  router = useRouter();
const publicId = computed(() => String(route.params.publicId || ""));
const document = ref<Record<string, any> | null>(null),
  replayType = ref("canvas");
const resources = ref<
  Awaited<ReturnType<typeof showcaseApi.getReplay>>["resources"]
>([]);
const loading = ref(true),
  error = ref("");
let loadVersion = 0;
const title = computed(() => String(document.value?.title || "制作过程"));
const { remixing, remix } = useShowcaseRemix(
  () => publicId.value,
  () => title.value,
);
const close = () =>
  router.push(`/showcase/${encodeURIComponent(publicId.value)}`);
async function load() {
  const version = ++loadVersion;
  loading.value = true;
  error.value = "";
  document.value = null;
  try {
    const replay = await showcaseApi.getReplay(publicId.value);
    if (version !== loadVersion) return;
    replayType.value = replay.project_type;
    resources.value = replay.resources;
    const snapshot = hydrateShowcaseSnapshot(replay);
    document.value = snapshot.project || snapshot;
  } catch (cause) {
    if (version === loadVersion)
      error.value = cause instanceof Error ? cause.message : "无法加载作品回放";
  } finally {
    if (version === loadVersion) loading.value = false;
  }
}
watch(publicId, load, { immediate: true });
onBeforeUnmount(() => {
  loadVersion++;
});
</script>
<template>
  <CanvasProcessViewer
    v-if="document && replayType === 'canvas'"
    :document="document"
    :copying="remixing"
    @copy="remix"
    @close="close"
  />
  <main v-else-if="document" class="showcase-domain-replay">
    <header>
      <h1>{{ title }}</h1>
      <button @click="close">返回作品</button
      ><button :disabled="remixing" @click="remix">
        {{ remixing ? "正在复制…" : "复制项目" }}
      </button>
    </header>
    <p>{{ document.description }}</p>
    <div class="showcase-domain-grid">
      <article v-for="resource in resources" :key="resource.logical_key">
        <video
          v-if="resource.media_type === 'video'"
          :src="resource.access_url"
          controls
          preload="metadata"
        /><audio
          v-else-if="resource.media_type === 'audio'"
          :src="resource.access_url"
          controls
        /><img
          v-else-if="resource.media_type === 'image'"
          :src="resource.access_url"
          :alt="resource.resource_role"
        />
        <p>{{ resource.resource_role }}</p>
      </article>
    </div>
  </main>
  <main
    v-else
    class="showcase-replay-state"
    :role="loading ? 'status' : 'alert'"
  >
    <span v-if="loading">正在加载只读画布…</span
    ><template v-else
      ><strong>回放加载失败</strong><span>{{ error }}</span
      ><button @click="load">重新加载</button
      ><button @click="close">返回作品</button></template
    >
  </main>
</template>
<style
  scoped
  src="../../features/showcase/ui/canvas-process-viewer.css"
></style>
