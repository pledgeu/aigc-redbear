<script setup lang="ts">
import { ref, onMounted } from "vue";
import { mockEnabled } from "../../../shared/config/runtime";
import { authFetch } from "../../../shared/api/auth";
const props = defineProps<{
  title: string;
  nodeId?: string;
  prepare: () => Promise<string>;
}>();
const emit = defineEmits<{ close: [] }>();
const description = ref(""),
  category = ref(""),
  busy = ref(false),
  error = ref(""),
  submitted = ref(false);
const dialog = ref<HTMLDialogElement>();
onMounted(() => dialog.value?.showModal());
const requestKey = `share:${crypto.randomUUID()}`;
async function submit() {
  if (busy.value || submitted.value) return;
  busy.value = true;
  error.value = "";
  try {
    if (mockEnabled)
      throw new Error("当前为本地演示环境，请在已连接服务的工作区提交分享");
    const projectId = await props.prepare();
    const response = await authFetch("/api/showcase/shares", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_type: "canvas",
        source_project_key: projectId,
        node_id: props.nodeId || null,
        description: description.value,
        category: category.value,
        tags: [],
        idempotency_key: requestKey,
      }),
    });
    const result = await response.json();
    if (!response.ok || result.code !== 200)
      throw new Error(result.message || "分享提交失败，请重试");
    submitted.value = true;
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "分享失败，请重试";
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <dialog
    ref="dialog"
    aria-labelledby="canvas-share-title"
    class="canvas-share-dialog"
    @pointerdown.stop
    @wheel.stop
    @keydown.stop
    @cancel.prevent="!busy && emit('close')"
  >
    <header>
      <h2 id="canvas-share-title">
        {{ submitted ? "分享已提交" : nodeId ? "分享节点" : "分享画布项目" }}
      </h2>
      <button :disabled="busy" aria-label="关闭分享" @click="emit('close')">
        ×
      </button>
    </header>
    <template v-if="submitted"
      ><p role="status">
        已提交管理后台审核。审核通过后，将发布到管理员选择的用户、作品广场或共享素材库。
      </p>
      <button class="primary" @click="emit('close')">完成</button></template
    >
    <form v-else @submit.prevent="submit">
      <strong>{{ title }}</strong>
      <p>
        {{
          nodeId
            ? "分享所选节点及连线依赖的上游节点、参考文件和提示词。"
            : "分享当前画布的全部节点、参考文件、提示词和连线。"
        }}审核通过后，其他用户可以查看制作过程并复制为自己的项目。
      </p>
      <label
        >分类<input
          v-model.trim="category"
          maxlength="50"
          placeholder="例如：角色设计、视频创作"
          :disabled="busy"
      /></label>
      <label
        >分享说明<textarea
          v-model.trim="description"
          maxlength="5000"
          rows="4"
          placeholder="介绍作品与创作思路"
          :disabled="busy"
        />
      </label>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <footer>
        <button type="button" :disabled="busy" @click="emit('close')">
          取消</button
        ><button class="primary" :disabled="busy">
          {{ busy ? "保存并提交中…" : "提交审核" }}
        </button>
      </footer>
    </form>
  </dialog>
</template>
<style scoped>
.canvas-share-dialog::backdrop {
  background: #0009;
  backdrop-filter: blur(6px);
}
.canvas-share-dialog {
  width: min(520px, calc(100vw - 48px));
  box-sizing: border-box;
  max-height: 90vh;
  overflow: auto;
  background: #202124;
  border: 1px solid #ffffff24;
  border-radius: 20px;
  padding: 28px;
  color: #eee;
  box-shadow: 0 24px 80px #0006;
}
header,
footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
h2 {
  font-size: 20px;
  margin: 0 0 20px;
}
p {
  font-size: 14px;
  line-height: 1.8;
  color: #b7b9bf;
}
label {
  display: grid;
  gap: 8px;
  margin: 18px 0;
  font-size: 14px;
}
input,
textarea {
  font: inherit;
  box-sizing: border-box;
  width: 100%;
  border: 1px solid #ffffff25;
  border-radius: 10px;
  padding: 12px;
  color: #fff;
  background: #161719;
  resize: vertical;
}
button {
  font: inherit;
  border: 1px solid #ffffff25;
  border-radius: 9px;
  padding: 10px 16px;
  color: #ddd;
  background: transparent;
  cursor: pointer;
}
button:disabled {
  opacity: 0.5;
  cursor: wait;
}
.primary {
  background: #f5f5f5;
  color: #171717;
  font-weight: 600;
}
footer {
  justify-content: flex-end;
}
.error {
  color: #ffb1ac;
}
</style>
