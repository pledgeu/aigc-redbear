<template>
  <section class="op-card">
    <div class="op-card-head">
      <div>
        <h2>接入音频、视频服务商</h2>
        <p>
          支持 异步媒体协议与 Token6688 音乐协议。填写供应商 API 地址、Key
          和模型路径，再发布 HiSpeed
          公开模型名。连接版本保存后固定，换凭据或模型时创建新连接。
        </p>
      </div>
      <button
        type="button"
        class="ghost-btn sm"
        :disabled="busy"
        @click="perform(load)"
      >
        刷新音视频连接
      </button>
    </div>

    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>

    <details v-if="probeResult" class="op-import-result">
      <summary>上游输入定义（点击展开）</summary>
      <pre>{{ JSON.stringify(probeResult, null, 2) }}</pre>
    </details>

    <div class="op-grid-2">
      <form class="op-subcard" @submit.prevent="save">
        <h3 class="op-subhead">1. 保存服务商连接</h3>
        <label class="op-field">
          <span>连接名称</span>
          <input
            v-model.trim="connection.label"
            maxlength="100"
            required
            placeholder="例如 视频线路"
          />
        </label>
        <div class="op-grid-2">
          <label class="op-field">
            <span>供应商协议</span>
            <select v-model="connection.protocol">
              <option value="wavespeed_v3">异步媒体 v3</option>
              <option value="token6688_v1">Token6688 音乐</option>
            </select>
          </label>
          <label class="op-field">
            <span>任务类型</span>
            <select v-model="connection.task_type">
              <option value="text_to_audio">文本转音频</option>
              <option
                v-if="connection.protocol === 'wavespeed_v3'"
                value="text_to_video"
              >
                文生视频
              </option>
              <option
                v-if="connection.protocol === 'wavespeed_v3'"
                value="image_to_video"
              >
                图生视频（单张首帧）
              </option>
            </select>
          </label>
        </div>
        <label class="op-field">
          <span>供应商 API Base URL</span>
          <input
            v-model.trim="connection.base_url"
            type="url"
            :placeholder="
              connection.protocol === 'token6688_v1'
                ? 'https://provider.example'
                : 'https://media.example.com/api/v3'
            "
            required
          />
          <small v-if="connection.protocol === 'token6688_v1'"
            >填写供应商站点根地址，路径由 Token6688 协议适配器处理。</small
          >
        </label>
        <label class="op-field">
          <span>上游模型路径</span>
          <input
            v-model.trim="connection.upstream_model"
            :placeholder="
              connection.protocol === 'token6688_v1'
                ? 'sn-music'
                : '例如 vendor/model-name'
            "
            required
          />
        </label>
        <label v-if="connection.protocol === 'token6688_v1'" class="op-field">
          <span>渠道 ID（可选）</span>
          <input
            v-model.trim="laneId"
            maxlength="160"
            pattern="[A-Za-z0-9][A-Za-z0-9_.@:\-]{0,159}"
            placeholder="例如 music@APM:default"
          />
          <small>使用供应商目录提供的音乐渠道 ID，留空时由供应商选择。</small>
        </label>
        <div
          :class="
            connection.task_type === 'image_to_video'
              ? 'op-grid-2'
              : 'op-form-stack'
          "
        >
          <label class="op-field">
            <span>提示词字段</span>
            <input v-model.trim="connection.prompt_field" required />
            <small>语音通常用 text，视频通常用 prompt。</small>
          </label>
          <label
            v-if="connection.task_type === 'image_to_video'"
            class="op-field"
          >
            <span>首帧 URL 字段</span>
            <input v-model.trim="connection.image_field" required />
          </label>
        </div>
        <label class="op-field">
          <span>参数字段映射（JSON）</span>
          <textarea v-model="mapping" rows="3" required spellcheck="false" />
          <small
            >左侧为 HiSpeed 参数，右侧为上游字段。例如 {"speaker":"voice_id"} 或
            {"duration":"duration"}。</small
          >
        </label>
        <div class="op-grid-2">
          <label class="op-field">
            <span>凭据方式</span>
            <select v-model="credentialMode">
              <option value="encrypted">输入 Key，加密保存</option>
              <option value="reference">AIEND 环境变量引用</option>
            </select>
          </label>
          <label v-if="credentialMode === 'encrypted'" class="op-field">
            <span>上游 API Key</span>
            <input
              v-model="apiKey"
              type="password"
              autocomplete="new-password"
              required
              placeholder="输入密钥"
            />
          </label>
          <label v-else class="op-field">
            <span>凭据引用</span>
            <input
              v-model.trim="secretRef"
              placeholder="HIDATA_OPEN_MEDIA_KEY_PROVIDER_A"
              required
            />
          </label>
        </div>
        <div class="op-actions">
          <button class="primary-btn" :disabled="busy">保存音视频连接</button>
        </div>
      </form>

      <form class="op-subcard" @submit.prevent="publish">
        <h3 class="op-subhead">2. 检查并发布模型</h3>
        <label class="op-field">
          <span>音视频连接</span>
          <select v-model="selected" required>
            <option value="" disabled>选择已保存连接</option>
            <option
              v-for="row in manualConnections"
              :key="row.id"
              :value="row.id"
            >
              {{ row.label }} · {{ labels[row.task_type]
              }}{{ row.enabled ? "" : "（已停用）" }}
            </option>
          </select>
        </label>
        <div class="op-actions">
          <button
            class="ghost-btn sm"
            type="button"
            :disabled="busy || !current?.enabled"
            @click="probe"
          >
            测试音视频连接（不生成）
          </button>
          <span class="op-hint">仅读取目录与核对任务类型，不产生扣费</span>
        </div>
        <div class="op-grid-2">
          <label class="op-field">
            <span>公开模型名</span>
            <input
              v-model.trim="release.public_id"
              pattern="[a-z0-9][a-z0-9._\-]{1,99}"
              placeholder="hispeed-audio-v1"
              required
            />
          </label>
          <label class="op-field">
            <span>显示名称</span>
            <input
              v-model.trim="release.display_name"
              maxlength="100"
              required
              placeholder="填写客户看到的名称"
            />
          </label>
        </div>
        <label class="op-field">
          <span>单次成本（人民币元 / 任务）</span>
          <input
            v-model="release.provider_cost_cny"
            type="number"
            min="0.000001"
            step="0.000001"
            required
            placeholder="例如 0.35"
          />
          <small
            >按一次任务固定计费。若上游价格因时长、清晰度变化，应发布限制对应参数的不同模型版本。</small
          >
        </label>
        <label class="op-field">
          <span>公开参数定义（JSON）</span>
          <textarea v-model="parameters" rows="4" required spellcheck="false" />
        </label>
        <label class="op-field">
          <span>默认参数（JSON）</span>
          <textarea v-model="defaults" rows="3" required spellcheck="false" />
          <small>
            <template v-if="current?.protocol === 'token6688_v1'"
              >音乐默认使用纯音乐模式与目标时长 10 秒。</template
            >
            <template v-else
              >语音模型使用 speaker 时须配置可用默认音色。</template
            >
            公开参数均须在连接映射中声明，未适配的参数不能透传。
          </small>
        </label>
        <div class="op-actions">
          <button class="primary-btn" :disabled="busy || !current?.enabled">
            发布音视频模型
          </button>
        </div>
      </form>
    </div>

    <div v-if="connections.length" class="op-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>连接</th>
            <th>类型</th>
            <th>协议</th>
            <th>上游模型</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in connections" :key="row.id">
            <td>
              <strong>{{ row.label }}</strong>
            </td>
            <td>{{ labels[row.task_type] || row.task_type }}</td>
            <td>
              {{
                row.protocol === "token6688_v1"
                  ? "Token6688 音乐"
                  : row.protocol === "token6688_runtime_v1"
                    ? "供应商统一运行时"
                    : "异步媒体 v3"
              }}
            </td>
            <td>
              <code>{{ row.upstream_model }}</code>
            </td>
            <td>
              <span
                class="op-badge"
                :class="row.enabled ? 'enabled' : 'disabled'"
                >{{ row.enabled ? "已启用" : "已停用" }}</span
              >
            </td>
            <td>
              <button
                type="button"
                class="ghost-btn sm"
                :disabled="busy"
                @click="toggle(row)"
              >
                {{ row.enabled ? "停用新提交" : "启用连接" }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="op-empty">暂无音视频连接。</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { call } from "./api";
import {
  connectionPreset,
  publicationPreset,
  type MediaProtocol,
} from "./media-presets";
interface MediaConnection {
  id: string;
  label: string;
  task_type: string;
  upstream_model: string;
  enabled: boolean;
  protocol?: MediaProtocol | "token6688_runtime_v1";
  lane_id?: string;
  parameter_map?: Record<string, string>;
}
const probeResult = ref<Record<string, unknown> | null>(null);
const emit = defineEmits<{ published: [] }>();
const connections = ref<MediaConnection[]>([]),
  selected = ref(""),
  busy = ref(false),
  error = ref(""),
  message = ref("");
const current = computed(() =>
  connections.value.find((row) => row.id === selected.value),
);
const manualConnections = computed(() =>
  connections.value.filter((row) => row.protocol !== "token6688_runtime_v1"),
);
const labels: Record<string, string> = {
  text_to_audio: "音频",
  text_to_video: "文生视频",
  image_to_video: "图生视频",
  text_to_image: "图片",
  image_to_image: "图片编辑",
  text_to_text: "文本 / 结构化",
  video_to_video: "视频处理",
};
const connection = reactive({
  label: "",
  protocol: "wavespeed_v3" as MediaProtocol,
  task_type: "text_to_audio",
  base_url: "",
  upstream_model: "",
  prompt_field: "text",
  image_field: "image",
});
const mapping = ref('{"speaker":"voice_id"}'),
  laneId = ref(""),
  credentialMode = ref("encrypted"),
  apiKey = ref(""),
  secretRef = ref("");
const release = reactive({
  public_id: "",
  display_name: "",
  provider_cost_cny: "",
});
const parameters = ref('{"speaker":{"type":"string"}}'),
  defaults = ref("{}");
function object(text: string) {
  const value: unknown = JSON.parse(text);
  if (!value || typeof value !== "object" || Array.isArray(value))
    throw new Error("请填写 JSON 对象");
  return value;
}
async function load() {
  connections.value = (
    await call<{ items: MediaConnection[] }>("/media-connections")
  ).items;
}
async function perform(action: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    await action();
  } catch (e) {
    error.value = e instanceof Error ? e.message : "音视频配置操作失败";
  } finally {
    busy.value = false;
  }
}
function save() {
  return perform(async () => {
    try {
      const row = await call<MediaConnection>("/media-connections", {
        ...connection,
        parameter_map: object(mapping.value),
        ...(connection.protocol === "token6688_v1"
          ? { lane_id: laneId.value }
          : {}),
        ...(credentialMode.value === "encrypted"
          ? { api_key: apiKey.value }
          : { secret_ref: secretRef.value }),
      });
      selected.value = row.id;
      await load();
      message.value = "音视频连接已保存，请检查后发布。";
    } finally {
      apiKey.value = "";
    }
  });
}
function probe() {
  return perform(async () => {
    probeResult.value = await call<Record<string, unknown>>(
      `/media-connections/${encodeURIComponent(selected.value)}/test`,
      {},
    );
    message.value = "音视频连接检查通过，未发起生成。";
  });
}
function publish() {
  return perform(async () => {
    if (!current.value?.enabled) throw new Error("请选择启用的音视频连接");
    await call("/models", {
      ...release,
      media_connection_id: current.value.id,
      task_type: current.value.task_type,
      parameters: object(parameters.value),
      defaults: object(defaults.value),
    });
    message.value =
      "音视频模型已发布，客户可通过 HiSpeed Key、URL、公开模型名调用。";
    emit("published");
  });
}
function toggle(row: MediaConnection) {
  return perform(async () => {
    await call(
      `/media-connections/${encodeURIComponent(row.id)}`,
      { enabled: !row.enabled },
      "PATCH",
    );
    await load();
    message.value = "连接状态已更新，已受理任务仍沿原连接继续查询。";
  });
}
watch(
  () => [connection.protocol, connection.task_type],
  (_, previous) => {
    if (previous && previous[0] !== connection.protocol)
      connection.base_url = "";
    if (connection.protocol === "token6688_v1") {
      connection.task_type = "text_to_audio";
      if (!["sn-music", "music"].includes(connection.upstream_model))
        connection.upstream_model = "sn-music";
    }
    const preset = connectionPreset(connection.protocol, connection.task_type);
    connection.prompt_field = preset.prompt_field;
    mapping.value = JSON.stringify(preset.parameter_map);
    if (connection.protocol !== "token6688_v1") laneId.value = "";
  },
);
watch(
  () => current.value?.id,
  () => {
    const row = current.value;
    probeResult.value = null;
    const preset = publicationPreset(
      row && row.protocol !== "token6688_runtime_v1"
        ? {
            protocol: row.protocol,
            task_type: row.task_type,
            parameter_map: row.parameter_map,
          }
        : undefined,
    );
    parameters.value = JSON.stringify(preset.parameters);
    defaults.value = JSON.stringify(preset.defaults);
  },
);
onMounted(() => perform(load));
</script>
