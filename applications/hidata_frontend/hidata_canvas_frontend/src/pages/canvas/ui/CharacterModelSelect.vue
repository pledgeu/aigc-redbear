<script setup lang="ts">
defineProps<{
  options: { label: string; model: { code: string } }[];
  selected?: string;
  disabled: boolean;
}>();
const emit = defineEmits<{ select: [code: string] }>();
</script>

<template>
  <label class="character-model-preset">
    生成模型
    <select
      aria-label="角色生成模型"
      :value="selected || ''"
      :disabled="disabled || !options.length"
      @change="emit('select', ($event.target as HTMLSelectElement).value)"
    >
      <option
        v-for="option in options"
        :key="option.model.code"
        :value="option.model.code"
      >
        {{ option.label }}
      </option>
      <option v-if="!options.length" value="">暂无可用模型</option>
    </select>
  </label>
</template>
