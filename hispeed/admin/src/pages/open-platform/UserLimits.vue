<template>
  <section class="user-limits" aria-label="并发限制" :aria-busy="busy">
    <header>
      <h4>并发限制</h4>
      <span v-if="policy" class="mode" :class="{ custom: policy.override }">
        {{ policy.override ? "自定义" : "跟随等级" }} · {{ policy.tier.name }}
      </span>
    </header>
    <div v-if="error" class="feedback">
      <p role="alert">{{ error }}</p>
      <button type="button" class="ghost-btn" :disabled="busy" @click="load">
        重新读取
      </button>
    </div>
    <form v-else-if="policy && draft" @submit.prevent="save(false)" @input="notice = ''">
      <p>网页和 API Key 共用账号额度。单独设置后，等级变化不会影响此用户的额度。</p>
      <div class="fields">
        <label v-for="field in fields" :key="field.key">
          <span>{{ field.label }}</span>
          <input
            v-model.number="draft[field.key]"
            type="number"
            inputmode="numeric"
            :aria-label="field.label"
            min="1"
            max="10000"
            step="1"
            required
            :disabled="busy || confirming"
          />
          <small>等级默认 {{ policy.tier[field.key] }}</small>
        </label>
      </div>
      <div v-if="confirming" class="feedback">
        <p>确认恢复「{{ policy.tier.name }}」的默认额度？此后将随等级自动调整。</p>
        <div class="actions">
          <button type="button" class="ghost-btn" :disabled="busy" @click="confirming = false">取消</button>
          <button type="button" class="primary-btn" :disabled="busy" @click="save(true)">
            {{ busy ? "恢复中…" : "确认恢复" }}
          </button>
        </div>
      </div>
      <div v-else class="feedback">
        <p v-if="invalid" role="alert">{{ invalid }}</p>
        <p v-else-if="notice" role="status">{{ notice }}</p>
        <p v-else-if="changed" aria-live="polite">
          保存后，单个应用最多同时运行 {{ draft.application_concurrency }} 个任务，所有应用合计最多 {{ draft.account_concurrency }} 个。
        </p>
        <p v-else>仅对新提交生效，已受理的任务继续执行。</p>
        <div class="actions">
          <button
            v-if="policy.override"
            type="button"
            class="ghost-btn"
            :disabled="busy"
            @click="confirming = true"
          >恢复等级默认</button>
          <button type="submit" class="primary-btn" :disabled="busy || !!invalid || !changed">
            {{ busy ? "保存中…" : "保存并发限制" }}
          </button>
        </div>
      </div>
    </form>
    <p v-else role="status">正在读取并发限制…</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { isNotFound } from "../../composables/useAdminList";
import { call } from "./api";

const fields = [
  { key: "account_concurrency", label: "账号总并发" },
  { key: "application_concurrency", label: "每应用并发" },
  { key: "submissions_per_minute", label: "每应用每分钟提交数" },
] as const;
type Limits = Record<(typeof fields)[number]["key"], number>;
type UserPolicy = {
  revision: number;
  tier: Limits & { id: string; name: string };
  effective: Limits;
  override: Limits | null;
};

const props = defineProps<{ userId: number }>();
const emit = defineEmits<{ saving: [pending: boolean] }>();
const path = `/users/${props.userId}/limits`;
const policy = ref<UserPolicy>();
const draft = ref<Limits>();
const busy = ref(false);
const confirming = ref(false);
const error = ref("");
const notice = ref("");
const changed = computed(() =>
  fields.some(({ key }) => draft.value?.[key] !== policy.value?.effective[key]),
);
const invalid = computed(() => {
  if (!draft.value) return "";
  for (const { key, label } of fields) {
    const value = draft.value[key];
    if (!Number.isInteger(value) || value < 1 || value > 10000) {
      return `${label}须为 1 至 10000 的整数。`;
    }
  }
  return draft.value.application_concurrency > draft.value.account_concurrency
    ? "每应用并发不能超过账号总并发。"
    : "";
});

function display(data: UserPolicy) {
  policy.value = data;
  draft.value = { ...data.effective };
  confirming.value = false;
}
async function load() {
  if (busy.value) return;
  busy.value = true;
  notice.value = "";
  try {
    display(await call<UserPolicy>(path));
    error.value = "";
  } catch (e) {
    error.value = isNotFound(e) ? "该账号暂不支持调整并发。" : "无法读取并发限制，请重试。";
  } finally {
    busy.value = false;
  }
}
async function save(reset: boolean) {
  if (busy.value || !policy.value || !draft.value || confirming.value !== reset) return;
  if (reset ? !policy.value.override : invalid.value || !changed.value) return;
  busy.value = true;
  emit("saving", true);
  try {
    const body = { revision: policy.value.revision, override: reset ? null : draft.value };
    display(await call<UserPolicy>(path, body, "PUT"));
    notice.value = reset ? "已恢复等级默认额度。" : "已保存并发限制，对新提交生效。";
  } catch (e) {
    // A conflict or a lost response requires a fresh revision before another write.
    policy.value = undefined;
    error.value = e instanceof Error ? e.message : "无法确认保存结果，请重新读取。";
  } finally {
    busy.value = false;
    emit("saving", false);
  }
}
onMounted(load);
</script>

<style scoped>
.user-limits {
  margin-top: 10px;
  border: 1px solid #303034;
  border-radius: 14px;
  padding: 14px;
  background: #101011;
}
header, .feedback, .actions { display: flex; align-items: center; gap: 8px; }
header, .feedback { flex-wrap: wrap; justify-content: space-between; }
h4 { margin: 0; color: #f5f5f7; font-size: 13px; }
.mode { padding: 4px 9px; border-radius: 12px; color: #b8b8bd; background: #242426; font-size: 11px; overflow-wrap: anywhere; }
.mode.custom { color: #85c7ff; background: #10253a; }
p { margin: 6px 0 0; color: #aeaeb2; font-size: 11px; line-height: 1.5; }
.fields { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin: 14px 0; }
.fields label { display: grid; gap: 5px; margin: 0; color: #e5e5ea; font-size: 12px; }
.fields input { min-width: 0; font-size: 14px; font-variant-numeric: tabular-nums; }
small { color: #a1a1a6; font-size: 10px; font-weight: 400; }
.feedback { margin-top: 10px; }
.feedback p { margin: 0; }
.feedback [role="alert"] { color: #ff9a94; }
.feedback [role="status"] { color: #6edc89; }
.actions { flex-wrap: wrap; margin-left: auto; }
@media (max-width: 580px) {
  .fields { grid-template-columns: 1fr; }
  .fields label { grid-template-columns: minmax(0, 1fr) 84px; align-items: center; }
  .fields input { grid-column: 2; grid-row: 1 / span 2; }
}
</style>
