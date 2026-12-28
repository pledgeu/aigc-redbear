<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import DirectorPathEditor from "./DirectorPathEditor.vue";
import type { DirectorPath } from "../../../features/canvas/model/director-animation";
import type { DirectorScene } from "../../../features/canvas/model/director-studio";
import type {
  DirectorAnimation,
  DirectorEase,
} from "../../../features/canvas/model/director-animation";
const props = defineProps<{
  scene: DirectorScene;
  time: number;
  preview: boolean;
  playing: boolean;
  busy: boolean;
  ready: boolean;
  selectedIds: string[];
}>();
const emit = defineEmits<{
  seek: [time: number];
  play: [];
  restore: [];
  edit: [];
  key: [target: string];
  selectedKeys: [];
  change: [animation: DirectorAnimation];
  error: [message: string];
  path: [target: string | null];
  record: [destination: "download" | "canvas", format: "mp4" | "webm"];
}>();
function seekInput(event: Event) {
  const input = event.target as HTMLInputElement;
  if (!input.value || !Number.isFinite(input.valueAsNumber)) {
    input.value = props.time.toFixed(2);
    return;
  }
  emit(
    "seek",
    Math.max(0, Math.min(props.scene.animation.duration, input.valueAsNumber)),
  );
}
function selectedKeys() {
  if (props.selectedIds[0]) target.value = props.selectedIds[0];
  keyTime.value = props.time;
  emit("selectedKeys");
}
const showPath = ref(true);
const format = ref<"mp4" | "webm">("mp4");
const target = ref(""),
  keyTime = ref<number | null>(null);
watch(
  () => props.selectedIds.join(","),
  () => {
    target.value = props.selectedIds.length === 1 ? props.selectedIds[0]! : "";
    keyTime.value = null;
  },
  { immediate: true },
);
watch(
  () => props.scene.objects.map((item) => item.id).join(","),
  () => {
    if (
      target.value &&
      !props.scene.objects.some((item) => item.id === target.value)
    ) {
      target.value = "";
      keyTime.value = null;
    }
  },
);
const track = computed(() =>
  props.scene.animation.tracks.find((item) => item.target === target.value),
);
const key = computed(() =>
  track.value?.keys.find((item) => item.time === keyTime.value),
);
const count = computed(() =>
  props.scene.animation.tracks.reduce((n, item) => n + item.keys.length, 0),
);
const locked = computed(
  () => !!props.scene.objects.find((item) => item.id === target.value)?.locked,
);
const nextKey = computed(() =>
  track.value?.keys.find((k) => key.value && k.time > key.value.time),
);
watch(
  [target, showPath],
  () => emit("path", showPath.value ? target.value : null),
  { immediate: true },
);
onBeforeUnmount(() => emit("path", null));
function pathChange(path: DirectorPath | undefined) {
  change((next) => {
    const k = next.tracks
      .find((t) => t.target === target.value)
      ?.keys.find((k) => k.time === keyTime.value);
    if (k) {
      if (path) k.path = path;
      else delete k.path;
    }
  });
}
function change(action: (animation: DirectorAnimation) => void) {
  if (props.busy || props.playing) return;
  const next = JSON.parse(
    JSON.stringify(props.scene.animation),
  ) as DirectorAnimation;
  action(next);
  emit("change", next);
}
function duration(event: Event) {
  const input = event.target as HTMLInputElement,
    value = Number(input.value);
  const last = Math.max(
    0,
    ...props.scene.animation.tracks.flatMap((item) =>
      item.keys.map((k) => k.time),
    ),
  );
  if (!Number.isFinite(value) || value < Math.max(1, last) || value > 60) {
    input.value = String(props.scene.animation.duration);
    emit(
      "error",
      `时长需在 ${Math.max(1, last)}–60 秒之间；请先移走末尾关键帧再缩短`,
    );
    return;
  }
  change((next) => {
    next.duration = value;
  });
}
function retime(event: Event) {
  const input = event.target as HTMLInputElement,
    value = Math.round(Number(input.value) * 100) / 100;
  if (!key.value) return;
  if (
    !Number.isFinite(value) ||
    value < 0 ||
    value > props.scene.animation.duration ||
    track.value?.keys.some((k) => k.time === value && k.time !== keyTime.value)
  ) {
    input.value = String(keyTime.value);
    emit("error", "时刻需在时间轴范围内，且不能与同轨关键帧重合");
    return;
  }
  change((next) => {
    const keys = next.tracks.find((item) => item.target === target.value)!.keys;
    keys.find((k) => k.time === keyTime.value)!.time = value;
    keys.sort((a, b) => a.time - b.time);
  });
  keyTime.value = value;
  emit("seek", value);
}
function easing(event: Event) {
  change((next) => {
    const k = next.tracks
      .find((item) => item.target === target.value)
      ?.keys.find((k) => k.time === keyTime.value);
    if (k) k.ease = (event.target as HTMLSelectElement).value as DirectorEase;
  });
}
function removeKey() {
  change((next) => {
    next.tracks = next.tracks
      .map((item) => ({
        ...item,
        keys: item.keys.filter(
          (k) => item.target !== target.value || k.time !== keyTime.value,
        ),
      }))
      .filter((item) => item.keys.length) as DirectorAnimation["tracks"];
  });
  keyTime.value = null;
}
function fromShots() {
  if (props.scene.shots.length < 2) return;
  let time = 0;
  const keys = props.scene.shots.map((shot, index) => {
    if (index) time += props.scene.shots[index - 1]!.duration;
    return {
      time,
      ease: "smooth" as const,
      value: JSON.parse(JSON.stringify(shot.camera)),
    };
  });
  if (time > 60) {
    emit("error", "镜头序列超过 60 秒，请先缩短运镜时长");
    return;
  }
  if (
    count.value -
      (props.scene.animation.tracks.find((item) => !item.target)?.keys.length ||
        0) +
      keys.length >
    320
  ) {
    emit("error", "关键帧总量超过 320");
    return;
  }
  change((next) => {
    next.duration = Math.max(next.duration, time);
    next.tracks = [
      ...next.tracks.filter((item) => item.target),
      { target: "", keys },
    ];
  });
  target.value = "";
  keyTime.value = null;
}
</script>
<template>
  <section class="director-timeline" aria-label="动画关键帧时间轴">
    <div class="director-timeline-toolbar director-timeline-sticky">
      <button :disabled="busy || !ready || !count" @click="emit('play')">
        {{ playing ? "暂停动画" : "播放动画" }}
      </button>
      <label
        >时长
        <input
          aria-label="动画时长"
          type="number"
          min="1"
          max="60"
          step="0.1"
          :value="scene.animation.duration"
          :disabled="busy || playing"
          @change="duration"
        />
        秒</label
      >
      <label
        >当前<input
          aria-label="播放头时刻"
          type="number"
          min="0"
          :max="scene.animation.duration"
          step="0.01"
          :value="time.toFixed(2)"
          :disabled="busy || playing || !ready"
          @change="seekInput"
        />秒</label
      >
      <button v-if="preview" :disabled="busy" @click="emit('restore')">
        返回布景
      </button>
      <button v-if="preview" :disabled="busy || playing" @click="emit('edit')">
        取此帧编辑
      </button>
      <select
        v-model="format"
        aria-label="视频格式"
        :disabled="busy || playing"
      >
        <option value="mp4">MP4 · H.264</option>
        <option value="webm">WebM · 实时录制</option>
      </select>
      <button
        :disabled="busy || playing || !ready || !count"
        @click="emit('record', 'download', format)"
      >
        导出 {{ format.toUpperCase() }}
      </button>
      <button
        :disabled="busy || playing || !ready || !count"
        @click="emit('record', 'canvas', format)"
      >
        视频到画布
      </button>
    </div>
    <div class="director-timeline-track">
      <select
        v-model="target"
        aria-label="动画轨道"
        :disabled="busy || playing"
        @change="keyTime = null"
      >
        <option value="">摄影机</option>
        <option v-for="item in scene.objects" :key="item.id" :value="item.id">
          {{ item.name }}{{ item.locked ? " · 已锁定" : "" }}
        </option>
      </select>
      <input
        aria-label="动画时间"
        type="range"
        min="0"
        :max="scene.animation.duration"
        step="0.01"
        :value="time"
        :disabled="busy || !ready"
        @input="emit('seek', Number(($event.target as HTMLInputElement).value))"
      />
      <button
        :disabled="busy || playing || preview || locked || !ready"
        @click="
          keyTime = time;
          emit('key', target);
        "
      >
        写入当前状态
      </button>
      <button
        :disabled="busy || playing || preview || !selectedIds.length || !ready"
        @click="selectedKeys"
      >
        所选对象打帧
      </button>
    </div>
    <div class="director-key-strip" aria-label="当前轨道关键帧">
      <button
        v-for="frame in track?.keys || []"
        :key="frame.time"
        :class="{ active: keyTime === frame.time }"
        :disabled="busy"
        :aria-label="`${frame.time.toFixed(2)} 秒关键帧`"
        @click="
          keyTime = frame.time;
          emit('seek', frame.time);
        "
      >
        ◆ {{ frame.time.toFixed(2) }}s
      </button>
      <span v-if="!track?.keys.length"
        >此轨道尚无关键帧。写入起始状态 → 设置时刻 → 取此帧编辑 →
        调整并再次打帧。</span
      >
    </div>
    <div class="director-timeline-toolbar" v-if="key">
      <label
        >关键帧时刻
        <input
          aria-label="关键帧时刻"
          type="number"
          min="0"
          :max="scene.animation.duration"
          step="0.01"
          :value="key.time"
          :disabled="busy || playing || locked"
          @change="retime"
      /></label>
      <label
        >到下一帧
        <select
          aria-label="关键帧插值"
          :value="key.ease"
          :disabled="busy || playing || locked"
          @change="easing"
        >
          <option value="smooth">平滑</option>
          <option value="linear">匀速</option>
          <option value="hold">保持 / 切换</option>
        </select></label
      >
      <button :disabled="busy || playing || locked" @click="removeKey">
        删除关键帧
      </button>
    </div>
    <label class="director-path-toggle"
      ><input v-model="showPath" type="checkbox" :disabled="busy" />
      显示三维路径</label
    >
    <DirectorPathEditor
      v-if="key && nextKey"
      :key="`${target}:${key.time}`"
      :start="key.value.position"
      :end="nextKey.value.position"
      :value="key.path"
      :disabled="busy || playing || locked"
      @change="pathChange"
    />
    <p class="director-timeline-video-hint">
      视频：最长边 1280 · 24 帧/秒 · 无音频 ·
      {{ format === "mp4" ? "MP4 逐帧编码" : "WebM 实时录制需保持前台" }}
    </p>
    <div class="director-timeline-help">
      <span
        >{{ scene.animation.tracks.length }} 条轨道 · {{ count }}/320 帧 ·
        位置/旋转/比例、关节与机位（同一基础姿态内平滑）</span
      ><button
        :disabled="busy || playing || scene.shots.length < 2"
        @click="fromShots"
      >
        用镜头序列更新摄影机轨道
      </button>
    </div>
  </section>
</template>
