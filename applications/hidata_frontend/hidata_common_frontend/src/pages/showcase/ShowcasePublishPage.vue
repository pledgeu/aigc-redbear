<template>
  <main class="showcase-publish">
    <header>
      <RouterLink to="/home">返回创作首页</RouterLink>
      <h1>发布作品</h1>
      <p>
        选择自己的项目，发布不可变快照。资源处理完成后，按当前审核策略公开。
      </p>
      <p v-if="mockEnabled">本地 Mock 演示：不会实际公开文件或写入数据库。</p>
    </header>
    <form @submit.prevent="publish">
      <p v-if="loading" role="status">正在读取可发布项目…</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <button v-if="error" type="button" @click="loadSources(true)">
        重新读取项目
      </button>
      <label
        >选择项目<select v-model="source" :disabled="busy || loading">
          <option value="">请选择项目</option>
          <option
            v-for="item in sources"
            :key="item.source_project_key"
            :value="item.source_project_key"
          >
            {{ item.title }}
          </option>
        </select></label
      ><button
        v-if="nextOffset < total"
        type="button"
        :disabled="loading"
        @click="loadSources(false)"
      >
        加载更多项目
      </button>
      <label
        >作品分类<input
          v-model.trim="category"
          maxlength="50"
          :disabled="busy" /></label
      ><label
        >作品说明<textarea
          v-model="description"
          maxlength="5000"
          :disabled="busy"
          rows="4"
        /></label
      ><label
        ><input
          v-model="consent"
          type="checkbox"
          :disabled="busy"
        />我确认拥有项目及素材的公开使用权限，允许其他用户做同款复制。</label
      >
      <button type="submit" :disabled="busy || !source || !consent || loading">
        {{ busy ? "正在提交快照…" : "提交发布" }}
      </button>
    </form>
    <section v-if="result" role="status">
      <h2>
        {{
          result.status === "published"
            ? "已发布"
            : "已提交，等待资源处理或审核"
        }}
      </h2>
      <p>作品编号：{{ result.public_id }}</p>
      <RouterLink
        v-if="result.status === 'published'"
        :to="`/showcase/${result.public_id}`"
        >查看作品</RouterLink
      >
    </section>
  </main>
</template>
<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from "vue";
import {
  showcaseApi,
  type ShowcaseProjectType,
  type ShowcaseSourceProject,
  type ShowcaseProject,
} from "@/shared/api/showcase";
import { retainedShowcaseKey } from "@/features/showcase/model/operation-key";
import { mockEnabled } from "@/shared/config/runtime";
const type: ShowcaseProjectType = "canvas";
const source = ref(""),
  category = ref(""),
  description = ref(""),
  consent = ref(false),
  sources = ref<ShowcaseSourceProject[]>([]),
  total = ref(0),
  nextOffset = ref(0),
  loading = ref(false),
  busy = ref(false),
  error = ref(""),
  result = ref<ShowcaseProject | null>(null);
let version = 0,
  active = true;
watch([source, category, description], () => {
  result.value = null;
});
onBeforeUnmount(() => {
  active = false;
  version++;
});
async function loadSources(reset: boolean) {
  const request = ++version;
  loading.value = true;
  error.value = "";
  if (reset) {
    sources.value = [];
    total.value = 0;
    nextOffset.value = 0;
  }
  try {
    const page = await showcaseApi.listSources(
      type,
      nextOffset.value,
    );
    if (active && request === version) {
      sources.value.push(...page.items.filter((item) => item.project_type === type));
      nextOffset.value = page.offset + page.limit;
      total.value = page.total;
    }
  } catch (cause) {
    if (active && request === version)
      error.value = cause instanceof Error ? cause.message : "项目读取失败";
  } finally {
    if (active && request === version) loading.value = false;
  }
}
async function publish() {
  if (busy.value || !consent.value || !source.value) return;
  busy.value = true;
  error.value = "";
  try {
    result.value = await showcaseApi.publish({
      project_type: type,
      source_project_key: source.value,
      category: category.value || undefined,
      description: description.value || undefined,
      tags: [],
      idempotency_key: retainedShowcaseKey(
        `publish:${type}:${source.value}`,
        {
          project_type: type,
          source_project_key: source.value,
          category: category.value || undefined,
          description: description.value || undefined,
          tags: [],
        },
      ),
    });
  } catch (cause) {
    error.value =
      cause instanceof Error ? cause.message : "发布失败，可使用原请求重试";
  } finally {
    busy.value = false;
  }
}
onMounted(() => loadSources(true));
</script>
<style scoped>
.showcase-publish {
  max-width: 800px;
  margin: 36px auto;
  padding: 24px;
  color: var(--text-primary, #222);
  background: var(--bg-primary, #fff);
  border-radius: 20px;
}
.showcase-publish form {
  display: grid;
  gap: 18px;
}
.showcase-publish label {
  display: grid;
  gap: 8px;
}
.showcase-publish input,
.showcase-publish select,
.showcase-publish textarea,
.showcase-publish button {
  padding: 10px;
  border: 1px solid #ccc;
  border-radius: 8px;
  font: inherit;
}
.showcase-publish input[type="checkbox"] {
  width: 20px;
  height: 20px;
}
.showcase-publish section {
  margin-top: 24px;
}
.showcase-publish button {
  cursor: pointer;
}
.showcase-publish button:disabled {
  opacity: 0.5;
  cursor: default;
}
@media (max-width: 600px) {
  .showcase-publish {
    margin: 0;
    padding: 20px;
  }
}
</style>
