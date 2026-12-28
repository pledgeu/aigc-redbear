<template>
  <div v-if="fields.length" class="catalog-fields" @click.stop @pointerdown.stop @keydown.stop>
    <label v-for="field in fields" :key="field.key" :title="field.description">
      <span>{{ field.title || field.key }}{{ field.required ? ' *' : '' }}</span>
      <select v-if="field.enum?.length || field.type === 'boolean'"
        :value="field.value ?? ''" :disabled="disabled" :required="field.required"
        @change="change(field, $event)" data-review-write>
        <option v-if="field.value == null || !field.required" value="">请选择</option>
        <option v-for="value in field.enum || [true, false]" :key="String(value)" :value="String(value)">
          {{ value === true ? '是' : value === false ? '否' : value }}
        </option>
      </select>
      <input v-else :type="field.type === 'string' ? 'text' : 'number'" :value="field.value ?? ''"
        :placeholder="field.description || field.key" :min="field.minimum" :max="field.maximum"
        :step="field.type === 'integer' ? 1 : 'any'" :maxlength="field.maxLength"
        :required="field.required" :disabled="disabled" @input="change(field, $event)" data-review-write>
    </label>
  </div>
</template>

<script setup lang="ts">
import type { CatalogInput } from '../../../features/canvas/model/catalog-fields'
import { updateCatalogField } from '../../../features/canvas/model/catalog-fields'

const props = defineProps<{
  fields: CatalogInput[]
  params?: Record<string, unknown>
  disabled: boolean
}>()
const emit = defineEmits<{ change: [params: Record<string, unknown>] }>()
function change(field: CatalogInput, event: Event) {
  emit('change', updateCatalogField(props.params, field, (event.target as HTMLInputElement).value))
}
</script>

<style scoped>
.catalog-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(135px, 1fr)); gap: 10px; margin: 8px 0; }
.catalog-fields label { display: grid; gap: 4px; min-width: 0; font-size: 12px; }
.catalog-fields input, .catalog-fields select {
  box-sizing: border-box;
  min-width: 0;
  width: 100%;
  padding: 7px 9px;
  border: 1px solid #8886;
  border-radius: 6px;
  color: inherit;
  background: #8881;
}
.catalog-fields select option { color: CanvasText; background: Canvas; }
</style>
