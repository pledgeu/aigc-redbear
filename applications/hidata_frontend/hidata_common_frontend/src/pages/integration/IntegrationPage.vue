<template>
  <main class="integration-page">
    <header class="integration-page__header">
      <a href="/home">← 返回工作台</a>
      <span>PHASE 01 · COMMON CHAIN</span>
    </header>

    <section class="integration-page__hero">
      <p class="integration-page__eyebrow">端到端联调面板</p>
      <h1>链路 2 已解耦为三个清晰边界</h1>
      <p>{{ status?.chain || defaultChain }}</p>
      <button type="button" :disabled="statusLoading" @click="loadStatus">
        {{ statusLoading ? "检测中..." : "重新检测服务" }}
      </button>
    </section>

    <section class="integration-page__grid" aria-label="服务状态">
      <article class="integration-card is-frontend">
        <span>01 · UI</span>
        <h2>hidata_common_frontend</h2>
        <p>5173 · 当前页面可访问</p>
        <strong>运行中</strong>
      </article>
      <article
        v-for="component in status?.components || []"
        :key="component.name"
        class="integration-card"
        :class="`is-${component.status}`"
      >
        <span>{{
          component.name.includes("identity")
            ? "02 · AUTH"
            : component.name.includes("backend")
              ? "03 · API"
              : "04 · AI"
        }}</span>
        <h2>{{ component.name }}</h2>
        <p>{{ component.message || component.url || "地址未配置" }}</p>
        <strong>{{ component.status === "ok" ? "运行中" : "不可用" }}</strong>
      </article>
    </section>

    <p v-if="statusError" class="integration-page__error">{{ statusError }}</p>

    <section class="integration-page__demo">
      <div>
        <p class="integration-page__eyebrow">无数据库 / 无模型密钥</p>
        <h2>执行完整 Mock 往返</h2>
        <p>
          请求只进入 common 后端，再由后端调用 AIEND；浏览器不会直接访问 AIEND。
        </p>
      </div>
      <form @submit.prevent="submitMock">
        <label for="integration-prompt">测试提示词</label>
        <textarea
          id="integration-prompt"
          v-model="prompt"
          maxlength="2000"
          rows="4"
        ></textarea>
        <button
          type="submit"
          :disabled="mockLoading || !status?.mock_enabled || !prompt.trim()"
        >
          {{ mockLoading ? "链路执行中..." : "运行端到端 Mock" }}
        </button>
        <small v-if="!status?.mock_enabled">
          Mock 开关未在前后两个服务同时开启。
        </small>
      </form>
      <article v-if="mockResult" class="integration-result">
        <span>COMPLETED · {{ mockResult.mode }}</span>
        <h3>{{ mockResult.output_text }}</h3>
        <dl>
          <div>
            <dt>Trace ID</dt>
            <dd>{{ mockResult.trace_id }}</dd>
          </div>
          <div>
            <dt>Provider</dt>
            <dd>{{ mockResult.provider }}</dd>
          </div>
          <div>
            <dt>Model</dt>
            <dd>{{ mockResult.model }}</dd>
          </div>
        </dl>
      </article>
      <p v-if="mockError" class="integration-page__error">{{ mockError }}</p>
    </section>
  </main>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";

import type {
  IntegrationMockResult,
  IntegrationStatus,
} from "@/entities/integration/model/types";
import {
  fetchIntegrationStatus,
  runIntegrationMock,
} from "@/features/integration/api/integration-api";

import "./integration-page.css";

const defaultChain =
  "hidata_common_frontend -> hidata_common_backend -> hidata_aiend";
const prompt = ref("请验证 common 模块的端到端调用链路");
const status = ref<IntegrationStatus | null>(null);
const mockResult = ref<IntegrationMockResult | null>(null);
const statusLoading = ref(false);
const mockLoading = ref(false);
const statusError = ref("");
const mockError = ref("");

async function loadStatus() {
  statusLoading.value = true;
  statusError.value = "";
  try {
    status.value = await fetchIntegrationStatus();
  } catch (error) {
    status.value = null;
    statusError.value = error instanceof Error ? error.message : "服务检测失败";
  } finally {
    statusLoading.value = false;
  }
}

async function submitMock() {
  mockLoading.value = true;
  mockError.value = "";
  mockResult.value = null;
  try {
    mockResult.value = await runIntegrationMock(prompt.value.trim());
  } catch (error) {
    mockError.value =
      error instanceof Error ? error.message : "Mock 链路执行失败";
  } finally {
    mockLoading.value = false;
  }
}

onMounted(() => void loadStatus());
</script>
