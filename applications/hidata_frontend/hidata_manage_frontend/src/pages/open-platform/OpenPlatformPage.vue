<template>
  <section class="open-management">
    <header class="page-header">
      <div>
        <p class="eyebrow">HiSpeed</p>
        <h1>HiSpeed 模型接入与发布</h1>
        <p class="page-description">
          配置供应商 URL、Key 和模型名，管理等级并发并发布 HiSpeed
          模型供客户调用。
        </p>
      </div>
      <button type="button" class="ghost-btn" :disabled="busy" @click="load">
        刷新
      </button>
    </header>

    <nav class="op-section-tabs" aria-label="功能分区筛选">
      <button
        v-for="tab in sectionTabs"
        :key="tab.id"
        type="button"
        :class="{ active: activeSection === tab.id }"
        @click="activeSection = tab.id"
      >
        {{ tab.label }}
      </button>
    </nav>

    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>

    <ChatReconciliation v-if="activeSection === 'reconciliation'" />

    <OperationsSettings
      v-if="activeSection === 'all' || activeSection === 'tiers'"
    />

    <MediaConnections
      v-if="activeSection === 'all' || activeSection === 'media'"
      @published="load"
    />

    <SupplierCatalog
      v-if="activeSection === 'all' || activeSection === 'import'"
      @published="load"
    />
    <SupplierRotation
      v-if="activeSection === 'all' || activeSection === 'import'"
      @changed="load"
    />

    <div
      v-if="activeSection === 'all' || activeSection === 'image'"
      class="op-grid-2"
    >
      <form class="op-card" @submit.prevent="saveConnection">
        <div class="op-card-head">
          <div>
            <h2>接入图片供应商</h2>
            <p>支持 OpenAI Images 文生图协议，每次请求生成一张图片。</p>
          </div>
        </div>
        <label class="op-field">
          <span>连接名称</span>
          <input
            v-model.trim="form.label"
            required
            maxlength="100"
            placeholder="例如 图片服务商 A"
          />
        </label>
        <label class="op-field">
          <span>Base URL</span>
          <input
            v-model.trim="form.base_url"
            required
            type="url"
            placeholder="https://provider.example/v1"
          />
        </label>
        <label class="op-field">
          <span>上游模型 ID</span>
          <input
            v-model.trim="form.upstream_model"
            required
            maxlength="200"
            placeholder="填写供应商提供的模型 ID"
          />
        </label>
        <label class="op-field">
          <span>凭据保存方式</span>
          <select v-model="credentialMode">
            <option value="encrypted">输入 API Key，加密保存</option>
            <option value="reference">引用服务端凭据</option>
          </select>
        </label>
        <label v-if="credentialMode === 'encrypted'" class="op-field">
          <span>上游 API Key</span>
          <input
            v-model="form.api_key"
            required
            type="password"
            autocomplete="new-password"
            placeholder="输入供应商 API Key"
          />
          <small>服务端需配置连接加密主密钥。保存后清空输入。</small>
        </label>
        <label v-else class="op-field">
          <span>凭据引用</span>
          <input
            v-model.trim="form.secret_ref"
            required
            placeholder="HIDATA_OPEN_IMAGE_KEY_PROVIDER_A"
          />
          <small>填写 AIEND 已配置的环境变量名称。</small>
        </label>
        <div class="op-actions">
          <button class="primary-btn" :disabled="busy" type="submit">
            保存连接
          </button>
        </div>
      </form>

      <form class="op-card" @submit.prevent="publish">
        <div class="op-card-head">
          <div>
            <h2>发布公开模型</h2>
            <p>
              客户使用公开模型名调用。发布后可创建新版本，并通过版本历史激活或回滚。
            </p>
          </div>
        </div>
        <label class="op-field">
          <span>模型来源</span>
          <select v-model="source">
            <option value="connection">图片供应商连接</option>
            <option value="registered">平台已接入的模型</option>
          </select>
        </label>

        <template v-if="source === 'connection'">
          <label class="op-field">
            <span>供应商连接</span>
            <select v-model="release.connection_id" required>
              <option disabled value="">请选择已保存的连接</option>
              <option
                v-for="c in connectionRows"
                :key="c.id"
                :value="c.id"
                :disabled="c.enabled === false"
              >
                {{ c.label }} · {{ c.upstream_model }}
              </option>
            </select>
          </label>
          <div class="op-actions">
            <button
              class="ghost-btn sm"
              type="button"
              :disabled="busy || !release.connection_id"
              @click="testConnection"
            >
              测试连接
            </button>
            <span class="op-hint"
              >连接检查读取模型目录；客户试跑通过个人控制台提交并按实际报价计费。</span
            >
          </div>
        </template>

        <template v-else>
          <label class="op-field">
            <span>已接入模型与任务类型</span>
            <select v-model="selection" required>
              <option disabled value="">请选择模型和任务类型</option>
              <option
                v-for="item in eligible"
                :key="identity(item)"
                :value="identity(item)"
              >
                {{ item.name }} ·
                {{ taskLabels[item.task_type] || item.task_type }} ·
                {{ item.model_code }}
              </option>
            </select>
          </label>
          <p v-if="eligibleLoading" class="op-hint">正在读取可发布模型…</p>
          <p v-else-if="eligibleError" role="alert" class="notice error">
            {{ eligibleError }}
            <button type="button" class="ghost-btn sm" @click="loadEligible">
              重试
            </button>
          </p>
          <p v-else-if="!eligible.length" class="op-hint">
            当前没有可发布的已接入模型。
          </p>
          <template v-if="chosen">
            <p class="op-hint">
              此模型沿用现有成本规则，HiSpeed 默认售价为成本 ×
              1.5。发布后可单独调整倍率。
            </p>
            <label class="op-field">
              <span>公开参数（JSON）</span>
              <textarea
                rows="5"
                v-model="schemaText"
                spellcheck="false"
                required
              />
            </label>
            <label v-if="needsSpeaker" class="op-field">
              <span>默认音色（speaker）</span>
              <select v-if="voices.length" v-model="speaker" required>
                <option disabled value="">请选择音色</option>
                <option v-for="voice in voices" :key="voice" :value="voice">
                  {{ voice }}
                </option>
              </select>
              <input
                v-else
                v-model.trim="speaker"
                required
                placeholder="填写此模型支持的音色 ID"
              />
            </label>
            <label class="op-field">
              <span>{{
                needsSpeaker ? "其他默认参数（JSON）" : "默认参数（JSON）"
              }}</span>
              <textarea
                rows="3"
                v-model="defaultsText"
                spellcheck="false"
                required
              />
            </label>
          </template>
        </template>

        <div class="op-grid-2">
          <label class="op-field">
            <span>公开模型名</span>
            <input
              v-model.trim="release.public_id"
              required
              pattern="[a-z0-9][a-z0-9._\-]{1,99}"
              placeholder="例如 hidata-studio-v1"
            />
          </label>
          <label class="op-field">
            <span>显示名称</span>
            <input
              v-model.trim="release.display_name"
              required
              maxlength="100"
              placeholder="填写客户看到的模型名称"
            />
          </label>
        </div>

        <label class="op-field">
          <span>说明</span>
          <textarea
            v-model.trim="release.description"
            maxlength="2000"
            rows="2"
            placeholder="简要介绍模型用途与特点"
          />
        </label>

        <div v-if="source === 'connection'" class="op-grid-2">
          <label class="op-field">
            <span>供应商成本（元 / 张）</span>
            <input
              v-model="release.provider_cost_cny"
              required
              type="number"
              min="0.000001"
              step="0.000001"
              placeholder="按供应商合同填写"
            />
            <small
              >默认售价为成本 × 1.5，发布后可单独改倍率；创建任务时锁定。</small
            >
          </label>
          <label class="op-field">
            <span>默认尺寸</span>
            <select v-model="release.size">
              <option>1024x1024</option>
              <option>1024x1536</option>
              <option>1536x1024</option>
            </select>
          </label>
        </div>

        <div class="op-actions">
          <button
            class="primary-btn"
            type="submit"
            :disabled="
              busy || (source === 'registered' && (!chosen || eligibleLoading))
            "
          >
            验证并发布
          </button>
        </div>
      </form>
    </div>

    <section
      v-if="activeSection === 'all' || activeSection === 'models'"
      class="op-card"
    >
      <div class="op-card-head">
        <div>
          <h2>已发布模型</h2>
          <p>管理所有公开模型目录展示、售价倍率、上架状态及发布版本历史。</p>
        </div>
      </div>

      <div class="op-list-toolbar">
        <form
          class="op-search-form"
          @submit.prevent="
            modelOffset = 0;
            load();
          "
        >
          <input
            v-model.trim="modelSearch"
            maxlength="100"
            aria-label="搜索模型"
            placeholder="搜索公开模型名或显示名称…"
          />
          <button class="ghost-btn" :disabled="busy">搜索</button>
        </form>

        <div class="op-pager">
          <span>共 {{ modelTotal }} 个模型</span>
          <button
            type="button"
            class="ghost-btn sm"
            :disabled="busy || modelOffset === 0"
            @click="
              modelOffset -= 50;
              load();
            "
          >
            上一页
          </button>
          <button
            type="button"
            class="ghost-btn sm"
            :disabled="busy || modelOffset + 50 >= modelTotal"
            @click="
              modelOffset += 50;
              load();
            "
          >
            下一页
          </button>
        </div>
      </div>

      <div v-if="rows.length" class="op-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>公开模型名</th>
              <th>显示名称</th>
              <th>任务类型</th>
              <th>状态</th>
              <th>发布时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.public_id">
              <td>
                <code>{{ row.public_id }}</code>
              </td>
              <td>
                <strong>{{ row.display_name }}</strong>
              </td>
              <td>
                <span class="op-badge neutral">{{
                  taskLabels[row.task_type || "text_to_image"] || row.task_type
                }}</span>
              </td>
              <td>
                <span
                  class="op-badge"
                  :class="
                    !row.enabled
                      ? 'disabled'
                      : row.hidden
                        ? 'warning'
                        : 'enabled'
                  "
                >
                  {{
                    row.enabled
                      ? row.hidden
                        ? "已上架 · 隐藏"
                        : "已上架"
                      : "已下架"
                  }}
                </span>
              </td>
              <td>{{ new Date(row.created_at).toLocaleString() }}</td>
              <td>
                <div class="op-row-actions">
                  <ModelOperations :publication="row" @changed="load" />
                  <button
                    type="button"
                    class="ghost-btn sm"
                    :class="{ danger: row.enabled }"
                    :disabled="busy"
                    @click="toggle(row)"
                  >
                    {{ row.enabled ? "下架" : "上架" }}
                  </button>
                  <button
                    type="button"
                    class="ghost-btn sm"
                    :disabled="busy"
                    @click="selectedPublication = row"
                  >
                    版本历史
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!busy" class="op-empty">暂无公开模型。</p>
    </section>

    <PublicationVersions
      v-if="selectedPublication"
      :key="selectedPublication.public_id"
      :publication="selectedPublication"
      @close="selectedPublication = null"
      @changed="load"
    />

    <section
      v-if="activeSection === 'all' || activeSection === 'image'"
      class="op-card"
    >
      <div class="op-card-head">
        <div>
          <h2>图片供应商连接</h2>
          <p>查看已保存的 OpenAI Images 供应商连接状态并控制新任务提交。</p>
        </div>
      </div>

      <div v-if="connectionRows.length" class="op-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>名称</th>
              <th>地址</th>
              <th>上游模型</th>
              <th>协议</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="c in connectionRows" :key="c.id">
              <td>
                <strong>{{ c.label }}</strong>
              </td>
              <td>
                <code>{{ c.base_url }}</code>
              </td>
              <td>
                <code>{{ c.upstream_model }}</code>
              </td>
              <td>{{ c.protocol }}</td>
              <td>
                <span
                  class="op-badge"
                  :class="c.enabled === false ? 'disabled' : 'enabled'"
                  >{{ c.enabled === false ? "已停用" : "已启用" }}</span
                >
              </td>
              <td>
                <button
                  type="button"
                  class="ghost-btn sm"
                  :disabled="busy"
                  @click="toggleConnection(c)"
                >
                  {{ c.enabled === false ? "测试并启用" : "停用新提交" }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!busy" class="op-empty">暂无供应商连接。</p>
    </section>
  </section>
</template>

<script setup lang="ts">
import "./open-platform.css";
import MediaConnections from "./MediaConnections.vue";
import SupplierCatalog from "./SupplierCatalog.vue";
import SupplierRotation from "./SupplierRotation.vue";
import PublicationVersions from "./PublicationVersions.vue";
import OperationsSettings from "./OperationsSettings.vue";
import ChatReconciliation from "./ChatReconciliation.vue";
import ModelOperations from "./ModelOperations.vue";
import { computed, onMounted, reactive, ref, watch } from "vue";
import {
  call,
  type ImageConnection,
  type Publication,
  type EligibleModel,
} from "./api";

const activeSection = ref("all");
const sectionTabs = [
  { id: "all", label: "全部配置" },
  { id: "reconciliation", label: "聊天异常核账" },
  { id: "tiers", label: "等级与并发" },
  { id: "models", label: "已发布模型" },
  { id: "import", label: "批量导入" },
  { id: "media", label: "音视频服务商" },
  { id: "image", label: "图片连接与发布" },
];

const busy = ref(false),
  error = ref(""),
  message = ref("");
const connectionRows = ref<ImageConnection[]>([]),
  rows = ref<Publication[]>([]);
const selectedPublication = ref<Publication | null>(null);
const source = ref("connection"),
  selection = ref("");
const eligible = ref<EligibleModel[]>([]),
  eligibleLoading = ref(false),
  eligibleError = ref("");
const identity = (item: EligibleModel) =>
  JSON.stringify([item.model_code, item.task_type]);
const chosen = computed(() =>
  eligible.value.find((item) => identity(item) === selection.value),
);
const needsSpeaker = computed(() => Boolean(chosen.value?.parameters.speaker));
const voices = computed(() =>
  (chosen.value?.parameters.speaker?.enum || []).filter(
    (item): item is string => typeof item === "string",
  ),
);
const schemaText = ref("{}"),
  defaultsText = ref("{}"),
  speaker = ref("");
const taskLabels: Record<string, string> = {
  text_to_image: "文生图",
  image_to_image: "图生图",
  text_to_audio: "文本转音频",
  text_to_video: "文生视频",
  image_to_video: "图生视频",
};
watch(chosen, (model) => {
  const defaults = { ...model?.defaults };
  speaker.value = typeof defaults.speaker === "string" ? defaults.speaker : "";
  if (needsSpeaker.value) delete defaults.speaker;
  schemaText.value = JSON.stringify(model?.parameters || {}, null, 2);
  defaultsText.value = JSON.stringify(defaults, null, 2);
});
async function loadEligible() {
  if (eligibleLoading.value) return;
  eligibleLoading.value = true;
  eligibleError.value = "";
  try {
    eligible.value = (
      await call<{ items: EligibleModel[] }>("/eligible-models")
    ).items;
  } catch (e) {
    eligible.value = [];
    eligibleError.value = e instanceof Error ? e.message : "无法读取已接入模型";
  } finally {
    eligibleLoading.value = false;
  }
}
watch(source, (mode) => {
  error.value = "";
  message.value = "";
  if (mode === "registered") void loadEligible();
});
const credentialMode = ref("encrypted");
const form = reactive({
  label: "",
  base_url: "",
  upstream_model: "",
  api_key: "",
  secret_ref: "",
});
const release = reactive({
  connection_id: "",
  public_id: "",
  display_name: "",
  description: "",
  provider_cost_cny: "",
  size: "1024x1024",
});
const modelSearch = ref(""),
  modelOffset = ref(0),
  modelTotal = ref(0);
async function refresh() {
  const [connections, models] = await Promise.all([
    call<{ items: ImageConnection[] }>("/connections"),
    call<{ items: Publication[]; total: number }>(
      `/models?q=${encodeURIComponent(modelSearch.value)}&offset=${modelOffset.value}&limit=50`,
    ),
  ]);
  connectionRows.value = connections.items;
  rows.value = models.items;
  modelTotal.value = models.total;
}
async function perform(operation: () => Promise<void>) {
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    await operation();
  } catch (e) {
    error.value = e instanceof Error ? e.message : "操作失败";
  } finally {
    busy.value = false;
  }
}
function load() {
  return perform(async () => {
    await refresh();
    if (source.value === "registered") await loadEligible();
  });
}
function toggleConnection(row: ImageConnection) {
  return perform(async () => {
    const enabled = row.enabled === false;
    await call(
      `/connections/${encodeURIComponent(row.id)}`,
      { enabled },
      "PATCH",
    );
    message.value = enabled
      ? "连接测试通过，已启用。"
      : "连接已停用新提交；已受理任务继续使用原连接。";
    await refresh();
  });
}
function saveConnection() {
  return perform(async () => {
    const c = await call<ImageConnection>("/connections", {
      label: form.label,
      base_url: form.base_url,
      upstream_model: form.upstream_model,
      ...(credentialMode.value === "encrypted"
        ? { api_key: form.api_key }
        : { secret_ref: form.secret_ref }),
    });
    form.api_key = "";
    release.connection_id = c.id;
    await refresh();
    message.value = "连接已保存，可以测试并发布模型。";
  });
}
function testConnection() {
  return perform(async () => {
    await call(
      `/connections/${encodeURIComponent(release.connection_id)}/test`,
      {},
    );
    message.value = "连接验证通过，上游模型可访问。";
  });
}
function parseObject(value: string, label: string): Record<string, unknown> {
  try {
    const parsed = JSON.parse(value);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed))
      return parsed;
  } catch {}
  throw new Error(label + "须填写有效的 JSON 对象。");
}
function publish() {
  return perform(async () => {
    const fields = {
      public_id: release.public_id,
      display_name: release.display_name,
      description: release.description,
    };
    if (source.value === "registered") {
      const model = chosen.value;
      if (!model) throw new Error("请选择已接入模型。");
      const parameters = parseObject(schemaText.value, "公开参数"),
        defaults = parseObject(defaultsText.value, "默认参数");
      if (needsSpeaker.value) {
        if (!speaker.value.trim() || !parameters.speaker)
          throw new Error("请保留 speaker 参数，并填写支持的默认音色。");
        defaults.speaker = speaker.value.trim();
      }
      await call("/models", {
        ...fields,
        model_code: model.model_code,
        task_type: model.task_type,
        parameters,
        defaults,
      });
    } else {
      await call("/models", {
        ...fields,
        connection_id: release.connection_id,
        provider_cost_cny: release.provider_cost_cny,
        defaults: { size: release.size },
        parameters: { size: { type: "string", enum: [release.size] } },
      });
    }
    await refresh();
    message.value =
      "模型已发布。客户可在 HiSpeed 选择模型并创建 HiSpeed API Key。";
  });
}
function toggle(row: Publication) {
  return perform(async () => {
    await call(
      `/models/${encodeURIComponent(row.public_id)}`,
      { enabled: !row.enabled },
      "PATCH",
    );
    await refresh();
    message.value = row.enabled ? "已停用此模型的新提交。" : "模型已启用。";
  });
}
onMounted(load);
</script>
