<template>
  <main class="canvas-integration">
    <header>
      <a href="/canvas">← 返回 Canvas</a>
      <span>INTEGRATION · CANONICAL CONTRACTS</span>
    </header>

    <section class="canvas-integration__hero">
      <p>CANVAS / AIEND / OSS</p>
      <h1>文件字节不再经过应用服务器</h1>
      <strong>{{ status?.chain || defaultChain }}</strong>
    </section>

    <section class="canvas-integration__components">
      <article
        v-for="component in status?.components || []"
        :key="String(component.name)"
      >
        <span>{{ component.status }}</span>
        <h2>{{ component.name }}</h2>
        <p>
          {{ component.mode || (component.port ? `:${component.port}` : "") }}
        </p>
      </article>
    </section>

    <section class="canvas-integration__flows">
      <h2>生产数据流</h2>
      <ol>
        <li v-for="flow in status?.storage_flows || []" :key="flow">
          {{ flow }}
        </li>
      </ol>
    </section>

    <section class="canvas-integration__test">
      <div>
        <p>可视化联调</p>
        <h2>同时验证 AI 链路与云函数控制面</h2>
      </div>
      <form @submit.prevent="runRoundtrip">
        <label for="canvas-integration-prompt">提示词</label>
        <textarea
          id="canvas-integration-prompt"
          v-model="prompt"
          rows="4"
        ></textarea>
        <button type="submit" :disabled="loading || !prompt.trim()">
          {{ loading ? "执行中..." : "运行零服务器带宽 Mock" }}
        </button>
      </form>
      <article v-if="result" class="canvas-integration__result">
        <strong>COMPLETED · {{ result.trace_id }}</strong>
        <div>
          <span>应用服务器文件字节</span>
          <b>{{ result.application_server_file_bytes }}</b>
        </div>
        <dl>
          <div>
            <dt>浏览器上传</dt>
            <dd>{{ result.upload_session.transfer }}</dd>
          </div>
          <div>
            <dt>OSS 确认</dt>
            <dd>{{ result.upload_confirmation.status }}</dd>
          </div>
          <div>
            <dt>供应商转存</dt>
            <dd>{{ result.provider_transfer.transfer }}</dd>
          </div>
          <div>
            <dt>AIEND</dt>
            <dd>
              {{ result.aiend.model }} · {{ result.aiend.execution_owner }}
            </dd>
          </div>
          <div>
            <dt>AI 任务</dt>
            <dd>{{ result.aiend.task_id }}</dd>
          </div>
        </dl>
      </article>
      <p v-if="error" class="canvas-integration__error">{{ error }}</p>
    </section>
  </main>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";

import type {
  IntegrationRoundtrip,
  IntegrationStatus,
} from "@/entities/integration/model/types";
import {
  getIntegrationStatus,
  runIntegrationRoundtrip,
} from "@/features/integration/api/integration-api";

import "./integration-page.css";

const defaultChain =
  "hidata_canvas_frontend -> hidata_canvas_backend -> hidata_aiend";
const prompt = ref("生成一张未来城市的 Canvas 概念图");
const status = ref<IntegrationStatus | null>(null);
const result = ref<IntegrationRoundtrip | null>(null);
const loading = ref(false);
const error = ref("");

async function loadStatus() {
  try {
    status.value = await getIntegrationStatus();
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "状态检测失败";
  }
}

async function runRoundtrip() {
  loading.value = true;
  error.value = "";
  result.value = null;
  try {
    result.value = await runIntegrationRoundtrip(prompt.value.trim());
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "联调失败";
  } finally {
    loading.value = false;
  }
}

onMounted(() => void loadStatus());
</script>
