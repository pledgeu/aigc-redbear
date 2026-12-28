<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  directorPathPoint,
  type DirectorPath,
} from "../../../features/canvas/model/director-animation";
import type { Vec3 } from "../../../features/canvas/model/director-studio";
const props = defineProps<{
  start: Vec3;
  end: Vec3;
  value?: DirectorPath;
  disabled: boolean;
}>();
const emit = defineEmits<{ change: [value: DirectorPath | undefined] }>();
const clone = (path: DirectorPath): DirectorPath => ({
  out: [...path.out],
  in: [...path.in],
});
const draft = ref<DirectorPath>(),
  plane = ref<"XZ" | "XY">("XZ");
watch(
  () => props.value,
  (value) => {
    draft.value = value ? clone(value) : undefined;
  },
  { deep: true, immediate: true },
);
const control = (side: "out" | "in"): Vec3 =>
  (side === "out" ? props.start : props.end).map((n, i) =>
    Math.max(-100, Math.min(100, n + (draft.value?.[side][i] || 0))),
  ) as Vec3;
const axis = computed(() => (plane.value === "XZ" ? 2 : 1));
const domain = computed(() => {
  const points = [props.start, props.end, control("out"), control("in")];
  const minX = Math.min(...points.map((p) => p[0])),
    maxX = Math.max(...points.map((p) => p[0]));
  const minY = Math.min(...points.map((p) => p[axis.value]!)),
    maxY = Math.max(...points.map((p) => p[axis.value]!));
  const span = Math.max(1, maxX - minX, (maxY - minY) * 2.3);
  return {
    x: (minX + maxX) / 2 - span * 0.6,
    y: (minY + maxY) / 2 - span * 0.28,
    w: span * 1.2,
    h: span * 0.56,
  };
});
let drag:
  | {
      side: "out" | "in";
      domain: typeof domain.value;
      rect: DOMRect;
      axis: number;
      id: number;
    }
  | undefined;
const activeDomain = ref<typeof domain.value>();
function project(p: Vec3) {
  const d = activeDomain.value || domain.value;
  return [
    ((p[0] - d.x) / d.w) * 320,
    140 - ((p[axis.value]! - d.y) / d.h) * 140,
  ];
}
const polyline = computed(() =>
  Array.from({ length: 41 }, (_, i) =>
    project(
      directorPathPoint(props.start, props.end, i / 40, draft.value),
    ).join(","),
  ).join(" "),
);
function toggle(event: Event) {
  draft.value =
    (event.target as HTMLSelectElement).value === "bezier"
      ? {
          out: props.start.map((n, i) => (props.end[i]! - n) / 3) as Vec3,
          in: props.start.map((n, i) => (n - props.end[i]!) / 3) as Vec3,
        }
      : undefined;
  emit("change", draft.value ? clone(draft.value) : undefined);
}
function input(side: "out" | "in", i: number, event: Event) {
  if (!draft.value) return;
  const el = event.target as HTMLInputElement,
    n = Number(el.value);
  if (!Number.isFinite(n)) {
    el.value = String(draft.value[side][i]);
    return;
  }
  draft.value[side][i] = Math.max(-100, Math.min(100, n));
  emit("change", clone(draft.value));
}
function down(side: "out" | "in", event: PointerEvent) {
  if (props.disabled || !draft.value) return;
  event.preventDefault();
  const target = event.currentTarget as SVGCircleElement;
  target.setPointerCapture(event.pointerId);
  drag = {
    side,
    domain: { ...domain.value },
    rect: target.ownerSVGElement!.getBoundingClientRect(),
    axis: axis.value,
    id: event.pointerId,
  };
  activeDomain.value = drag.domain;
}
function move(event: PointerEvent) {
  if (!drag || !draft.value || event.pointerId !== drag.id) return;
  const x =
    ((event.clientX - drag.rect.left) / drag.rect.width) * drag.domain.w +
    drag.domain.x;
  const y =
    (1 - (event.clientY - drag.rect.top) / drag.rect.height) * drag.domain.h +
    drag.domain.y;
  const origin = drag.side === "out" ? props.start : props.end;
  draft.value[drag.side][0] = Math.max(-100, Math.min(100, x - origin[0]));
  draft.value[drag.side][drag.axis] = Math.max(
    -100,
    Math.min(100, y - origin[drag.axis]!),
  );
}
function up(event: PointerEvent) {
  if (!drag || drag.id !== event.pointerId) return;
  drag = undefined;
  activeDomain.value = undefined;
  if (draft.value) emit("change", clone(draft.value));
}
function cancel() {
  drag = undefined;
  activeDomain.value = undefined;
  draft.value = props.value ? clone(props.value) : undefined;
}
</script>
<template>
  <details class="director-details director-path-editor">
    <summary>到下一帧的空间路径</summary>
    <fieldset :disabled="disabled">
      <label
        >路径类型<select
          :value="value ? 'bezier' : 'line'"
          aria-label="路径类型"
          @change="toggle"
        >
          <option value="line">直线</option>
          <option value="bezier">三次贝塞尔</option>
        </select></label
      >
      <template v-if="draft">
        <label
          >路径编辑平面<select
            v-model="plane"
            :disabled="!!activeDomain"
            aria-label="路径编辑平面"
          >
            <option value="XZ">俯视 X / Z</option>
            <option value="XY">正面 X / Y</option>
          </select></label
        >
        <svg
          viewBox="0 0 320 140"
          preserveAspectRatio="none"
          aria-label="可拖动曲线路径"
          @pointermove="move"
          @pointerup="up"
          @pointercancel="cancel"
        >
          <line
            v-for="side in ['out', 'in'] as const"
            :key="side"
            :x1="project(side === 'out' ? start : end)[0]"
            :y1="project(side === 'out' ? start : end)[1]"
            :x2="project(control(side))[0]"
            :y2="project(control(side))[1]"
            stroke="#77828c"
            stroke-dasharray="4 3"
          />
          <polyline
            :points="polyline"
            fill="none"
            stroke="#73cedd"
            stroke-width="2"
          />
          <circle
            v-for="(point, index) in [start, end]"
            :key="index"
            :cx="project(point)[0]"
            :cy="project(point)[1]"
            r="4"
            fill="#d8e2e6"
          />
          <circle
            v-for="side in ['out', 'in'] as const"
            :key="side"
            :cx="project(control(side))[0]"
            :cy="project(control(side))[1]"
            r="7"
            fill="#e3c79e"
            :aria-label="side === 'out' ? '起点控制柄' : '终点控制柄'"
            @pointerdown="down(side, $event)"
          />
        </svg>
        <div
          v-for="side in ['out', 'in'] as const"
          :key="side"
          class="director-path-values"
        >
          <span>{{ side === "out" ? "起点偏移" : "终点偏移" }}</span
          ><label v-for="(axis, i) in ['X', 'Y', 'Z']" :key="axis"
            >{{ axis
            }}<input
              :value="draft[side][i]"
              :aria-label="`${side === 'out' ? '起点' : '终点'}控制点 ${axis}`"
              type="number"
              min="-100"
              max="100"
              step="0.1"
              @change="input(side, i, $event)"
          /></label>
        </div>
        <p class="director-muted">
          拖动金色控制点或输入相对起点/终点的 XYZ
          偏移；摄影机和对象共用此路径。插值方式另控制沿路径的快慢。
        </p>
      </template>
    </fieldset>
  </details>
</template>
