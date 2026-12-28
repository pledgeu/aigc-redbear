<template>
  <div class="dev-code-example">
    <div class="dev-code-window">
      <div class="dev-code-header">
        <div class="dev-code-langs" role="tablist" aria-label="示例代码语言">
          <button
            v-for="item in langTabs"
            :key="item.value"
            type="button"
            :class="{ active: language === item.value }"
            @click="language = item.value"
          >
            {{ item.label }}
          </button>
        </div>
        <button type="button" class="dev-code-copy" @click="copy">
          <CopyDocument />
          <span>{{ copied ? "已复制" : "Copy" }}</span>
        </button>
      </div>
      <pre tabindex="0">{{ code }}</pre>
    </div>

    <p class="dev-caption">
      {{
        language === "python"
          ? "Python 3：先运行 python -m pip install requests，再保存为 .py 文件运行。"
          : language === "js"
            ? "Node.js 20+：保存为 .mjs 文件，使用 node 文件名.mjs 运行，无需安装 SDK。"
            : language === "curl"
              ? "Bash / zsh：需要 curl、jq、uuidgen，先设置 HIDATA_API_KEY。"
              : "字段以当前已发布模型定义为准。"
      }}
    </p>
    <p class="dev-caption">
      设置 <code>HIDATA_OUTPUT_FILE</code> 可将首个结果保存到指定路径。所有输出均可用当前应用的
      Key 请求 <code>outputs[].url</code> 获取。
      <a
        href="/api/open/v1/openapi.json"
        target="_blank"
        rel="noopener noreferrer"
        >查看完整 OpenAPI 协议 ↗</a
      >
    </p>
    <p v-if="notice" class="dev-caption" role="status">{{ notice }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { CopyDocument } from "@element-plus/icons-vue";
import { publicBaseUrl, type GenerationInput, type Model } from "./api";
import { sampleCode } from "./code-samples";

const props = defineProps<{ model: Model; input: GenerationInput }>();
const language = ref("curl");
const notice = ref("");
const copied = ref(false);

const langTabs = [
  { value: "curl", label: "cURL" },
  { value: "python", label: "python" },
  { value: "js", label: "node" },
  { value: "json", label: "JSON" },
  { value: "schema", label: "Schema" },
];

const code = computed(() =>
  sampleCode(language.value, publicBaseUrl(), props.model, props.input),
);

watch(code, () => {
  notice.value = "";
  copied.value = false;
});

async function copy() {
  try {
    await navigator.clipboard.writeText(code.value);
    copied.value = true;
    notice.value = "代码已复制。";
  } catch {
    notice.value = "请选中代码并手动复制。";
  }
}
</script>
