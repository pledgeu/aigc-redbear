<template>
  <div v-if="forbidden" class="admin-access-state is-forbidden">
    <h1>无权访问管理后台</h1>
    <p>当前账号没有管理员权限。</p>
    <a :href="homeUrl">返回创作平台</a>
  </div>
  <AdminLayout v-else-if="admin" :admin="admin" />
  <div v-else class="admin-access-state" role="status">
    <p>{{ error || '正在验证管理员身份…' }}</p>
    <button v-if="error" type="button" @click="loadAdmin">重新验证</button>
  </div>
</template>

<script setup lang="ts">
import { onMounted, provide, ref } from "vue";
import AdminLayout from "./layout/AdminLayout.vue";
import { fetchAdminIdentity, setAdminAccessHandlers, type AdminIdentity } from "./api/admin";
import { mainAppOrigin } from "./services/adminAuth";

const homeUrl = new URL("/home", mainAppOrigin()).href;
const forbidden = ref(false);
const admin = ref<AdminIdentity | null>(null);
const error = ref("");

async function loadAdmin() {
  error.value = "";
  try {
    admin.value = await fetchAdminIdentity();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "管理员身份验证失败";
  }
}
onMounted(loadAdmin);

const onAccessDenied = () => {
  forbidden.value = true;
};

provide("onAccessDenied", onAccessDenied);

// 让新的管理页面（api/admin.ts 统一解包）与旧 AdminLogs 对 403 行为一致
setAdminAccessHandlers({
  onAccessDenied,
});
</script>

<style scoped>
.admin-access-state {
  min-height: 100vh;
  display: grid;
  place-content: center;
  gap: 14px;
  padding: 32px;
  background: #07090d;
  color: #f5f7fb;
  text-align: center;
}

.admin-access-state a {
  color: #64d9ff;
}
</style>
