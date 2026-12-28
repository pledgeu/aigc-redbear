<template>
  <div class="dev-heading">
    <div>
      <h1>Webhook</h1>
      <p>任务进入终态后，HiSpeed 将签名事件发送至当前应用的回调地址。</p>
    </div>
    <RouterLink
      class="dev-action"
      :to="{ ...go('developer-docs'), hash: '#webhook' }"
      >查看验签指南 <Right
    /></RouterLink>
  </div>
  <WebhookApplication
    v-if="active"
    :key="active.id + '/' + applicationSelection"
    :app="active.id"
  />
  <p v-else class="dev-empty">
    请先选择或<RouterLink :to="go('developer-keys')">创建应用</RouterLink>。
  </p>
</template>
<script setup lang="ts">
import { Right } from "@element-plus/icons-vue";
import { useWorkspace } from "./workspace";
import WebhookApplication from "./WebhookApplication.vue";
const { active, go, applicationSelection } = useWorkspace();
</script>
