<template>
  <nav class="dev-breadcrumb" aria-label="面包屑导航">
    <RouterLink :to="go('developer-dashboard')">首页</RouterLink>
    <span>/</span>
    <RouterLink :to="go('developer-models')">探索</RouterLink>
    <template v-if="model">
      <span>/</span>
      <strong>{{ model.name }}</strong>
    </template>
  </nav>

  <p v-if="catalog.loading.value" class="dev-empty">正在读取模型…</p>
  <p v-else-if="catalog.error.value" class="dev-alert">
    {{ catalog.error.value }}
    <button type="button" @click="catalog.refresh">重试</button>
  </p>
  <p v-else-if="!selectedModel" class="dev-empty">当前账号无法使用此模型。</p>
  <p v-else-if="selectedModel && isTextModel(selectedModel)" class="dev-empty">
    <a :href="TEXT_MODELS_URL">前往 OpenHiRouter 使用文本模型 ↗</a>
  </p>
  <template v-else-if="model">
    <div class="dev-play-hero">
      <div class="dev-play-title-row">
        <div class="dev-play-identity">
          <span class="dev-model-icon lg" :data-modality="model.modality">
            <component :is="mediaIcon(model.modality)" />
          </span>
          <h1>
            <span class="dev-vendor-prefix">hispeed/</span>{{ model.name }}
          </h1>
          <button
            type="button"
            class="dev-icon-button sm"
            title="复制模型 ID"
            aria-label="复制模型 ID"
            @click="copyId"
          >
            <CopyDocument />
          </button>
          <RouterLink
            class="dev-icon-button sm"
            :to="go('developer-docs')"
            title="查看接入文档"
            aria-label="查看接入文档"
          >
            <Document />
          </RouterLink>
        </div>

        <div class="dev-play-actions">
          <button
            type="button"
            class="dev-action sm"
            :aria-pressed="preferences.favorites.includes(model.id)"
            @click="toggleFavorite(model.id)"
          >
            <StarFilled v-if="preferences.favorites.includes(model.id)" />
            <Star v-else />
            {{
              preferences.favorites.includes(model.id) ? "已收藏" : "添加到收藏"
            }}
          </button>
          <button type="button" class="dev-action sm" @click="copyId">
            {{ copyText || "复制 ID" }}
          </button>
          <button
            type="button"
            class="dev-action sm"
            @click="setTab(!showCode)"
          >
            {{ showCode ? "返回体验" : "API 代码" }}
          </button>
        </div>
      </div>

      <p class="dev-play-desc">
        {{
          model.description ||
          `${model.name} 支持高质量多模态生成与快速迭代，提供网页在线体验与统一 REST 推理 API，无冷启动、按需计费。`
        }}
      </p>

      <div class="dev-play-tags">
        <span class="dev-task-tag">{{
          taskLabels[model.task_type] || model.task_type
        }}</span>
        <code class="dev-id-chip">{{ model.id }}</code>
      </div>
    </div>

    <div class="dev-tabs">
      <button
        type="button"
        :class="{ selected: !showCode }"
        @click="setTab(false)"
      >
        体验
      </button>
      <button
        type="button"
        :class="{ selected: showCode }"
        @click="setTab(true)"
      >
        API
      </button>
      <RouterLink :to="go('developer-history', {}, { model: model.id })"
        >历史</RouterLink
      >
      <RouterLink :to="go('developer-docs')">SDK 指南</RouterLink>
    </div>

    <div v-if="showCode" class="dev-api-doc-layout">
      <aside class="dev-card dev-api-toc" aria-label="本页目录">
        <span class="dev-api-toc-title">ON THIS PAGE</span>
        <a href="#api-quickstart">Quick start</a>
        <a href="#api-auth">Authentication</a>
        <a href="#api-schema">Input schema</a>
        <a href="#api-webhooks">Webhooks &amp; files</a>
      </aside>

      <article class="dev-card dev-api-article">
        <header class="dev-api-header">
          <div class="dev-api-badges">
            <span class="dev-pill-blue">Async inference</span>
            <span class="dev-task-tag">{{
              taskLabels[model.task_type] || model.task_type
            }}</span>
          </div>
          <h2>{{ model.id }} API</h2>
          <p class="dev-play-desc">
            {{
              model.description ||
              `通过统一 REST 推理接口调用 ${model.name}，支持同步/异步轮询、报价校验与 Webhook 回调。`
            }}
          </p>
          <div class="dev-endpoint-bar">
            <code>POST {{ endpointUrl }}</code>
            <button type="button" class="dev-action sm" @click="copyEndpoint">
              <CopyDocument />
              {{ endpointCopied ? "已复制" : "Copy" }}
            </button>
          </div>
          <div class="dev-actions">
            <RouterLink class="dev-action primary sm" :to="go('developer-keys')"
              >Get API key</RouterLink
            >
            <a
              class="dev-action sm"
              href="/api/open/v1/openapi.json"
              target="_blank"
              rel="noopener noreferrer"
              >OpenAPI ↗</a
            >
            <RouterLink class="dev-action sm" :to="go('developer-docs')"
              >Open full docs ↗</RouterLink
            >
          </div>
        </header>

        <section id="api-quickstart" class="dev-api-section">
          <h3>Quick start</h3>
          <p class="dev-caption">
            下方示例已自动同步当前在线体验表单中的提示词与参数，支持直接复制并在服务端运行。
          </p>
          <CodeExample
            v-if="!restoring && !parameterProblem"
            :model="model"
            :input="input"
          />
          <p v-else-if="parameterProblem" class="dev-caption">
            修正参数 JSON 后即可生成当前请求的调用代码。
          </p>
        </section>

        <section id="api-auth" class="dev-api-section">
          <h3>Authentication</h3>
          <p class="dev-caption">
            所有接口均通过 HTTP Header 携带当前应用的 HiSpeed API Key 进行鉴权：
          </p>
          <pre tabindex="0">Authorization: Bearer $HIDATA_API_KEY</pre>
        </section>

        <section id="api-schema" class="dev-api-section">
          <h3>Input schema</h3>
          <div class="dev-scroll">
            <table class="dev-table">
              <thead>
                <tr>
                  <th>参数名</th>
                  <th>类型</th>
                  <th>默认值 / 可选范围</th>
                  <th>说明</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>
                    <code>{{ isSpeech(model) ? "text" : "prompt" }}</code>
                    <span class="dev-pill-blue sm">required</span>
                  </td>
                  <td><code>string</code></td>
                  <td class="dev-muted-cell">—</td>
                  <td>
                    {{
                      isSpeech(model)
                        ? "需要朗读的文本内容"
                        : "描述生成目标的提示词"
                    }}
                  </td>
                </tr>
                <tr v-for="(rule, name) in model.parameters" :key="name">
                  <td>
                    <code>{{ name }}</code>
                    <span
                      v-if="requiredParameter(name, rule.required)"
                      class="dev-pill-blue sm"
                      >required</span
                    >
                  </td>
                  <td>
                    <code>{{
                      Array.isArray(rule.type)
                        ? rule.type.join(" | ")
                        : rule.type || "string"
                    }}</code>
                  </td>
                  <td>
                    <code v-if="rule.default !== undefined">{{
                      JSON.stringify(rule.default)
                    }}</code>
                    <span v-else class="dev-muted-cell">—</span>
                    <small v-if="rule.enum?.length"
                      >可选: {{ rule.enum.join(", ") }}</small
                    >
                  </td>
                  <td>
                    {{ rule.description || rule.title || labels[name] || "—" }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section id="api-webhooks" class="dev-api-section">
          <h3>Webhooks &amp; files</h3>
          <p class="dev-caption">
            需要任务完成自动回调或大文件直传？前往
            <RouterLink :to="go('developer-webhooks')"
              >Webhook 回调设置</RouterLink
            >
            或查阅
            <RouterLink
              :to="{ ...go('developer-docs'), hash: '#direct-upload' }"
              >文件直传与素材输入指南</RouterLink
            >。
          </p>
        </section>
      </article>
    </div>

    <div v-else class="dev-play-layout">
      <section class="dev-card dev-panel dev-play-form-panel">
        <div class="dev-panel-heading compact">
          <h2>输入</h2>
          <div class="dev-segmented" role="group" aria-label="参数编辑方式">
            <button
              type="button"
              :class="{ active: !jsonMode }"
              :disabled="structuredParameters || !!jsonParameters.error"
              @click="selectParameterMode(false)"
            >
              Form
            </button>
            <button
              type="button"
              :class="{ active: jsonMode }"
              @click="selectParameterMode(true)"
            >
              JSON
            </button>
          </div>
        </div>

        <p v-if="restoring" class="dev-empty" role="status">
          正在读取历史参数与素材…
        </p>
        <form v-else class="dev-form" @submit.prevent="submit">
          <div class="dev-field-block">
            <div class="dev-field-label-row">
              <span class="dev-field-key">
                {{ isSpeech(model) ? "text" : "prompt"
                }}<em aria-hidden="true">*</em>
                <small>{{ isSpeech(model) ? "朗读文本" : "提示词" }}</small>
              </span>
              <button
                type="button"
                class="dev-micro-btn"
                @click="fillSamplePrompt"
              >
                ✦ 示例提示词
              </button>
            </div>
            <textarea
              v-model="prompt"
              required
              rows="6"
              maxlength="20000"
              :aria-label="isSpeech(model) ? '朗读文本' : '提示词'"
              :placeholder="
                isSpeech(model) ? '输入需要朗读的文本…' : '描述希望生成的内容…'
              "
            />
          </div>

          <FileInputs
            v-if="model.file_inputs?.max_files"
            :key="uploadKey"
            :rules="model.file_inputs"
            :app="active?.id || ''"
            v-model:files="files"
            @busy="uploading = $event"
          />

          <template v-if="jsonMode">
            <label>
              <span class="dev-field-key">
                parameters <small>参数 JSON</small>
              </span>
              <textarea
                v-model="parameterJson"
                rows="10"
                spellcheck="false"
                required
                class="dev-mono-textarea"
              />
            </label>
            <details class="dev-schema-details">
              <summary>查看参数 Schema</summary>
              <pre>{{ JSON.stringify(model.input_schema, null, 2) }}</pre>
            </details>
          </template>

          <template v-else>
            <label v-for="(rule, name) in model.parameters" :key="name">
              <span class="dev-field-key">
                {{ name
                }}<em v-if="requiredParameter(name, rule.required)">*</em>
                <small>{{ rule.title || labels[name] || "" }}</small>
              </span>
              <select
                v-if="rule.type === 'array' && arrayChoices(rule.items).length"
                multiple
                :value="params[name] || []"
                :aria-label="String(rule.title || name)"
                @change="
                  params[name] = Array.from(
                    ($event.target as HTMLSelectElement).selectedOptions,
                    (option) => option.value,
                  )
                "
              >
                <option
                  v-for="value in arrayChoices(rule.items)"
                  :key="value"
                  :value="value"
                >
                  {{ value }}
                </option>
              </select>
              <textarea
                v-else-if="rule.type === 'array'"
                :value="
                  Array.isArray(params[name])
                    ? (params[name] as string[]).join('\n')
                    : ''
                "
                rows="5"
                placeholder="每行填写一项"
                :required="requiredParameter(name, rule.required)"
                @input="
                  params[name] = ($event.target as HTMLTextAreaElement).value
                    .split('\n')
                    .filter((line) => line.trim().length)
                "
              />
              <select
                v-else-if="rule.enum"
                v-model="params[name]"
                :required="requiredParameter(name, rule.required)"
              >
                <option :value="undefined">默认</option>
                <option
                  v-for="val in rule.enum"
                  :key="String(val)"
                  :value="val"
                >
                  {{ val }}
                </option>
              </select>
              <select
                v-else-if="rule.type === 'boolean'"
                v-model="params[name]"
                :required="requiredParameter(name, rule.required)"
              >
                <option :value="undefined">默认</option>
                <option :value="true">开启 (true)</option>
                <option :value="false">关闭 (false)</option>
              </select>
              <input
                v-else-if="rule.type === 'number' || rule.type === 'integer'"
                v-model.number="params[name]"
                type="number"
                :step="rule.type === 'integer' ? 1 : 'any'"
                :min="rule.minimum"
                :max="rule.maximum"
                :required="requiredParameter(name, rule.required)"
              />
              <textarea
                v-else-if="
                  ['lyrics', 'voice_prompt', 'music_style'].includes(name)
                "
                :value="String(params[name] ?? '')"
                rows="3"
                :maxlength="rule.maxLength"
                :required="requiredParameter(name, rule.required)"
                @input="
                  params[name] = ($event.target as HTMLTextAreaElement).value
                "
              />
              <input
                v-else
                v-model="params[name]"
                type="text"
                :minlength="rule.minLength"
                :maxlength="rule.maxLength"
                :required="requiredParameter(name, rule.required)"
              />
              <small v-if="rule.description" class="dev-field-help">{{
                rule.description
              }}</small>
            </label>
          </template>

          <p v-if="parameterProblem" class="dev-error" role="alert">
            {{ parameterProblem }}
          </p>
          <p v-if="!active" class="dev-caption">
            在线试用需要先选择或创建一个工作空间应用。<RouterLink
              :to="go('developer-keys')"
              >前往创建</RouterLink
            >
          </p>
          <p v-else-if="quoteError" class="dev-error" role="alert">
            {{ quoteError }}
            <button type="button" class="dev-link" @click="quoteRevision++">
              重取报价
            </button>
          </p>
          <p v-else-if="quoteBusy" class="dev-caption">正在计算所需积分…</p>
          <p v-if="message" class="dev-error" role="alert">{{ message }}</p>

          <div class="dev-play-submit-bar">
            <button
              type="button"
              class="dev-action dev-reset-btn"
              :disabled="generationBusy || resultLoading"
              @click="resetForm"
            >
              清除
            </button>
            <button
              class="dev-action brand dev-run"
              :disabled="
                generationBusy ||
                resultLoading ||
                !active ||
                !ready ||
                (!lockedRetry && !quote)
              "
            >
              <span
                v-if="generationBusy || resultLoading"
                class="dev-button-spinner"
                aria-hidden="true"
              ></span>
              {{
                submitting
                  ? "正在提交…"
                  : resultLoading
                    ? "加载结果…"
                    : generationBusy
                      ? "生成中…"
                      : lockedRetry
                        ? "恢复上次提交"
                        : quote
                          ? `生成 · ${points(quote.quoted_points)} 积分`
                          : actionLabel
              }}
            </button>
          </div>
        </form>
      </section>

      <section class="dev-card dev-panel dev-play-output-panel">
        <div class="dev-output-toolbar">
          <div class="dev-ready-indicator" :data-state="stageState">
            <span class="dev-ready-dot"></span>
            <span>{{ stageLabel }}</span>
            <span v-if="startedAt" class="dev-generation-elapsed">{{
              elapsedLabel
            }}</span>
          </div>

          <div class="dev-output-controls">
            <ResultToolbar
              :task="submitting ? null : task"
              :ready="!generationBusy && !resultLoading"
              :refreshing="taskRefreshing"
              @refresh="retry"
            />
            <RouterLink
              v-if="taskId"
              class="dev-action sm"
              :to="go('developer-history', { taskId })"
              >任务详情 <Right
            /></RouterLink>
            <div class="dev-segmented" role="group" aria-label="输出展示模式">
              <button
                type="button"
                :class="{ active: outputMode === 'preview' }"
                @click="outputMode = 'preview'"
              >
                预览
              </button>
              <button
                type="button"
                :class="{ active: outputMode === 'json' }"
                @click="outputMode = 'json'"
              >
                JSON
              </button>
            </div>
          </div>
        </div>

        <p v-if="problem" class="dev-alert" role="alert">
          {{ problem }} <button type="button" @click="retry">重试查询</button>
        </p>

        <div
          class="dev-output-stage"
          :aria-busy="generationBusy || resultLoading"
        >
          <div
            v-if="submitting"
            class="dev-generation-pending"
            role="status"
            aria-live="polite"
          >
            <span class="dev-generation-spinner" aria-hidden="true"></span>
            <strong>正在提交…</strong>
            <span>正在确认报价并受理任务，请稍候。</span>
          </div>
          <div
            v-else-if="lockedRetry && message"
            class="dev-generation-pending"
            role="status"
          >
            <strong>提交结果待确认</strong>
            <span
              >请点击“恢复上次提交”，使用原请求继续查询，避免重复计费。</span
            >
          </div>
          <template v-else-if="task">
            <pre v-if="outputMode === 'json'" class="dev-json-stage">{{
              JSON.stringify(task, null, 2)
            }}</pre>
            <TaskOutput
              v-else
              :task="task"
              primary
              @media-ready="onMediaReady"
            />
          </template>
          <p v-else-if="taskId && !problem" class="dev-empty">
            正在读取已受理任务…
          </p>
          <div v-else-if="!problem" class="dev-preview-empty">
            <template v-if="outputMode === 'json'">
              <pre class="dev-json-stage">{{
                JSON.stringify(input, null, 2)
              }}</pre>
            </template>
            <template v-else>
              <span class="dev-empty-icon">
                <component :is="mediaIcon(model.modality)" />
              </span>
              <strong>等待{{ actionLabel }}</strong>
              <span
                >左侧配置提示词与参数并点击“生成”，结果将在此实时呈现。</span
              >
            </template>
          </div>
        </div>
      </section>
    </div>
    <p v-if="model?.supplier" class="dev-caption">
      {{ model.supplier.name }} · {{ model.supplier.price_note }}
    </p>
    <p v-else-if="model?.pricing" class="dev-caption">
      售价按成本 × {{ model.pricing.multiplier }} 计算，最终以本次报价为准。
    </p>
    <RecentOutputs
      v-if="model"
      :model="model.id"
      :busy="generationBusy || resultLoading"
      @preview="previewRecent"
      :refresh-key="task?.status === 'succeeded' ? task.task_id : ''"
    />
  </template>
</template>

<script setup lang="ts">
import { computed, ref, shallowRef, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  CopyDocument,
  Document,
  Right,
  Star,
  StarFilled,
} from "@element-plus/icons-vue";
import {
  api,
  ApiError,
  humanError,
  points,
  publicBaseUrl,
  isTerminal,
  statuses,
  type GenerationInput,
  type InputFile,
  type Quote,
  type Generation,
} from "./api";
import {
  isSpeech,
  mediaIcon,
  mediaLabels,
  samplePrompt,
  taskLabels,
} from "./capabilities";
import { isTextModel, TEXT_MODELS_URL } from "./model-access";
import FileInputs from "./FileInputs.vue";
import { fileInputProblems } from "./file-inputs";
import { useWorkspace } from "./workspace";
import { useTaskReader } from "./task-reader";
import CodeExample from "./CodeExample.vue";
import TaskOutput from "./TaskOutput.vue";
import RecentOutputs from "./RecentOutputs.vue";
import ResultToolbar from "./ResultToolbar.vue";
import {
  parseParameterJson,
  requestFingerprint,
  requiresParameterJson,
} from "./parameter-json";

const route = useRoute();
const router = useRouter();
const {
  active,
  catalog,
  models,
  go,
  usage,
  wallet,
  preferences,
  toggleFavorite,
} = useWorkspace();

const selectedModel = computed(() =>
  models.value.find((m) => m.id === route.params.modelId),
);
watch(
  selectedModel,
  (selected) => {
    if (selected && isTextModel(selected))
      window.location.assign(TEXT_MODELS_URL);
  },
  { immediate: true },
);
// Never initialize uploads, quotes or generation for an external text model.
const model = computed(() => {
  const selected = selectedModel.value;
  return selected && !isTextModel(selected) ? selected : undefined;
});

const files = ref<InputFile[]>([]);
const uploading = ref(false);
const restoring = ref(false);
const outputMode = ref<"preview" | "json">("preview");
const sampleCursor = ref(0);

const uploadKey = computed(() =>
  JSON.stringify([
    active.value?.id,
    model.value?.id,
    route.query.reuse,
    route.query.example,
  ]),
);

const actionLabel = computed(
  () => "生成" + (mediaLabels[model.value?.modality || ""] || "结果"),
);
const showCode = computed(() => route.query.tab === "api");
const prompt = ref("");
const params = ref<Record<string, unknown>>({});
const parameterJson = ref("{}");
const manualJsonMode = ref(false);

const structuredParameters = computed(() =>
  requiresParameterJson(model.value?.input_schema || {}),
);
const jsonMode = computed(
  () => manualJsonMode.value || structuredParameters.value,
);
const jsonParameters = computed(() =>
  jsonMode.value
    ? parseParameterJson(
        parameterJson.value,
        model.value?.input_schema?.required,
      )
    : { value: null, error: "" },
);

const taskId = ref("");
const acceptedTask = shallowRef<{ app: string; task: Generation } | null>(null);
const startedAt = ref(0),
  stoppedAt = ref(0),
  clockNow = ref(Date.now());
const loadedResult = ref({ taskId: "", ready: false, failed: false });
const submitting = ref(false);
const message = ref("");
const copyText = ref("");
const endpointCopied = ref(false);
const endpointUrl = computed(() => `${publicBaseUrl()}/generations`);
const quote = ref<Quote | null>(null);
const quoteError = ref("");
const quoteBusy = ref(false);
const quoteRevision = ref(0);

const pending = ref<{
  app: string;
  input: GenerationInput;
  key: string;
  fingerprint: string;
} | null>(null);

const input = computed<GenerationInput>(() => ({
  model: model.value?.id || "",
  prompt: prompt.value.trim(),
  ...(files.value.length ? { input_files: files.value } : {}),
  parameters: jsonMode.value
    ? jsonParameters.value.value || {}
    : Object.fromEntries(
        Object.entries(params.value).filter(
          ([, v]) => v !== undefined && v !== "" && v !== null,
        ),
      ),
}));

const parameterProblem = computed(() =>
  jsonMode.value
    ? jsonParameters.value.error
    : parseParameterJson(
        JSON.stringify(input.value.parameters),
        model.value?.input_schema?.required,
      ).error,
);

function requiredParameter(name: string, legacyRequired?: boolean) {
  const required = model.value?.input_schema?.required;
  return Boolean(
    legacyRequired || (Array.isArray(required) && required.includes(name)),
  );
}

function arrayChoices(items: unknown): string[] {
  if (
    !items ||
    typeof items !== "object" ||
    !("enum" in items) ||
    !Array.isArray(items.enum)
  )
    return [];
  return items.enum.filter(
    (value): value is string => typeof value === "string",
  );
}

function selectParameterMode(json: boolean) {
  if (json === jsonMode.value) return;
  if (json)
    parameterJson.value = JSON.stringify(input.value.parameters, null, 2);
  else {
    if (structuredParameters.value || jsonParameters.value.error) return;
    params.value = { ...jsonParameters.value.value };
  }
  manualJsonMode.value = json;
}

function fillSamplePrompt() {
  if (!model.value) return;
  sampleCursor.value = (sampleCursor.value + 1) % 3;
  prompt.value = samplePrompt(model.value, sampleCursor.value);
}

function resetForm() {
  if (!model.value) return;
  prompt.value = "";
  files.value = [];
  params.value = {
    ...Object.fromEntries(
      Object.entries(model.value.parameters)
        .filter(([, rule]) => rule.default !== undefined)
        .map(([name, r]) => [name, r.default]),
    ),
    ...model.value.defaults,
  };
  parameterJson.value = JSON.stringify(params.value, null, 2);
  message.value = "";
  pending.value = null;
}

const ready = computed(
  () =>
    !!input.value.model &&
    !!input.value.prompt &&
    !restoring.value &&
    !parameterProblem.value &&
    !uploading.value &&
    fileInputProblems(model.value?.file_inputs, files.value).length === 0,
);

const fingerprint = computed(() => requestFingerprint(input.value));
const lockedRetry = computed(
  () =>
    !!pending.value &&
    pending.value.app === active.value?.id &&
    pending.value.fingerprint === fingerprint.value,
);

const labels: Record<string, string> = {
  speaker: "音色",
  language: "语言",
  emotion: "情感",
  bit_rate: "比特率",
  pitch: "音高",
  enable_subtitle: "生成字幕",
  voice_prompt: "声音描述",
  music_mode: "音乐模式",
  lyrics: "歌词",
  music_style: "音乐风格",
  music_title: "曲名",
  vocal_gender: "人声类型",
  return_last_frame: "返回尾帧",
  speed: "语速",
  volume: "音量",
  format: "格式",
  sample_rate: "采样率",
  duration: "时长（秒）",
  fps: "帧率",
  resolution: "分辨率",
  aspect_ratio: "宽高比",
  generate_audio: "生成配音",
  negative_prompt: "反向提示词",
  size: "尺寸",
  ratio: "宽高比",
  quality: "画质",
  output_format: "输出格式",
  seed: "随机种子",
  max_images: "图片数量",
  watermark: "水印",
  guidance_scale: "引导强度",
};

let submissionVersion = 0;
const {
  task,
  problem,
  retry,
  loading: taskRefreshing,
} = useTaskReader(
  () => [active.value?.id || "", taskId.value],
  () => acceptedTask.value,
);

const generationBusy = computed(
  () =>
    submitting.value ||
    Boolean(taskId.value && (!task.value || !isTerminal(task.value.status))),
);
const resultLoading = computed(
  () =>
    outputMode.value === "preview" &&
    task.value?.status === "succeeded" &&
    task.value.outputs.length > 0 &&
    (loadedResult.value.taskId !== task.value.task_id ||
      !loadedResult.value.ready),
);
const elapsedLabel = computed(
  () =>
    `${Math.max(0, ((stoppedAt.value || clockNow.value) - startedAt.value) / 1000).toFixed(1)}s`,
);
function onMediaReady(state: {
  taskId: string;
  ready: boolean;
  failed: boolean;
}) {
  if (state.taskId === taskId.value && task.value?.status === "succeeded")
    loadedResult.value = state;
}
watch(
  () =>
    Boolean(
      startedAt.value &&
      !stoppedAt.value &&
      (generationBusy.value || resultLoading.value || lockedRetry.value),
    ),
  (running, _, clean) => {
    if (!running) return;
    clockNow.value = Date.now();
    const timer = window.setInterval(() => {
      clockNow.value = Date.now();
    }, 100);
    clean(() => window.clearInterval(timer));
  },
);

const stageState = computed(() => {
  if (submitting.value) return "submitting";
  if (resultLoading.value) return "loading";
  if (!task.value) return taskId.value ? "running" : "ready";
  return task.value.status;
});

const stageLabel = computed(() => {
  if (submitting.value) return "提交中";
  if (resultLoading.value) return "加载结果";
  if (
    task.value?.status === "succeeded" &&
    loadedResult.value.taskId === task.value.task_id &&
    loadedResult.value.failed
  )
    return "结果预览异常";
  if (!task.value) return taskId.value ? "处理中" : "就绪";
  return statuses[task.value.status] || task.value.status;
});

watch(
  [
    model,
    () => active.value?.id,
    () => route.query.example,
    () => route.query.reuse,
  ],
  async ([item, app, example, reuse], _, clean) => {
    let current = true;
    clean(() => {
      current = false;
    });
    pending.value = null;
    acceptedTask.value = null;
    startedAt.value = 0;
    stoppedAt.value = 0;
    loadedResult.value = { taskId: "", ready: false, failed: false };
    submissionVersion++;
    submitting.value = false;
    files.value = [];
    uploading.value = false;
    restoring.value = Boolean(item && app && typeof reuse === "string");
    taskId.value = "";
    message.value = "";
    copyText.value = "";
    if (!item) return;
    manualJsonMode.value = false;
    prompt.value = samplePrompt(item, Number(example || 0));
    params.value = {
      ...Object.fromEntries(
        Object.entries(item.parameters)
          .filter(([, rule]) => rule.default !== undefined)
          .map(([name, r]) => [name, r.default]),
      ),
      ...item.defaults,
    };
    parameterJson.value = JSON.stringify(params.value, null, 2);
    if (app && typeof reuse === "string") {
      try {
        const old = await api.task(app, reuse);
        if (!current) return;
        if (old.model !== item.id) throw new Error("此任务使用了其他模型。");

        prompt.value = old.prompt;
        params.value = { ...old.parameters };
        parameterJson.value = JSON.stringify(params.value, null, 2);
        files.value = (old.input_files || []).map(({ file_id, role }) => ({
          file_id,
          role,
        }));
      } catch (e) {
        if (current) {
          prompt.value = "";
          message.value = humanError(e);
        }
      } finally {
        if (current) restoring.value = false;
      }
    }
  },
  { immediate: true },
);

watch(
  [() => active.value?.id, fingerprint, ready, quoteRevision],
  ([app], _, clean) => {
    let current = true;
    let expiryTimer = 0;
    quote.value = null;
    quoteError.value = "";
    quoteBusy.value = !!(app && ready.value);
    const timer = window.setTimeout(async () => {
      if (!app || !ready.value) return;
      try {
        const result = await api.quote(app, input.value);
        if (current) {
          quote.value = result;
          const ms = Date.parse(result.expires_at) - Date.now();
          if (Number.isFinite(ms))
            expiryTimer = window.setTimeout(
              () => {
                quote.value = null;
                quoteError.value = "报价已过期。";
              },
              Math.max(ms, 0),
            );
        }
      } catch (e) {
        if (current) quoteError.value = humanError(e);
      } finally {
        if (current) quoteBusy.value = false;
      }
    }, 450);
    clean(() => {
      current = false;
      window.clearTimeout(timer);
      window.clearTimeout(expiryTimer);
    });
  },
  { immediate: true, flush: "sync" },
);

watch(
  () => [task.value?.status, resultLoading.value] as const,
  ([current, loading], previous) => {
    if (current && isTerminal(current) && !loading && !stoppedAt.value)
      stoppedAt.value = Date.now();
    const old = previous?.[0];
    if (current && current !== old && isTerminal(current)) {
      usage.refresh();
      wallet.refresh();
    }
  },
);

function setTab(code: boolean) {
  void router.replace({
    query: { ...route.query, tab: code ? "api" : undefined },
  });
}

async function copyId() {
  if (model.value) {
    try {
      await navigator.clipboard.writeText(model.value.id);
      copyText.value = "已复制";
    } catch {
      copyText.value = "请手动复制";
    }
  }
}

async function copyEndpoint() {
  try {
    await navigator.clipboard.writeText(endpointUrl.value);
    endpointCopied.value = true;
    window.setTimeout(() => {
      endpointCopied.value = false;
    }, 1800);
  } catch {
    /* Clipboard is optional. */
  }
}

function previewRecent(result: Generation) {
  const app = active.value?.id;
  if (
    !app ||
    generationBusy.value ||
    resultLoading.value ||
    result.model !== model.value?.id
  )
    return;
  acceptedTask.value = { app, task: result };
  taskId.value = result.task_id;
  loadedResult.value = { taskId: "", ready: false, failed: false };
  startedAt.value = 0;
  stoppedAt.value = 0;
  outputMode.value = "preview";
}

async function submit() {
  const app = active.value?.id;
  if (!app || generationBusy.value || resultLoading.value || !ready.value)
    return;
  if (!lockedRetry.value) {
    if (!quote.value || Date.parse(quote.value.expires_at) <= Date.now()) {
      quoteRevision.value++;
      return;
    }
    pending.value = {
      app,
      input: JSON.parse(
        JSON.stringify({
          ...input.value,
          max_points: quote.value.quoted_points,
        }),
      ),
      key: crypto.randomUUID(),
      fingerprint: fingerprint.value,
    };
    startedAt.value = Date.now();
    stoppedAt.value = 0;
  }
  const attempt = pending.value!;
  const scope = uploadKey.value;
  const submission = ++submissionVersion;
  submitting.value = true;
  taskId.value = "";
  acceptedTask.value = null;
  loadedResult.value = { taskId: "", ready: false, failed: false };
  message.value = "";
  try {
    const result = await api.submit(app, attempt.input, attempt.key);
    if (submission === submissionVersion && uploadKey.value === scope) {
      acceptedTask.value = { app, task: result };
      taskId.value = result.task_id;
      pending.value = null;
      outputMode.value = "preview";
      setTab(false);
      usage.refresh();
      wallet.refresh();
    }
  } catch (e) {
    if (submission === submissionVersion && uploadKey.value === scope) {
      message.value = humanError(e);
      if (
        e instanceof ApiError &&
        e.status >= 400 &&
        e.status < 500 &&
        ![408, 429].includes(e.status)
      ) {
        pending.value = null;
        quoteRevision.value++;
      } else message.value += " 可用原幂等键恢复提交。";
    }
  } finally {
    if (submission === submissionVersion) submitting.value = false;
  }
}
</script>
