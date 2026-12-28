<script setup lang="ts">
import { ref, watch } from "vue";
import {
  directorEffectors,
  type DirectorEffector,
} from "../../../features/canvas/model/director-ik";
import type { Vec3 } from "../../../features/canvas/model/director-studio";
const props = defineProps<{ effector: DirectorEffector | ""; point: Vec3 }>();
const emit = defineEmits<{
  choose: [value: DirectorEffector | ""];
  move: [point: Vec3];
}>();
const target = ref<Vec3>([...props.point]);
watch(
  () => props.point,
  (point) => {
    target.value = [...point];
  },
  { deep: true },
);
</script>
<template>
  <details class="director-details" open>
    <summary>手脚 IK 摆姿</summary>
    <p class="director-muted">
      点击画面中的青色关节点微调；点击手脚后拖动坐标轴摆姿。
    </p>
    <div class="director-effector-grid">
      <button
        v-for="item in directorEffectors"
        :key="item.id"
        :aria-pressed="effector === item.id"
        @click="emit('choose', effector === item.id ? '' : item.id)"
      >
        {{ item.label }}
      </button>
    </div>
    <label
      >IK 末端<select
        :value="effector"
        @change="
          emit(
            'choose',
            ($event.target as HTMLSelectElement).value as DirectorEffector | '',
          )
        "
      >
        <option value="">关闭 · 编辑整体</option>
        <option
          v-for="item in directorEffectors"
          :value="item.id"
          :key="item.id"
        >
          {{ item.label }}
        </option>
      </select></label
    >
    <template v-if="effector">
      <p class="director-muted">
        拖动画面中的金色坐标轴，让肩肘或髋膝跟随手脚；保持肢段长度和关节范围。
      </p>
      <div class="director-transform-values">
        <label v-for="(axis, index) in ['X', 'Y', 'Z']" :key="axis"
          >{{ axis
          }}<input
            v-model.number="target[index]"
            :aria-label="`IK 目标 ${axis}`"
            type="number"
            step="0.05"
            min="-100"
            max="100"
        /></label>
      </div>
      <button class="director-full-button" @click="emit('move', [...target])">
        移动 IK 末端到目标
      </button>
      <p class="director-muted">
        数值为世界坐标。超出可达范围时取最接近姿势；脚点指脚踝。内置角色支持
        IK，结果可保存到姿势库和动画关键帧。
      </p>
    </template>
  </details>
</template>
