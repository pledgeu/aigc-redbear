<template>
  <section class="op-card">
    <div class="op-card-head">
      <div>
        <h2>用户等级与并发</h2>
        <p>
          等级按账号分配，所有应用与 API Key
          共用账号并发额度。修改后对新提交生效，已受理任务继续执行。
          单独调整请在 <RouterLink to="/users">用户管理</RouterLink> 中点击账号。自定义额度不随等级变动。
        </p>
      </div>
      <button
        type="button"
        class="ghost-btn sm"
        :disabled="busy"
        @click="load"
      >
        重新读取配置
      </button>
    </div>

    <p v-if="error" role="alert" class="notice error">{{ error }}</p>
    <p v-if="message" role="status" class="notice">{{ message }}</p>

    <form v-if="policy" class="op-form-stack" @submit.prevent="save">
      <div class="op-inline-bar">
        <label class="op-field">
          <span>默认等级</span>
          <select v-model="policy.default_tier">
            <option v-for="t in policy.tiers" :key="t.id" :value="t.id">
              {{ t.name }}
            </option>
          </select>
        </label>
      </div>

      <div class="op-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>标识</th>
              <th>等级名称</th>
              <th class="op-num-col">应用并发</th>
              <th class="op-num-col">账号并发</th>
              <th class="op-num-col">每应用每分钟提交</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(tier, index) in policy.tiers" :key="index">
              <td>
                <input
                  v-model="tier.id"
                  required
                  pattern="[a-z][a-z0-9_-]{0,30}"
                />
              </td>
              <td><input v-model="tier.name" required maxlength="30" /></td>
              <td>
                <input
                  v-model.number="tier.application_concurrency"
                  type="number"
                  min="1"
                  :max="tier.account_concurrency"
                  required
                />
              </td>
              <td>
                <input
                  v-model.number="tier.account_concurrency"
                  type="number"
                  min="1"
                  max="10000"
                  required
                />
              </td>
              <td>
                <input
                  v-model.number="tier.submissions_per_minute"
                  type="number"
                  min="1"
                  max="10000"
                  required
                />
              </td>
              <td>
                <button
                  type="button"
                  class="ghost-btn sm danger"
                  :disabled="busy || policy.tiers.length === 1"
                  @click="policy.tiers.splice(index, 1)"
                >
                  移除
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="op-actions">
        <button
          type="button"
          class="ghost-btn"
          :disabled="busy || policy.tiers.length >= 20"
          @click="add"
        >
          添加等级
        </button>
        <button class="primary-btn" :disabled="busy">保存等级额度</button>
      </div>
    </form>

    <div class="op-divider"></div>

    <form class="op-form-stack" @submit.prevent="assign">
      <h3 class="op-subhead">分配用户等级</h3>
      <div class="op-inline-bar">
        <label class="op-field">
          <span>用户 ID</span>
          <input
            v-model="userId"
            required
            type="number"
            min="1"
            placeholder="输入用户数字 ID"
          />
        </label>
        <button
          type="button"
          class="ghost-btn"
          :disabled="busy || !userId"
          @click="readUser"
        >
          读取当前等级
        </button>
        <label class="op-field">
          <span>目标等级</span>
          <select v-model="selectedTier" required>
            <option v-if="!policy?.tiers?.length" value="" disabled>
              暂无可选等级
            </option>
            <option v-for="tier in policy?.tiers" :key="tier.id" :value="tier.id">
              {{ tier.name }}
            </option>
          </select>
        </label>
        <button class="primary-btn" :disabled="busy || !policy">
          保存用户等级
        </button>
      </div>
    </form>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { call } from "./api";
type Tier = {
  id: string;
  name: string;
  application_concurrency: number;
  account_concurrency: number;
  submissions_per_minute: number;
};
type UserTier = Tier & { custom_limits?: boolean };
type Policy = { revision: number; default_tier: string; tiers: Tier[] };
const policy = ref<Policy | null>(null),
  busy = ref(false),
  error = ref(""),
  message = ref(""),
  userId = ref(""),
  selectedTier = ref("");
async function run(action: () => Promise<void>) {
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    await action();
  } catch (e) {
    error.value = e instanceof Error ? e.message : "操作失败";
  } finally {
    busy.value = false;
  }
}
function load() {
  return run(async () => {
    policy.value = await call<Policy>("/operations");
    selectedTier.value = policy.value.default_tier;
  });
}
function save() {
  return run(async () => {
    policy.value = await call<Policy>("/operations", policy.value, "PUT");
    message.value = "等级额度已保存";
  });
}
function add() {
  policy.value?.tiers.push({
    id: `tier_${policy.value.tiers.length + 1}`,
    name: "新等级",
    application_concurrency: 2,
    account_concurrency: 10,
    submissions_per_minute: 60,
  });
}
function readUser() {
  return run(async () => {
    const t = await call<UserTier>(`/users/${userId.value}/tier`);
    selectedTier.value = t.id;
    message.value = `当前等级为${t.name}，账号并发 ${t.account_concurrency}${t.custom_limits ? "（自定义）" : ""}`;
  });
}
function assign() {
  return run(async () => {
    const t = await call<UserTier>(
      `/users/${userId.value}/tier`,
      { tier: selectedTier.value },
      "PUT",
    );
    message.value = `用户等级已设为 ${t.name}${t.custom_limits ? "，仍使用该用户的自定义额度" : ""}`;
  });
}
onMounted(load);
</script>
