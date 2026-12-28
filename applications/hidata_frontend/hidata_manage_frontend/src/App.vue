<template>
  <template v-if="admin">
    <AdminLayout :admin="admin" :signing-out="busy" @logout="logout" />
    <p v-if="error" class="logout-error" role="alert">{{ error }}</p>
  </template>

  <main v-else class="admin-access-state">
    <form v-if="phase === 'login'" class="access-panel" method="post" @submit.prevent="login">
      <header>
        <h1>登录管理后台</h1>
        <p>请使用管理员账号登录</p>
      </header>
      <label>账号
        <input v-model.trim="account" name="account" autocomplete="username" placeholder="输入管理员账号"
          minlength="3" maxlength="100" required :disabled="busy" />
      </label>
      <label>密码
        <input ref="password" type="password" name="password" autocomplete="current-password"
          placeholder="输入密码" maxlength="128" required :disabled="busy" />
      </label>
      <p v-if="error" role="alert">{{ error }}</p>
      <button class="primary-btn" :disabled="busy || !account" type="submit">
        {{ busy ? "正在登录…" : "登录" }}
      </button>
    </form>

    <section v-else-if="phase === 'forbidden'" class="access-panel">
      <header>
        <h1>无权访问管理后台</h1>
        <p>当前账号没有管理员权限，请切换至管理员账号。</p>
      </header>
      <p v-if="error" role="alert">{{ error }}</p>
      <button v-if="!adminMock" class="primary-btn" type="button" :disabled="busy" @click="logout">
        {{ busy ? "正在退出…" : "退出并重新登录" }}
      </button>
      <a :href="homeUrl">返回创作平台</a>
    </section>

    <section v-else class="access-panel" role="status">
      <p>{{ error || "正在验证管理员身份…" }}</p>
      <button v-if="error" class="ghost-btn" type="button" @click="loadAdmin">重新验证</button>
    </section>
  </main>
</template>

<script setup lang="ts">
import { nextTick, onMounted, provide, ref } from "vue";
import AdminLayout from "./layout/AdminLayout.vue";
import { fetchAdminIdentity, setAdminAccessHandlers, type AdminIdentity } from "./api/admin";
import { adminMock, loginAdmin, logoutAdmin, mainAppOrigin, setAdminLoginHandler } from "./services/adminAuth";

const homeUrl = new URL("/home", mainAppOrigin()).href;
const phase = ref<"checking" | "login" | "forbidden">("checking");
const admin = ref<AdminIdentity | null>(null);
const account = ref("");
const password = ref<HTMLInputElement>();
const busy = ref(false);
const error = ref("");

function showAccess(state: "login" | "forbidden") {
  admin.value = null;
  error.value = "";
  account.value = "";
  phase.value = state;
}

setAdminLoginHandler(() => showAccess("login"));
const onAccessDenied = () => showAccess("forbidden");
provide("onAccessDenied", onAccessDenied);
setAdminAccessHandlers({ onAccessDenied });

async function loadAdmin() {
  phase.value = "checking";
  error.value = "";
  try {
    const identity = await fetchAdminIdentity();
    if (identity.role !== "admin" && identity.role !== "super_admin") return onAccessDenied();
    admin.value = identity;
  } catch (cause) {
    if (phase.value === "checking")
      error.value = cause instanceof Error ? cause.message : "管理员身份验证失败";
  }
}
onMounted(loadAdmin);

async function login() {
  if (busy.value || !account.value || !password.value?.value) return;
  busy.value = true;
  error.value = "";
  try {
    const pending = loginAdmin(account.value, password.value.value);
    password.value.value = "";
    await pending;
    await loadAdmin();
    if (phase.value === "login") error.value = "登录状态未能保持，请检查浏览器的 Cookie 设置。";
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "登录失败，请重试";
  } finally {
    busy.value = false;
    await nextTick();
    password.value?.focus();
  }
}

async function logout() {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    await logoutAdmin();
  } catch {
    error.value = "未能退出登录，请检查网络后重试。";
  } finally {
    busy.value = false;
  }
}
</script>

<style scoped>
:global(body:has(.admin-access-state)) { min-width: 0; }
.admin-access-state {
  min-height: 100vh;
  min-height: 100dvh;
  display: grid;
  place-items: center;
  padding: 22px;
  background: radial-gradient(ellipse at 50% 10%, #12203a 0%, transparent 56%), #08090c;
  color: #f5f7fb;
}
.access-panel {
  width: min(100%, 404px);
  padding: clamp(24px, 6vw, 38px);
  display: grid;
  gap: 22px;
  background: #15171cf5;
  border: 1px solid #ffffff17;
  border-radius: 22px;
  box-shadow: 0 28px 90px #0005;
}
h1 { margin: 0 0 10px; font-size: 25px; font-weight: 650; }
p { margin: 0; color: #a7afbd; font-size: 14px; line-height: 1.6; }
label { display: grid; gap: 9px; min-width: 0; font-size: 14px; }
input {
  width: 100%;
  min-width: 0;
  border-radius: 10px;
  border: 1px solid #363941;
  background: #0d0e12;
  padding: 13px 14px;
  color: inherit;
  color-scheme: dark;
  font-size: 16px;
}
input:focus { outline: 2px solid #399aff; outline-offset: 1px; }
input::placeholder { color: #808796; font-size: 14px; }
button { min-height: 45px; font-size: 15px; }
[role="alert"] { color: #ff9995; }
a { color: #75baff; text-align: center; font-size: 14px; }
.logout-error {
  position: fixed; top: 76px; right: 16px; z-index: 100;
  padding: 12px 18px; border-radius: 12px; background: #32191b;
}
</style>
