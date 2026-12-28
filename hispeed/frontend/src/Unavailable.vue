<template>
  <main>
    <h1>HiSpeed 控制台暂不可用</h1>
    <p v-if="denied">
      当前账号尚未获得 HiSpeed 控制台权限。请联系管理员开通权限，或切换账号。
    </p>
    <p v-else>暂时无法核验账号权限，请稍后重试。</p>
    <nav>
      <RouterLink to="/hispeed/dashboard">重试</RouterLink>
      <RouterLink to="/settings/sessions">管理登录设备</RouterLink>
      <button :disabled="busy" @click="signOut">退出登录</button>
    </nav>
    <p v-if="error" role="alert">{{ error }}</p>
  </main>
</template>
<script setup lang="ts">
import { ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { logoutAuthSession } from "./shared/api/auth";
const denied = useRoute().query.reason === "access";
const router = useRouter();
const busy = ref(false);
const error = ref("");
async function signOut() {
  busy.value = true;
  try {
    await logoutAuthSession();
    await router.replace("/login");
  } catch {
    error.value = "暂时无法确认会话已退出，请检查网络并重试。";
  } finally {
    busy.value = false;
  }
}
</script>
<style scoped>
main {
  max-width: 640px;
  margin: 12vh auto;
  padding: 24px;
}
p {
  color: #c3c4ca;
  line-height: 1.65;
}
nav {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 20px;
  margin-top: 2rem;
}
a,
button {
  color: #d4ff00;
  font: inherit;
}
button {
  border: 1px solid #586033;
  background: transparent;
  border-radius: 8px;
  padding: 8px 16px;
  cursor: pointer;
}
</style>
