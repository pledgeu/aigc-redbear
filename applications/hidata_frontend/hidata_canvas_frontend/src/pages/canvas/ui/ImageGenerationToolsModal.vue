<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount } from "vue";
import {
  panoramaSettings,
  type PanoramaSettings,
} from "../../../features/canvas/lib/image-generation-tools";
const props = defineProps<{
  mode: "panorama" | "reverse" | "layers";
  mock: boolean;
  busy: boolean;
  error: string;
}>();
const emit = defineEmits<{ close: []; submit: [settings: PanoramaSettings] }>();
const resolution = ref("1k"),
  quality = ref("medium"),
  layerCount = ref(4),
  layerPrompt = ref("");
const dialog = ref<HTMLElement>();
const title = computed(() =>
  props.mode === "panorama"
    ? "生成全景图"
    : props.mode === "reverse"
      ? "反推提示词"
      : "图层拆分设置",
);
const unsupported = computed(() => false);
let previousFocus: HTMLElement | null = null;
const keydown = (event: KeyboardEvent) => {
  event.stopImmediatePropagation();
  if (event.key === "Escape") emit("close");
  if (event.key !== "Tab") return;
  const buttons = [
    ...(dialog.value?.querySelectorAll<HTMLElement>(
      "button:not(:disabled), select, textarea",
    ) || []),
  ];
  const first = buttons[0],
    last = buttons.at(-1);
  if (
    event.shiftKey &&
    (document.activeElement === first ||
      document.activeElement === dialog.value)
  ) {
    event.preventDefault();
    last?.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first?.focus();
  }
};
onMounted(() => {
  previousFocus =
    document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;
  dialog.value?.focus();
  window.addEventListener("keydown", keydown, true);
});
onBeforeUnmount(() => {
  window.removeEventListener("keydown", keydown, true);
  previousFocus?.focus();
});
</script>
<template>
  <div
    class="image-generation-tools-backdrop"
    @pointerdown.stop
    @mousedown.stop
    @click.stop
  >
    <section
      ref="dialog"
      class="image-generation-tools"
      role="dialog"
      aria-modal="true"
      :aria-label="title"
      tabindex="-1"
    >
      <header>
        <span
          ><b>{{ title }}</b
          ><small>{{
            mode === "panorama"
              ? "以当前图片为参考，生成 2:1 全景环境"
              : mode === "layers"
                ? "分离主体与背景，生成可独立编辑的 PNG 图层"
                : "从图片提取构图、光影与材质描述"
          }}</small></span
        ><button
          type="button"
          aria-label="关闭图片工具设置"
          @click="emit('close')"
        >
          ×
        </button>
      </header>
      <template v-if="mode === 'panorama'">
        <label
          >清晰度<select
            v-model="resolution"
            aria-label="全景清晰度"
            :disabled="busy"
          >
            <option value="1k">1K</option>
            <option value="2k">2K</option>
          </select></label
        >
        <label
          >质量<select v-model="quality" aria-label="全景质量" :disabled="busy">
            <option value="low">标准</option>
            <option value="medium">中等质量</option>
            <option value="high">高质量</option>
          </select></label
        >
        <p>保留原图。生成任务沿用当前模型、参数和积分校验。</p>
      </template>
      <template v-else-if="mode === 'layers'">
        <textarea
          v-model="layerPrompt"
          rows="3"
          maxlength="1000"
          placeholder="可选：描述希望分离的主体，例如人物、商品、背景"
          aria-label="图层拆分描述"
        />
        <label
          >目标图层数<select
            v-model.number="layerCount"
            aria-label="目标图层数"
          >
            <option
              v-for="count in [2, 3, 4, 5, 6, 7, 8]"
              :key="count"
              :value="count"
            >
              {{ count }} 层
            </option>
          </select></label
        >
        <p>
          {{
            mock
              ? "本地仅演示操作流程，未执行真实AI图层拆分。"
              : "使用已配置的专用分层模型，按真实任务报价计费；生成PNG图层分别保存。"
          }}
        </p>
      </template>
      <p v-else>
        {{
          mock
            ? "本地演示将生成中英文提示词示例，未实际识别当前图片。"
            : "使用已启用且支持图片输入的 Doubao 2.1 Pro 模型，按真实文本任务计费。"
        }}
      </p>
      <p
        v-if="mock && mode === 'panorama'"
        class="image-generation-tools__notice"
      >
        本地 Mock：返回示例图片，不调用真实 AI 服务或消耗积分。
      </p>
      <p v-if="error" role="alert">{{ error }}</p>
      <button
        class="image-generation-tools__submit"
        type="button"
        :disabled="busy || unsupported"
        @click="
          emit('submit', {
            ...panoramaSettings(resolution, quality),
            layerCount,
            layerPrompt,
          })
        "
      >
        {{
          busy
            ? "处理中…"
            : unsupported
              ? "暂不可用"
              : mode === "reverse"
                ? mock
                  ? "生成演示提示词"
                  : "反推提示词"
                : mode === "layers"
                  ? "拆分图层"
                  : "生成全景图"
        }}
      </button>
    </section>
  </div>
</template>
<style scoped src="../styles/image-generation-tools.css"></style>
