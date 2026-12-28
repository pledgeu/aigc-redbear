<template>
  <div class="dev-heading">
    <div>
      <h1>仪表板</h1>
    </div>
    <div class="dev-heading-actions">
      <div class="dev-intent-select">
        <span>我想要</span>
        <details class="dev-menu dev-intent-menu">
          <summary class="dev-action dev-intent-trigger" aria-label="使用方式">
            <span>{{
              preferences.intent === "api"
                ? "使用 API 构建应用"
                : "使用 AI 创作"
            }}</span>
            <ArrowDown />
          </summary>
          <div class="dev-dropdown-panel dev-dropdown-right dev-intent-panel">
            <button
              type="button"
              class="dev-workspace-option"
              :class="{ active: preferences.intent === 'create' }"
              @click="chooseIntent('create', $event)"
            >
              <span>使用 AI 创作</span>
              <Check v-if="preferences.intent === 'create'" />
            </button>
            <button
              type="button"
              class="dev-workspace-option"
              :class="{ active: preferences.intent === 'api' }"
              @click="chooseIntent('api', $event)"
            >
              <span>使用 API 构建应用</span>
              <Check v-if="preferences.intent === 'api'" />
            </button>
          </div>
        </details>
      </div>
      <button
        type="button"
        class="dev-action"
        :aria-expanded="!preferences.quickHidden"
        aria-controls="developer-quickstart"
        @click="preferences.quickHidden = !preferences.quickHidden"
      >
        {{ preferences.quickHidden ? "显示快速开始" : "隐藏快速开始" }}
      </button>
    </div>
  </div>

  <!-- 1. 3-Column Bento Card (Showcase | Quick Start | Explore Models) -->
  <div
    v-show="!preferences.quickHidden"
    id="developer-quickstart"
    class="dev-dashboard"
  >
    <section class="dev-card dev-feature" aria-label="创作灵感">
      <img :src="artwork[slide]!.image" alt="" class="dev-poster" />
      <div class="dev-feature-copy">
        <span class="dev-eyebrow-pill">新模型</span>
        <h2>{{ artwork[slide]!.title }}</h2>
        <p>{{ artwork[slide]!.prompt }}</p>
      </div>
      <div class="dev-feature-footer">
        <div class="dev-thumbs" role="group" aria-label="切换精选灵感">
          <button
            v-for="(item, i) in artwork"
            :key="item.title"
            type="button"
            :aria-label="item.title"
            :title="item.title"
            :aria-pressed="slide === i"
            @click="slide = i"
          >
            <img :src="item.image" alt="" />
          </button>
        </div>
        <RouterLink
          v-if="imageModel"
          :to="
            go(
              'developer-model',
              { modelId: imageModel.id },
              { example: String(slide) },
            )
          "
          class="dev-feature-cta-link"
          >试用模型 <Right
        /></RouterLink>
        <RouterLink
          v-else
          :to="go('developer-models')"
          class="dev-feature-cta-link"
          >探索模型 <Right
        /></RouterLink>
      </div>
    </section>

    <section class="dev-card dev-quick">
      <div class="dev-panel-heading compact">
        <h2>
          {{ preferences.intent === "api" ? "使用 API 创建内容" : "快速开始" }}
        </h2>
      </div>
      <p class="dev-panel-description">
        {{
          preferences.intent === "api"
            ? "获取密钥，选择模型，在自己的应用中快速接入多模态能力。"
            : "快速访问基本功能和资源。"
        }}
      </p>
      <div class="dev-quick-list">
        <RouterLink
          v-for="(item, index) in quickLinks"
          :key="item.title"
          :to="item.to"
          class="dev-quick-row"
        >
          <span class="dev-step">{{ String(index + 1).padStart(2, "0") }}</span>
          <strong>{{ item.title }}</strong>
          <span
            v-if="item.badge"
            class="dev-quick-badge"
            :data-tone="item.badgeTone || 'lime'"
            >{{ item.badge }}</span
          >
          <span class="dev-quick-action">{{ item.action }} <ArrowRight /></span>
        </RouterLink>
      </div>
    </section>

    <section class="dev-card dev-published">
      <div class="dev-panel-heading compact">
        <h2>探索模型</h2>
      </div>
      <p class="dev-panel-description">浏览最新的图像、视频和音频生成工具。</p>
      <p v-if="catalog.loading.value" class="dev-empty">正在读取模型…</p>
      <p v-else-if="catalog.error.value" class="dev-error">
        {{ catalog.error.value }}
        <button type="button" @click="catalog.refresh">重试</button>
      </p>
      <p v-else-if="!models.length" class="dev-empty">
        当前账号暂无可调用模型。
      </p>
      <div v-else class="dev-published-list">
        <ModelLink
          v-for="(model, idx) in models.slice(0, 5)"
          :key="model.id"
          class="dev-model-row"
          :model="model"
        >
          <span class="dev-mini-thumb" :data-modality="model.modality">
            <img
              v-if="model.modality !== 'audio'"
              :src="artwork[idx % artwork.length]!.image"
              alt=""
            />
            <component v-else :is="mediaIcon(model.modality)" />
          </span>
          <span class="dev-model-row-text">
            <strong>{{ model.name }}</strong>
            <small>{{ slugTask[model.task_type] || model.task_type }}</small>
          </span>
        </ModelLink>
      </div>
      <RouterLink class="dev-view-all" :to="go('developer-models')">
        <span class="dev-view-all-icon"><Grid /></span>
        <span>查看所有模型</span>
        <Right />
      </RouterLink>
    </section>
  </div>

  <!-- 2. 3-Column Stat Cards -->
  <div class="dev-stats dev-gap">
    <section class="dev-card dev-stat">
      <div class="dev-stat-head">
        <span>当前积分余额</span>
      </div>
      <strong>{{ points(wallet.data.value?.balance) }}</strong>
      <p v-if="wallet.error.value" class="dev-error">
        {{ wallet.error.value }}
        <button type="button" @click="wallet.refresh">重试</button>
      </p>
      <div class="dev-actions">
        <RouterLink class="dev-action primary sm" to="/payment?tab=recharge"
          >管理积分</RouterLink
        >
        <RouterLink class="dev-action sm" :to="go('developer-billing')"
          >账单</RouterLink
        >
      </div>
    </section>

    <section class="dev-card dev-stat">
      <div class="dev-stat-head">
        <span>近 30 天请求数</span>
      </div>
      <strong>{{ points(usage.data.value?.request_count) }}</strong>
      <p v-if="usage.error.value" class="dev-error">
        {{ usage.error.value }}
        <button type="button" @click="usage.refresh">重试</button>
      </p>
      <div class="dev-actions">
        <RouterLink class="dev-action sm" :to="go('developer-history')"
          >查看历史</RouterLink
        >
      </div>
    </section>

    <section class="dev-card dev-stat">
      <div class="dev-stat-head">
        <span>最近 30 天最常用模型</span>
      </div>
      <strong class="dev-stat-name">
        <RouterLink
          v-if="topModel"
          :to="
            models.some((model) => model.id === topModel)
              ? go('developer-model', { modelId: topModel })
              : go('developer-history', {}, { model: topModel })
          "
          >{{ topModel }}</RouterLink
        >
        <template v-else>—</template>
      </strong>
      <small>{{
        usage.data.value?.top_models[0]
          ? `${usage.data.value.top_models[0].request_count} 次请求 · 共用了 ${usage.data.value.top_models.length} 个模型`
          : "暂无调用记录"
      }}</small>
      <div class="dev-actions">
        <RouterLink class="dev-action sm" :to="go('developer-billing')"
          >查看用量</RouterLink
        >
      </div>
    </section>
  </div>

  <!-- 3. 4-Column Compact Models & Favorites Grid -->
  <section class="dev-gap-lg" aria-label="模型与收藏">
    <div class="dev-tabs-bar">
      <div class="dev-tabs flush" role="group" aria-label="模型列表">
        <button
          type="button"
          :aria-pressed="tab === 'models'"
          :class="{ selected: tab === 'models' }"
          @click="tab = 'models'"
        >
          最新模型
        </button>
        <button
          type="button"
          :aria-pressed="tab === 'favorites'"
          :class="{ selected: tab === 'favorites' }"
          @click="tab = 'favorites'"
        >
          收藏<template v-if="favoriteModels.length">
            ({{ favoriteModels.length }})</template
          >
        </button>
      </div>
      <RouterLink class="dev-action sm" :to="go('developer-models')"
        >查看所有模型</RouterLink
      >
    </div>
    <p v-if="catalog.loading.value" class="dev-empty">正在加载模型…</p>
    <p v-else-if="catalog.error.value" class="dev-alert">
      {{ catalog.error.value }}
      <button type="button" @click="catalog.refresh">重试</button>
    </p>
    <ModelTiles v-else-if="listedModels.length" :items="listedModels" compact />
    <p v-else class="dev-empty">
      {{
        tab === "favorites"
          ? "暂无收藏。在模型卡片点击星标即可将常用模型固定在此处。"
          : "当前账号暂无可调用模型。"
      }}
    </p>
  </section>

  <!-- 4. Recent Requests Table (HiSpeed Dashboard "请求" Section) -->
  <section class="dev-gap-lg" aria-label="请求历史">
    <div class="dev-section-bar">
      <h2>请求</h2>
      <div class="dev-request-controls">
        <label class="dev-switch-label">
          <span>仅显示 API 请求</span>
          <button
            type="button"
            role="switch"
            class="dev-switch"
            :aria-checked="showApiOnly"
            :data-checked="showApiOnly"
            @click="showApiOnly = !showApiOnly"
          >
            <span></span>
          </button>
        </label>
        <select v-model="reqModel" aria-label="按模型筛选请求">
          <option value="">所有模型</option>
          <option v-for="m in models" :key="m.id" :value="m.id">
            {{ m.name }}
          </option>
        </select>
        <select v-model="reqStatus" aria-label="按状态筛选请求">
          <option value="">All</option>
          <option v-for="(label, code) in statuses" :key="code" :value="code">
            {{ label }}
          </option>
        </select>
      </div>
    </div>

    <div class="dev-card dev-panel flush-table">
      <div class="dev-amber-notice">
        <span aria-hidden="true">ⓘ</span>
        <span
          >输出媒体文件支持在线预览与下载；预测历史与积分结算记录按当前工作空间应用独立保存。</span
        >
      </div>

      <p v-if="!active" class="dev-empty padded">
        选择或
        <RouterLink :to="go('developer-keys')">创建应用</RouterLink>
        后查看请求记录。
      </p>
      <p v-else-if="recentLoading" class="dev-empty padded">
        正在读取请求记录…
      </p>
      <p v-else-if="recentError" class="dev-alert">
        {{ recentError }}
        <button type="button" @click="refreshRecent">重试</button>
      </p>
      <div v-else-if="displayedRequests.length" class="dev-scroll">
        <table class="dev-table">
          <thead>
            <tr>
              <th>输出</th>
              <th>ID</th>
              <th>模型</th>
              <th>状态</th>
              <th>创建时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in displayedRequests" :key="item.task_id">
              <td>
                <RouterLink
                  class="dev-req-thumb"
                  :to="go('developer-history', { taskId: item.task_id })"
                >
                  <img
                    v-if="item.outputs?.[0]?.type === 'image'"
                    :src="item.outputs[0].url"
                    alt=""
                  />
                  <span v-else-if="item.outputs?.length">{{
                    item.outputs[0]!.type.toUpperCase()
                  }}</span>
                  <span v-else>—</span>
                </RouterLink>
              </td>
              <td>
                <div class="dev-id-cell">
                  <code>{{ item.task_id }}</code>
                  <RouterLink
                    class="dev-cell-icon"
                    title="查看任务详情"
                    aria-label="查看任务详情"
                    :to="go('developer-history', { taskId: item.task_id })"
                    >↗</RouterLink
                  >
                  <button
                    type="button"
                    class="dev-cell-icon"
                    title="复制任务 ID"
                    aria-label="复制任务 ID"
                    @click="copyTaskId(item.task_id)"
                  >
                    <CopyDocument />
                  </button>
                </div>
              </td>
              <td>
                <RouterLink
                  class="dev-underlined-link"
                  :to="
                    models.some((m) => m.id === item.model)
                      ? go('developer-model', { modelId: item.model })
                      : go('developer-history', {}, { model: item.model })
                  "
                  >{{ item.model }}</RouterLink
                >
              </td>
              <td>
                <span class="dev-status pill" :data-state="item.status">{{
                  statuses[item.status] || item.status
                }}</span>
              </td>
              <td class="dev-tabular">{{ dateTime(item.created_at) }}</td>
              <td>
                <div class="dev-actions compact">
                  <RouterLink
                    class="dev-action sm"
                    :to="go('developer-history', { taskId: item.task_id })"
                    >详情</RouterLink
                  >
                  <RouterLink
                    v-if="models.some((m) => m.id === item.model)"
                    class="dev-action sm"
                    :to="
                      go(
                        'developer-model',
                        { modelId: item.model },
                        { reuse: item.task_id },
                      )
                    "
                    >复用</RouterLink
                  >
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="dev-empty padded">当前筛选条件下暂无预测请求记录。</p>

      <div
        v-if="recentData && recentData.total > 0"
        class="dev-pager padded-bar"
      >
        <button type="button" :disabled="reqPage === 1" @click="reqPage--">
          ‹ 上一个
        </button>
        <select v-model.number="reqSize" aria-label="每页条数">
          <option :value="10">每页 10 条</option>
          <option :value="20">每页 20 条</option>
        </select>
        <button
          type="button"
          :disabled="reqPage * reqSize >= recentData.total"
          @click="reqPage++"
        >
          下一个 ›
        </button>
      </div>
    </div>
  </section>

  <!-- 5. Usage Overview Section (HiSpeed Dashboard "使用情况 近 30 天") -->
  <section class="dev-gap-lg" aria-label="近 30 天使用情况">
    <div class="dev-section-bar">
      <div class="dev-usage-title">
        <h2>使用情况</h2>
        <span>近 30 天</span>
      </div>
      <RouterLink class="dev-text-link" :to="go('developer-billing')"
        >查看全部用量</RouterLink
      >
    </div>

    <div class="dev-usage-grid">
      <div class="dev-card dev-panel dev-usage-chart-card">
        <h3>使用明细</h3>
        <div v-if="chartBars.length" class="dev-bar-chart">
          <svg
            viewBox="0 0 460 210"
            role="img"
            aria-label="近 30 天各模型调用次数柱状图"
          >
            <g class="dev-chart-grid">
              <line x1="42" y1="20" x2="448" y2="20" />
              <line x1="42" y1="60" x2="448" y2="60" />
              <line x1="42" y1="100" x2="448" y2="100" />
              <line x1="42" y1="140" x2="448" y2="140" />
              <line x1="42" y1="180" x2="448" y2="180" />
            </g>
            <g class="dev-chart-axis">
              <text x="34" y="24">{{ chartMax }}</text>
              <text x="34" y="104">{{ Math.round(chartMax / 2) }}</text>
              <text x="34" y="184">0</text>
            </g>
            <g v-for="bar in chartBars" :key="bar.model">
              <rect
                :x="bar.x"
                :y="bar.y"
                :width="bar.w"
                :height="bar.h"
                :fill="bar.color"
                rx="2"
              >
                <title>{{ bar.model }}: {{ bar.count }} 次</title>
              </rect>
              <text :x="bar.x + bar.w / 2" y="198" class="dev-chart-label">
                {{ bar.short }}
              </text>
            </g>
          </svg>
        </div>
        <p v-else class="dev-empty">
          近 30 天暂无调用数据，调用后将自动生成明细图表。
        </p>
      </div>

      <div class="dev-card dev-panel dev-usage-table-card">
        <div class="dev-panel-heading compact">
          <h3>各模型用量</h3>
          <small class="dev-muted-cell"
            >总计 {{ points(usage.data.value?.request_count) }} 个预测，实扣
            {{ points(usage.data.value?.charged_points) }} 积分</small
          >
        </div>
        <div v-if="usage.data.value?.top_models.length" class="dev-scroll">
          <table class="dev-table compact-rows">
            <thead>
              <tr>
                <th>模型</th>
                <th>请求次数</th>
                <th>历史</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in usage.data.value.top_models.slice(0, 7)"
                :key="row.model"
              >
                <td>
                  <RouterLink
                    class="dev-underlined-link"
                    :to="go('developer-history', {}, { model: row.model })"
                    >{{ row.model }}</RouterLink
                  >
                </td>
                <td class="dev-tabular">{{ points(row.request_count) }}</td>
                <td>
                  <RouterLink
                    class="dev-text-link"
                    :to="go('developer-history', {}, { model: row.model })"
                    >查看</RouterLink
                  >
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="dev-empty">暂无各模型调用统计。</p>
      </div>
    </div>

    <div class="dev-info-banner">
      <span aria-hidden="true">ⓘ</span>
      <span
        >以上统计按当前工作空间应用汇总近 30
        天预测调用，完整积分流水与充值记录请前往
        <RouterLink :to="go('developer-billing')">账单与用量 ↗</RouterLink>
      </span>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  ArrowDown,
  ArrowRight,
  Check,
  CopyDocument,
  Grid,
  Right,
} from "@element-plus/icons-vue";
import { artwork } from "./artwork";
import { api, dateTime, points, statuses } from "./api";
import { useResource, useWorkspace } from "./workspace";
import { mediaIcon } from "./capabilities";
import ModelLink from "./ModelLink.vue";
import ModelTiles from "./ModelTiles.vue";

const { active, catalog, go, models, usage, wallet, preferences } =
  useWorkspace();

const imageModel = computed(() =>
  models.value.find((m) => m.task_type === "text_to_image"),
);

const slide = ref(0);
const tab = ref("models");
const showApiOnly = ref(false);
const reqModel = ref("");
const reqStatus = ref("");
const reqPage = ref(1);
const reqSize = ref(10);

watch([active, reqModel, reqStatus, reqSize, showApiOnly], () => {
  reqPage.value = 1;
});

const {
  data: recentData,
  loading: recentLoading,
  error: recentError,
  refresh: refreshRecent,
} = useResource(() => {
  const app = active.value?.id;
  const filter = {
    limit: reqSize.value,
    offset: (reqPage.value - 1) * reqSize.value,
    model: reqModel.value,
    status: reqStatus.value,
    source: showApiOnly.value ? "api" : undefined,
  };
  return app ? () => api.history(app, filter) : null;
});

const displayedRequests = computed(() => recentData.value?.items ?? []);

async function copyTaskId(id: string) {
  try {
    await navigator.clipboard.writeText(id);
  } catch {
    /* Clipboard is optional. */
  }
}

const slugTask: Record<string, string> = {
  text_to_image: "text-to-image",
  image_to_image: "image-to-image",
  text_to_audio: "text-to-audio",
  text_to_video: "text-to-video",
  image_to_video: "image-to-video",
};

const topModel = computed(() => usage.data.value?.top_models[0]?.model);
const favoriteModels = computed(() =>
  models.value.filter((model) =>
    preferences.value.favorites.includes(model.id),
  ),
);
const listedModels = computed(() =>
  tab.value === "favorites" ? favoriteModels.value : models.value.slice(0, 8),
);

const chartPalette = [
  "#4F46E5",
  "#0EA5E9",
  "#EAB308",
  "#F97316",
  "#8B5CF6",
  "#10B981",
  "#64748B",
];

const chartMax = computed(() => {
  const counts = (usage.data.value?.top_models ?? []).map(
    (m) => m.request_count,
  );
  return Math.max(4, ...counts);
});

const chartBars = computed(() => {
  const rows = (usage.data.value?.top_models ?? []).slice(0, 7);
  if (!rows.length) return [];
  const plotW = 396;
  const step = plotW / rows.length;
  const barW = Math.min(34, Math.max(18, step * 0.52));
  return rows.map((row, idx) => {
    const h = Math.max(6, (row.request_count / chartMax.value) * 155);
    const shortName = row.model.split("/").pop() || row.model;
    return {
      model: row.model,
      count: row.request_count,
      short: shortName.length > 9 ? shortName.slice(0, 8) + "…" : shortName,
      x: 48 + idx * step + (step - barW) / 2,
      y: 180 - h,
      w: barW,
      h,
      color: chartPalette[idx % chartPalette.length]!,
    };
  });
});

function chooseIntent(value: "create" | "api", event: MouseEvent) {
  preferences.value.intent = value;
  const details = (event.currentTarget as HTMLElement | null)?.closest(
    "details",
  );
  if (details) details.open = false;
}

function generator(kind: string) {
  const model = models.value.find((item) => item.modality === kind);
  return model
    ? go("developer-model", { modelId: model.id })
    : go("developer-models", {}, { modality: kind });
}

type QuickItem = {
  title: string;
  action: string;
  to:
    | ReturnType<typeof go>
    | {
        name: string;
        params: Record<string, string>;
        query: Record<string, string>;
        hash?: string;
      };
  badge?: string;
  badgeTone?: "lime" | "purple";
};

const quickLinks = computed<QuickItem[]>(() =>
  preferences.value.intent === "api"
    ? [
        {
          title: "获取 API 密钥",
          action: "获取",
          to: go("developer-keys"),
          badge: "热门",
          badgeTone: "lime",
        },
        {
          title: "媒体 API 接入",
          action: "查看",
          to: { ...go("developer-docs"), hash: "#compat" },
          badge: "新",
          badgeTone: "purple",
        },
        { title: "选择模型与参数", action: "探索", to: go("developer-models") },
        {
          title: "Python / Node.js SDK",
          action: "查看",
          to: { ...go("developer-docs"), hash: "#generate" },
        },
        {
          title: "配置任务完成回调",
          action: "配置",
          to: go("developer-webhooks"),
        },
        {
          title: "调用历史与用量",
          action: "查看",
          to: go("developer-billing"),
        },
      ]
    : [
        {
          title: "图片生成器",
          action: "开始创作",
          to: generator("image"),
          badge: "热门",
          badgeTone: "lime",
        },
        {
          title: "视频生成器",
          action: "开始创作",
          to: generator("video"),
          badge: "热门",
          badgeTone: "lime",
        },
        {
          title: "音频生成器",
          action: "开始创作",
          to: generator("audio"),
          badge: "新",
          badgeTone: "purple",
        },
        { title: "SDK 接入指南", action: "查看", to: go("developer-docs") },
        { title: "请求历史", action: "查看", to: go("developer-history") },
        { title: "API 密钥", action: "管理", to: go("developer-keys") },
      ],
);
</script>
