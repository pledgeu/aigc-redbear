<template>
  <section class="op-card">
    <header class="op-card-head">
      <div>
        <h2>{{ publication.public_id }} 的版本历史</h2>
        <p>
          当前启用版本 v{{
            activeVersion
          }}。切换后新任务使用新配置，已受理任务继续原执行与结算。
        </p>
      </div>
      <div class="op-actions">
        <button
          type="button"
          class="ghost-btn sm"
          :disabled="busy"
          @click="load"
        >
          刷新版本
        </button>
        <button type="button" class="ghost-btn sm" @click="$emit('close')">
          关闭
        </button>
      </div>
    </header>

    <p v-if="error" role="alert" class="notice error">{{ error }}</p>
    <p v-if="message" role="status" class="notice">{{ message }}</p>
    <p v-if="loading" class="op-empty">正在读取版本…</p>

    <div v-else-if="rows.length" class="op-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>版本</th>
            <th>名称与来源</th>
            <th>发布时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="version in rows" :key="version.version">
            <td>
              <span
                class="op-badge"
                :class="version.version === activeVersion ? 'enabled' : 'neutral'"
              >
                v{{ version.version
                }}{{ version.version === activeVersion ? " · 当前" : "" }}
              </span>
            </td>
            <td>
              <strong>{{ version.display_name }}</strong>
              <div><code>{{ version.model_code }}</code></div>
            </td>
            <td>{{ new Date(version.created_at).toLocaleString() }}</td>
            <td>
              <div class="op-row-actions">
                <button
                  type="button"
                  class="ghost-btn sm"
                  :disabled="busy"
                  @click="edit(version)"
                >
                  以此版本编辑
                </button>
                <button
                  type="button"
                  class="ghost-btn sm"
                  :disabled="busy || version.version === activeVersion"
                  @click="activate(version)"
                >
                  激活此版本
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <form v-if="rows.length" class="op-form-stack" @submit.prevent="publish">
      <div class="op-divider"></div>
      <h3 class="op-subhead">发布新版本</h3>
      <p class="op-hint">
        配置包含模型来源、参数、默认值、input_schema
        和成本规则。所有模型默认按成本 × 1.5；retail_multiplier 可单独设置售价倍率，null 表示恢复默认。
      </p>
      <label class="op-field">
        <span>版本配置（JSON）</span>
        <textarea
          v-model="definition"
          rows="14"
          spellcheck="false"
          required
        />
      </label>
      <label class="op-checkbox">
        <input v-model="activateOnPublish" type="checkbox" />
        <span>发布后立即激活</span>
      </label>
      <div class="op-actions">
        <button
          class="primary-btn"
          :disabled="busy || !definition"
          type="submit"
        >
          验证并发布新版本
        </button>
      </div>
    </form>
  </section>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { call, type Publication, type PublicationVersion } from "./api";

const props = defineProps<{ publication: Publication }>();
const emit = defineEmits<{ close: []; changed: [] }>();
const rows = ref<PublicationVersion[]>([]);
const activeVersion = ref(props.publication.active_version || 1);
const loading = ref(false),
  busy = ref(false),
  error = ref(""),
  message = ref("");
const definition = ref(""),
  activateOnPublish = ref(true);
const base = () => "/models/" + encodeURIComponent(props.publication.public_id);

function edit(version: PublicationVersion) {
  const source = version.media_connection_id
    ? { media_connection_id: version.media_connection_id }
    : version.connection_id
      ? { connection_id: version.connection_id }
      : { model_code: version.model_code };
  const pricing =
    version.connection_id || version.media_connection_id
      ? version.provider_pricing_rule
        ? { provider_pricing_rule: version.provider_pricing_rule }
        : { provider_cost_cny: "" }
      : {};
  definition.value = JSON.stringify(
    {
      ...source,
      ...pricing,
      display_name: version.display_name,
      description: version.description,
      task_type: version.task_type,
      parameters: version.parameters,
      defaults: version.defaults,
      input_schema: version.input_schema,
      retail_multiplier: version.retail_multiplier ?? null,
    },
    null,
    2,
  );
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    const result = await call<{
      active_version: number;
      items: PublicationVersion[];
    }>(base() + "/versions");
    rows.value = result.items;
    activeVersion.value = result.active_version;
    if (!definition.value) {
      const active = result.items.find(
        (row) => row.version === result.active_version,
      );
      if (active) edit(active);
    }
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : "版本加载失败";
  } finally {
    loading.value = false;
  }
}

async function publish() {
  error.value = "";
  message.value = "";
  let body: Record<string, unknown>;
  try {
    const parsed = JSON.parse(definition.value);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
      throw new Error();
    body = parsed;
  } catch {
    error.value = "请填写有效的版本配置 JSON 对象。";
    return;
  }
  busy.value = true;
  try {
    const result = await call<{ version: PublicationVersion }>(
      base() + "/versions",
      {
        ...body,
        expected_version: activeVersion.value,
        activate: activateOnPublish.value,
      },
    );
    message.value = `版本 ${result.version.version} 已发布${activateOnPublish.value ? "并激活" : ""}。`;
    await load();
    emit("changed");
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : "版本发布失败";
  } finally {
    busy.value = false;
  }
}

async function activate(version: PublicationVersion) {
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    await call(base() + `/versions/${version.version}/activate`, {
      expected_version: activeVersion.value,
    });
    message.value = `已激活版本 ${version.version}。`;
    await load();
    emit("changed");
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : "版本激活失败";
  } finally {
    busy.value = false;
  }
}

watch(
  () => props.publication.public_id,
  () => {
    definition.value = "";
    rows.value = [];
    message.value = "";
    void load();
  },
  { immediate: true },
);
</script>
