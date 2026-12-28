<template>
  <div class="output-video">
    <video
      ref="player"
      :src="src"
      :poster="visible ? poster : undefined"
      :preload="visible && !(lazy && poster) ? 'metadata' : 'none'"
      :controls="!failed && (started || !lazy || !poster)"
      playsinline
      aria-label="生成的视频"
      @loadedmetadata="
        ready = true;
        emit('ready');
      "
      @play="started = true"
      @error="emit('error')"
    ></video>
    <div v-if="failed" class="video-error" role="alert">
      <span>视频暂时无法预览</span>
      <button type="button" class="dev-action sm" @click="emit('retry')">
        重试
      </button>
    </div>
    <template v-else-if="!started">
      <button type="button" class="play" aria-label="播放视频" @click="play">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path
            fill="currentColor"
            d="M7 4a1 1 0 0 1 1.5-.86l13 8a1 1 0 0 1 0 1.72l-13 8A1 1 0 0 1 7 20Z"
          />
        </svg>
      </button>
      <span v-if="visible && !poster && !ready" class="loading" role="status">
        正在加载预览…
      </span>
    </template>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";

const props = defineProps<{
  src: string;
  poster?: string;
  lazy?: boolean;
  failed: boolean;
}>();
const emit = defineEmits<{ ready: []; error: []; retry: [] }>();
const player = ref<HTMLVideoElement>();
const started = ref(false);
const ready = ref(false);
// Keep the poster bound. Removing it on loadeddata can leave desktop Chrome
// black while paused, even at HAVE_ENOUGH_DATA. Native playback hides it.
const visible = ref(!props.lazy);
let observer: IntersectionObserver | undefined;

onMounted(() => {
  if (!props.lazy || !player.value) return;
  if (typeof IntersectionObserver === "undefined") {
    visible.value = true;
    return;
  }
  observer = new IntersectionObserver(
    (entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        visible.value = true;
        observer?.disconnect();
      }
    },
    { rootMargin: "160px" },
  );
  observer.observe(player.value);
});
onBeforeUnmount(() => observer?.disconnect());

async function play() {
  const video = player.value;
  if (!video) return;
  try {
    await video.play();
  } catch (error) {
    // A pause or unmount can interrupt a pending play request.
    if (
      player.value === video &&
      !(error instanceof DOMException && error.name === "AbortError")
    )
      emit("error");
  }
}
</script>

<style scoped>
.output-video {
  position: relative;
  background: #0b0b0e;
}
.output-video video {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.play {
  position: absolute;
  inset: 0;
  margin: auto;
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  color: white;
  border: 1px solid #ffffff61;
  border-radius: 50%;
  background: #09090baa;
  box-shadow: 0 2px 12px #0003;
}
.play:hover,
.play:focus-visible {
  background: #09090bde;
  border-color: white;
}
.play svg {
  width: 22px;
  height: 22px;
}
.loading {
  position: absolute;
  top: 12px;
  left: 12px;
  color: #eee;
  font-size: 12px;
  pointer-events: none;
}
.video-error {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 10px;
  background: #0b0b0e;
  color: var(--ws-muted);
  font-size: 13px;
}
</style>
