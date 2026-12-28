<script setup lang="ts">
import { ref, watch, nextTick } from "vue";
import {
  directorPoses,
  type DirectorPose,
} from "../../../features/canvas/model/director-studio";
import {
  copyDirectorPose,
  directorJointControls,
  readDirectorJoints,
  type DirectorJoint,
  type DirectorPosePreset,
  type DirectorPoseValue,
} from "../../../features/canvas/model/director-pose";
const props = defineProps<{
  selectedJoint?: DirectorJoint | "";
  value: DirectorPoseValue;
  presets: DirectorPosePreset[];
}>();
const emit = defineEmits<{
  "update:value": [value: DirectorPoseValue];
  commit: [];
  save: [name: string];
  remove: [id: string];
}>();
const jointPanel = ref<HTMLElement>();
watch(
  () => props.selectedJoint,
  async (joint) => {
    if (!joint) return;
    await nextTick();
    jointPanel.value
      ?.querySelector(`[data-joint="${joint}"]`)
      ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  },
);
const clipboard = ref<DirectorPoseValue>(),
  presetName = ref("");
function apply(value: DirectorPoseValue) {
  emit("update:value", copyDirectorPose(value));
  emit("commit");
}
function selectPreset(pose: DirectorPose) {
  apply({
    pose,
    joints: readDirectorJoints(),
    mirrored: false,
  });
}
function jointInput(joint: DirectorJoint, axis: number, event: Event) {
  const input = event.target as HTMLInputElement;
  if (!input.value || !Number.isFinite(input.valueAsNumber)) return;
  const next = copyDirectorPose(props.value);
  next.joints[joint][axis] = input.valueAsNumber;
  next.joints = readDirectorJoints(next.joints);
  emit("update:value", next);
}
function save() {
  if (presetName.value.trim()) {
    emit("save", presetName.value.trim());
    presetName.value = "";
  }
}
</script>

<template>
  <div class="director-pose-editor">
    <p class="director-muted">姿势预设</p>
    <div class="director-pose-grid" aria-label="角色姿态">
      <button
        v-for="pose in directorPoses"
        :key="pose.id"
        :aria-pressed="value.pose === pose.id"
        @click="selectPreset(pose.id)"
      >
        {{ pose.label }}
      </button>
    </div>
    <div class="director-pose-tools">
      <button @click="clipboard = copyDirectorPose(value)">
        {{ clipboard ? "重新复制姿势" : "复制姿势" }}
      </button>
      <button :disabled="!clipboard" @click="clipboard && apply(clipboard)">
        粘贴姿势
      </button>
      <button
        :aria-pressed="value.mirrored"
        @click="apply({ ...value, mirrored: !value.mirrored })"
      >
        左右镜像
      </button>
      <button
        @click="
          apply({ ...value, joints: readDirectorJoints(), mirrored: false })
        "
      >
        重置微调
      </button>
    </div>
    <details
      ref="jointPanel"
      class="director-details director-joints"
      :open="!!selectedJoint"
    >
      <summary>
        关节微调
        <span
          >{{
            Object.values(value.joints).filter((axes) =>
              axes.some((n) => n !== 0),
            ).length
          }}
          处已调整</span
        >
      </summary>
      <p class="director-muted">
        角度为当前姿势的偏移。调整肩部会带动肘和手，调整躯干会带动头部和双臂。镜像后左右按角色原始骨架标记。
      </p>
      <details
        v-for="joint in directorJointControls"
        :key="joint.id"
        :open="selectedJoint ? joint.id === selectedJoint : joint.id === 'head'"
        :data-joint="joint.id"
        class="director-joint-group"
      >
        <summary>
          {{ joint.label }}
          <button
            :aria-label="`重置${joint.label}`"
            @click.prevent="
              apply({
                ...value,
                joints: { ...value.joints, [joint.id]: [0, 0, 0] },
              })
            "
          >
            ↺
          </button>
        </summary>
        <div
          v-for="axis in joint.axes"
          :key="axis.index"
          class="director-joint-control"
        >
          <span>{{ axis.label }}</span>
          <div>
            <input
              :value="value.joints[joint.id][axis.index]"
              type="range"
              :min="-axis.limit"
              :max="axis.limit"
              step="1"
              :aria-label="`${joint.label}${axis.label}滑杆`"
              @input="jointInput(joint.id, axis.index, $event)"
              @change="emit('commit')"
            /><input
              :value="value.joints[joint.id][axis.index]"
              type="number"
              :min="-axis.limit"
              :max="axis.limit"
              step="1"
              :aria-label="`${joint.label}${axis.label}角度`"
              @input="jointInput(joint.id, axis.index, $event)"
              @change="emit('commit')"
            /><span>°</span>
          </div>
        </div>
      </details>
    </details>
    <details class="director-details">
      <summary>
        片场姿势库 <span>{{ presets.length }} / 16</span>
      </summary>
      <label
        >姿势名称<input
          v-model="presetName"
          maxlength="40"
          placeholder="例如：回头打招呼"
          @keydown.enter.prevent="save"
      /></label>
      <button
        class="director-full-button"
        :disabled="!presetName.trim() || presets.length >= 16"
        @click="save"
      >
        保存当前姿势
      </button>
      <div
        v-for="preset in presets"
        :key="preset.id"
        class="director-saved-pose"
      >
        <button @click="apply(preset)">{{ preset.name }}</button
        ><button
          :aria-label="`删除姿势 ${preset.name}`"
          @click="emit('remove', preset.id)"
        >
          ×
        </button>
      </div>
      <p class="director-muted">
        姿势包含预设、关节和镜像，随片场保存，可应用给其他角色或群众。
      </p>
    </details>
  </div>
</template>
