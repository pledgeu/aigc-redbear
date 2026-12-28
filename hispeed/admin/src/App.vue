<template>
  <AdminLayout v-if="!forbidden" />
  <div v-else class="admin-access-state is-forbidden">
    <h1>无权访问管理后台</h1>
    <p>当前账号不在管理员白名单中。</p>
    <a :href="mainAppOrigin">返回 HiSpeed 控制台</a>
  </div>
</template>

<script setup lang="ts">
import { provide, ref } from "vue";
import AdminLayout from "./layout/AdminLayout.vue";
import { setAdminAccessHandlers } from "./api/admin";
import { mainAppOrigin } from "./services/adminAuth";

const forbidden = ref(false);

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
