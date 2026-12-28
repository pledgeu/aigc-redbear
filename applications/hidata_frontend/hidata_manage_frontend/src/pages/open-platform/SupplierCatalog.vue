<template>
  <form class="op-card" @submit.prevent="run">
    <div class="op-card-head">
      <div>
        <h2>批量接入供应商模型</h2>
        <p>
          读取该 Key
          可用的模型、参数和成本，默认按成本 × 1.5 发布。可在模型定价中单独修改倍率，目录更新会保留已设倍率。导入只读取目录，不进行收费生成。
        </p>
      </div>
    </div>

    <div class="op-grid-4">
      <label class="op-field">
        <span>供应商名称</span>
        <input v-model.trim="form.label" required maxlength="50" />
      </label>
      <label class="op-field">
        <span>供应商 URL</span>
        <input v-model.trim="form.base_url" type="url" required />
      </label>
      <label class="op-field">
        <span>供应商 API Key</span>
        <input
          v-model="form.api_key"
          type="password"
          autocomplete="new-password"
          required
          placeholder="填写供应商密钥"
        />
      </label>
      <label class="op-field">
        <span>公开模型名前缀（可选）</span>
        <input
          v-model.trim="form.prefix"
          pattern="[a-z0-9._-]*"
          maxlength="30"
          placeholder="例如 vendor-"
        />
      </label>
    </div>

    <div class="op-form-stack">
      <label class="op-checkbox">
        <input v-model="form.sync_removed" type="checkbox" />
        <span>同步下架模型（完整目录）</span>
      </label>
      <p class="op-hint">
        仅同步相同 URL、Key
        和前缀的模型。名称冲突会跳过并保留原来源；取消勾选可保留本次目录中缺失的模型。管理员主动停用的模型不会自动恢复。
      </p>
      <div class="op-actions">
        <button class="primary-btn" :disabled="busy">
          {{ busy ? "正在核对并导入…" : "读取并按默认定价发布可用模型" }}
        </button>
      </div>
    </div>

    <p v-if="error" role="alert" class="notice error">{{ error }}</p>
    <div v-if="result" class="op-import-result" role="status">
      <p>
        目录 {{ result.discovered }} 个；新发布
        {{ result.published.length }} 个；未变化
        {{ result.unchanged.length }} 个；待处理
        {{ result.blocked.length }} 个。
      </p>
      <p v-if="result.disabled || result.restored">
        已停用 {{ result.disabled?.length || 0 }} 个（其中目录移除
        {{ result.removed?.length || 0 }} 个）；自动恢复
        {{ result.restored?.length || 0 }} 个。
      </p>
      <p v-if="result.removal_sync === false">
        本次未同步目录下架项；若供应商返回了不完整目录，已有模型会保留。
      </p>
      <details v-if="result.disabled?.length">
        <summary>查看已停用模型</summary>
        <ul>
          <li v-for="id in result.disabled" :key="id">{{ id }}</li>
        </ul>
      </details>
      <details v-if="result.restored?.length">
        <summary>查看已恢复模型</summary>
        <ul>
          <li v-for="id in result.restored" :key="id">{{ id }}</li>
        </ul>
      </details>
      <details v-if="result.blocked.length">
        <summary>查看不能发布的模型及原因</summary>
        <ul>
          <li v-for="item in result.blocked" :key="item.model">
            {{ item.model }}：{{ item.reason }}
          </li>
        </ul>
      </details>
    </div>
  </form>
</template>

<script setup lang="ts">
import { reactive, ref } from "vue";
import { call } from "./api";
const emit = defineEmits<{ published: [] }>();
const form = reactive({
  label: "Token6688",
  base_url: "https://wxs.token6688.com",
  api_key: "",
  prefix: "",
  sync_removed: true,
});
const busy = ref(false),
  error = ref("");
const result = ref<{
  discovered: number;
  published: string[];
  unchanged: string[];
  blocked: { model: string; reason: string }[];
  disabled?: string[];
  removed?: string[];
  restored?: string[];
  removal_sync?: boolean;
} | null>(null);
async function run() {
  busy.value = true;
  error.value = "";
  result.value = null;
  try {
    result.value = await call("/suppliers/token6688/import", form);
    emit("published");
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "导入失败";
  } finally {
    form.api_key = "";
    busy.value = false;
  }
}
</script>
