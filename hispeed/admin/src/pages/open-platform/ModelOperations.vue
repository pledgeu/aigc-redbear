<template>
  <div class="op-model-ops">
    <button
      type="button"
      class="ghost-btn sm"
      :disabled="busy"
      @click="visibility"
    >
      {{ publication.hidden ? "目录展示" : "目录隐藏" }}
    </button>
    <details class="op-price-popover">
      <summary>定价 · {{ publication.retail_multiplier || "1.5" }} 倍{{ publication.retail_price_source === "model" ? "（单独设置）" : "（默认）" }}</summary>
      <form class="op-price-panel" @submit.prevent="save">
        <label class="op-field">
          <span>售价倍率</span>
          <input
            v-model="multiplier"
            type="number"
            min="0.01"
            max="100"
            step="0.0001"
            required
          />
          <small
            >默认售价为成本 × 1.5。可为此模型单独设置倍率；有供应商实扣回执时按实扣成本结算，否则使用后台配置的成本规则。积分向上取整，新价格仅影响新任务。</small
          >
        </label>
        <div class="op-actions">
          <button class="primary-btn sm" :disabled="busy">发布新价格</button>
          <button type="button" class="ghost-btn sm" :disabled="busy || publication.retail_price_source !== 'model'" @click="reset">恢复默认 1.5 倍</button>
        </div>
        <p v-if="error" class="notice error" role="alert">{{ error }}</p>
      </form>
    </details>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { call, type Publication } from "./api";
const props = defineProps<{ publication: Publication }>(),
  emit = defineEmits<{ changed: [] }>();
const busy = ref(false),
  error = ref(""),
  multiplier = ref("1.5");
watch(
  () => props.publication,
  (p) => {
    multiplier.value = p.retail_multiplier || "1.5";
  },
  { immediate: true },
);
async function update(path: string, value: unknown, method: string) {
  busy.value = true;
  error.value = "";
  try {
    await call(
      `/models/${encodeURIComponent(props.publication.public_id)}/${path}`,
      value,
      method,
    );
    emit("changed");
  } catch (e) {
    error.value = e instanceof Error ? e.message : "保存失败";
  } finally {
    busy.value = false;
  }
}
function visibility() {
  return update("visibility", { hidden: !props.publication.hidden }, "PATCH");
}
function save() {
  return update(
    "retail-price",
    {
      expected_version: props.publication.active_version,
      multiplier: multiplier.value,
    },
    "PUT",
  );
}
function reset() {
  return update("retail-price", { expected_version: props.publication.active_version, multiplier: null }, "PUT");
}
</script>
