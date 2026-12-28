<template>
  <main class="sessions-page">
    <header>
      <div>
        <router-link to="/home">← 返回首页</router-link>
        <h1>登录设备与会话</h1>
        <p>撤销设备后，该设备下次访问接口需要重新登录。</p>
      </div>
      <button
        v-if="!hiDataAuth"
        :disabled="busy || disabled"
        @click="revokeOthers"
      >
        退出其他设备
      </button>
    </header>
    <p v-if="message" role="status">{{ message }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <button v-if="error && !disabled" @click="load">重新加载</button>
    <p v-if="loading">正在读取设备…</p>
    <section v-for="item in items" :key="item.id" class="session-card">
      <div>
        <strong>{{ item.is_current ? "当前设备" : "其他设备" }}</strong>
        <p>{{ item.user_agent || "未知浏览器" }}</p>
        <small
          >IP：{{ item.ip_address || "未知" }} · 最近活动：{{
            formatDate(item.last_seen_at)
          }}
          · 到期：{{ formatDate(item.expires_at) }}</small
        >
      </div>
      <button :disabled="busy" @click="revoke(item)">
        {{ item.is_current ? "退出当前设备" : "撤销会话" }}
      </button>
    </section>
    <p v-if="!loading && !error && !disabled && !items.length">
      暂无有效会话。
    </p>
  </main>
</template>
<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { authFetch, clearAuthSession } from "@/shared/api/auth";
import { mockEnabled } from "@/shared/config/runtime";
const hiDataAuth = import.meta.env.VITE_HISPEED_HIDATA_AUTH === "true";
interface Session {
  id: string;
  is_current: boolean;
  user_agent: string;
  ip_address: string;
  last_seen_at: string;
  expires_at: string;
}
type HiDataSession = Omit<Session, "is_current"> & { current: boolean };
function sessionItems(data: HiDataSession[] | { items: Session[] }): Session[] {
  if (Array.isArray(data)) {
    return data.map(({ current, ...item }) => ({
      ...item,
      is_current: current,
    }));
  }
  if (!Array.isArray(data?.items)) throw new Error("无法读取设备列表，请重试");
  return data.items;
}
const items = ref<Session[]>([]),
  loading = ref(false),
  busy = ref(false),
  error = ref(""),
  message = ref(""),
  disabled = ref(false);
const router = useRouter();
const mockItems: Session[] = [
  {
    id: "demo-current",
    is_current: true,
    user_agent: "Chrome · 本地预览设备",
    ip_address: "127.0.0.1",
    last_seen_at: new Date().toISOString(),
    expires_at: new Date(Date.now() + 86400000).toISOString(),
  },
  {
    id: "demo-mobile",
    is_current: false,
    user_agent: "手机浏览器 · 演示设备",
    ip_address: "192.0.2.1",
    last_seen_at: new Date().toISOString(),
    expires_at: new Date(Date.now() + 86400000).toISOString(),
  },
];
async function request(path = "", method = "GET") {
  const response = await authFetch(`/api/auth/sessions${path}`, {
    method,
    cache: "no-store",
  });
  const body = await response.json().catch(() => ({}));
  if (response.status === 409) {
    disabled.value = true;
    throw new Error("当前环境尚未启用设备管理，请联系管理员完成会话配置。");
  }
  if (!response.ok || !body.success)
    throw new Error(body.message || "设备操作失败，请重试");
  return body.data;
}
async function load() {
  loading.value = true;
  error.value = "";
  try {
    items.value = mockEnabled ? [...mockItems] : sessionItems(await request());
  } catch (e) {
    error.value = e instanceof Error ? e.message : "读取失败";
  } finally {
    loading.value = false;
  }
}
async function revoke(item: Session) {
  if (
    !window.confirm(
      item.is_current ? "确定退出当前设备？" : "确定撤销此设备的会话？",
    )
  )
    return;
  busy.value = true;
  error.value = "";
  try {
    if (!mockEnabled)
      await request(`/${encodeURIComponent(item.id)}`, "DELETE");
    items.value = items.value.filter((row) => row.id !== item.id);
    message.value = "会话已撤销";
    if (item.is_current) {
      clearAuthSession();
      await router.replace("/login?reason=expired");
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : "撤销失败";
  } finally {
    busy.value = false;
  }
}
async function revokeOthers() {
  if (hiDataAuth) return;
  if (!window.confirm("确定退出其他全部设备？")) return;
  busy.value = true;
  error.value = "";
  try {
    if (!mockEnabled) await request("/revoke-others", "POST");
    items.value = items.value.filter((row) => row.is_current);
    message.value = "其他设备已退出";
  } catch (e) {
    error.value = e instanceof Error ? e.message : "撤销失败";
  } finally {
    busy.value = false;
  }
}
function formatDate(value: string) {
  return new Date(value).toLocaleString();
}
onMounted(load);
</script>
<style scoped>
.sessions-page {
  max-width: 1040px;
  margin: 0 auto;
  padding: 32px 20px;
  color: #182238;
  background: #f6f8fc;
  min-height: 100vh;
  box-sizing: border-box;
}
header,
.session-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
}
.session-card {
  background: white;
  padding: 22px;
  border: 1px solid #d9dfeb;
  border-radius: 14px;
  margin: 16px 0;
}
p {
  overflow-wrap: anywhere;
  line-height: 1.6;
}
small {
  color: #556078;
  line-height: 1.8;
}
button {
  border: 1px solid #bdc9dc;
  background: white;
  border-radius: 8px;
  padding: 10px 16px;
  cursor: pointer;
  flex-shrink: 0;
}
button:disabled {
  opacity: 0.5;
  cursor: default;
}
[role="alert"] {
  color: #b32727;
}
@media (max-width: 600px) {
  header,
  .session-card {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
