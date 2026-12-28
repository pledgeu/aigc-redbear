<template>
  <section class="op-card" aria-label="供应商凭据轮换">
    <div class="op-card-head">
      <div>
        <h2>供应商凭据轮换</h2>
        <p>
          为批量导入的公开模型更换供应商 Key 或 API
          地址，先核对可用范围和契约，再确认切换。
        </p>
      </div>
      <button class="ghost-btn" :disabled="busy" @click="load">刷新来源</button>
    </div>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>
    <p v-if="!sources.length && !busy" class="op-hint">
      当前没有可批量轮换的供应商来源。
    </p>
    <form v-if="sources.length" class="op-form-stack" @submit.prevent="review">
      <div class="op-grid-3">
        <label class="op-field"
          ><span>当前供应商来源</span
          ><select v-model="sourceId" :disabled="busy || !!plan">
            <option
              v-for="source in sources"
              :key="source.source_connection_id"
              :value="source.source_connection_id"
            >
              {{ source.label }} · {{ source.base_url }} ·
              {{ source.models.length }} 模型 ·
              {{ source.source_connection_id.slice(0, 8) }}
            </option>
          </select></label
        >
        <label class="op-field"
          ><span>新供应商 URL</span
          ><input
            v-model.trim="baseUrl"
            type="url"
            required
            :disabled="busy || !!plan"
        /></label>
        <label class="op-field"
          ><span>新供应商 API Key</span
          ><input
            v-model="apiKey"
            type="password"
            autocomplete="new-password"
            required
            :disabled="busy || !!plan"
        /></label>
      </div>
      <details v-if="selectedSource && !plan">
        <summary>
          轮换范围：已选 {{ selected.length }} /
          {{ selectedSource.models.length }} 个模型
        </summary>
        <div class="op-actions">
          <button
            type="button"
            class="ghost-btn"
            @click="
              selected =
                selectedSource?.models.map((item) => item.public_id) || []
            "
          >
            全选</button
          ><button type="button" class="ghost-btn" @click="selected = []">
            清空
          </button>
        </div>
        <div class="rotation-scope">
          <label
            v-for="model in selectedSource.models"
            :key="model.public_id"
            class="op-checkbox"
            ><input
              v-model="selected"
              :value="model.public_id"
              type="checkbox"
              :disabled="busy"
            /><span
              >{{ model.public_id }} · v{{ model.version }} ·
              {{ model.enabled ? "已启用" : "已停用" }}</span
            ></label
          >
        </div>
      </details>
      <p class="op-hint">
        普通导入不会接管其他 Key
        的公开模型。轮换仅切换所选来源；公开模型名、参数和计价规则保持。若新来源的价格或能力不同，会要求先按模型发布新版本。旧
        Key 请保留至已受理任务执行和结算完成。
      </p>
      <button
        v-if="!plan"
        class="primary-btn"
        :disabled="busy || !selected.length"
      >
        {{ busy ? "正在核对…" : "预览轮换范围" }}
      </button>
    </form>
    <div v-if="plan" class="op-form-stack rotation-plan">
      <h3>确认轮换预览</h3>
      <p>{{ plan.source_url }} → {{ plan.target_url }}</p>
      <p>
        共 {{ plan.models.length }} 个公开模型；预览有效期
        {{ Math.floor(plan.expires_in / 60) }} 分钟。
      </p>
      <div class="table-overflow">
        <table class="admin-table">
          <thead>
            <tr>
              <th>公开模型名</th>
              <th>当前版本</th>
              <th>状态</th>
              <th>检查结果</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="model in plan.models" :key="model.public_id">
              <td>{{ model.public_id }}</td>
              <td>v{{ model.version }}</td>
              <td>
                {{
                  model.enabled && model.connection_enabled
                    ? "已启用"
                    : "保留停用"
                }}
              </td>
              <td>{{ model.eligible ? "可切换" : model.reason }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="!plan.ready" class="notice error">
        存在不可切换的模型，请调整范围后重新预览。已有来源未改变。
      </p>
      <label v-if="plan.ready" class="op-checkbox"
        ><input v-model="confirmed" type="checkbox" :disabled="busy" /><span
          >我已确认新 Key/URL 的供应商归属和以上模型范围，切换后继续保留旧 Key
          供在途任务使用。</span
        ></label
      >
      <div class="op-actions">
        <button class="ghost-btn" :disabled="busy" @click="cancel">
          取消预览</button
        ><button
          v-if="!plan.ready"
          class="ghost-btn"
          :disabled="busy"
          @click="selectEligible"
        >
          仅选择通过检查的模型</button
        ><button
          v-if="plan.ready"
          class="primary-btn"
          :disabled="busy || !confirmed"
          @click="apply"
        >
          {{ busy ? "正在切换…" : "确认切换所选模型" }}
        </button>
      </div>
    </div>
  </section>
</template>
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { call } from "./api";
type Source = {
  source_connection_id: string;
  base_url: string;
  label: string;
  models: { public_id: string; version: number; enabled: boolean }[];
};
type Plan = {
  source_url: string;
  target_url: string;
  ready: boolean;
  expires_in: number;
  preview_token: string | null;
  models: {
    public_id: string;
    version: number;
    enabled: boolean;
    connection_enabled: boolean;
    eligible: boolean;
    reason: string | null;
  }[];
};
const emit = defineEmits<{ changed: [] }>();
const sources = ref<Source[]>([]),
  sourceId = ref(""),
  baseUrl = ref(""),
  apiKey = ref(""),
  selected = ref<string[]>([]),
  plan = ref<Plan | null>(null),
  confirmed = ref(false),
  busy = ref(false),
  error = ref(""),
  message = ref("");
const selectedSource = computed(() =>
  sources.value.find((item) => item.source_connection_id === sourceId.value),
);
watch(selectedSource, (source) => {
  baseUrl.value = source?.base_url || "";
  selected.value = source?.models.map((item) => item.public_id) || [];
  cancel();
});
function cancel() {
  plan.value = null;
  confirmed.value = false;
  apiKey.value = "";
}
async function load() {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    sources.value = (
      await call<{ items: Source[] }>("/suppliers/token6688/sources")
    ).items;
    if (
      !sources.value.some(
        (item) => item.source_connection_id === sourceId.value,
      )
    )
      sourceId.value = sources.value[0]?.source_connection_id || "";
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "无法读取供应商来源";
  } finally {
    busy.value = false;
  }
}
async function review() {
  if (busy.value || !selected.value.length) return;
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    plan.value = await call("/suppliers/token6688/rotation/preview", {
      source_connection_id: sourceId.value,
      base_url: baseUrl.value,
      api_key: apiKey.value,
      public_ids: selected.value,
    });
    if (!plan.value?.ready) apiKey.value = "";
  } catch (cause) {
    apiKey.value = "";
    error.value =
      cause instanceof Error ? cause.message : "预览失败，请重新填写凭据";
  } finally {
    busy.value = false;
  }
}
function selectEligible() {
  const names =
    plan.value?.models
      .filter((item) => item.eligible)
      .map((item) => item.public_id) || [];
  cancel();
  selected.value = names;
}
async function apply() {
  if (busy.value || !confirmed.value || !plan.value?.preview_token) return;
  busy.value = true;
  error.value = "";
  let applied = false;
  try {
    const result = await call<{
      rotated: { public_id: string; version: number }[];
    }>("/suppliers/token6688/rotation/apply", {
      preview_token: plan.value.preview_token,
      api_key: apiKey.value,
      confirmed: true,
    });
    message.value = `已切换 ${result.rotated.length} 个模型的供应商凭据，公开模型名保持。`;
    emit("changed");
    applied = true;
    cancel();
  } catch (cause) {
    error.value =
      cause instanceof Error ? cause.message : "切换失败，请重新预览";
    cancel();
  } finally {
    apiKey.value = "";
    busy.value = false;
  }
  if (applied) await load();
}
onMounted(load);
onBeforeUnmount(() => {
  apiKey.value = "";
  plan.value = null;
});
</script>
<style scoped>
.rotation-scope {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 10px;
  max-height: 260px;
  overflow: auto;
  margin-top: 14px;
}
.rotation-plan {
  margin-top: 20px;
}
.rotation-plan > p {
  overflow-wrap: anywhere;
}
.rotation-plan .table-overflow {
  max-height: 360px;
  overflow: auto;
}
</style>
