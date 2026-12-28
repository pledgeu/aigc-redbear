<template>
  <div
    class="showcase-replay-page"
    :class="{
      'is-storyboard': viewMode === 'storyboard',
      'is-directory-collapsed': directoryCollapsed,
    }"
    :style="{ '--directory-width': `${directoryWidth}px` }"
    @click="menu = ''"
  >
    <header class="showcase-replay-header">
      <h1 :title="title">{{ title }}</h1>
      <div class="showcase-workspace-header">
        <div class="showcase-view-switch" aria-label="制作过程视图">
          <button
            :class="{ active: viewMode === 'canvas' }"
            :aria-pressed="viewMode === 'canvas'"
            aria-label="工作流"
            title="工作流"
            @click="switchView('canvas')"
          >
            <Connection />
          </button>
          <button
            :class="{ active: viewMode === 'storyboard' }"
            :aria-pressed="viewMode === 'storyboard'"
            aria-label="故事板"
            title="故事板"
            @click="switchView('storyboard')"
          >
            <Grid />
          </button>
        </div>
        <div class="showcase-replay-actions">
          <span class="showcase-header-readonly">只读模式，如需创建请点击</span
          ><button
            class="showcase-replay-remix"
            :disabled="copying"
            @click="emit('copy')"
          >
            <CopyDocument />{{
              copying ? copyProgress || "正在复制…" : "复制项目"
            }}</button
          ><button
            class="showcase-close"
            aria-label="关闭制作过程"
            :disabled="copying"
            @click="emit('close')"
          >
            <Close />
          </button>
        </div>
      </div>
    </header>
    <p v-if="copyError" class="showcase-copy-error" role="alert">
      {{ copyError }}
    </p>
    <main class="showcase-replay-canvas">
      <aside
        v-show="viewMode === 'canvas' && !directoryCollapsed"
        class="showcase-node-directory"
        aria-label="制作节点目录"
      >
        <div class="showcase-directory-toolbar" @click.stop>
          <button
            aria-label="搜索节点"
            :aria-expanded="searchVisible"
            @click="toggleSearch"
          >
            <Search />
          </button>
          <div class="showcase-menu-anchor">
            <button
              aria-label="筛选节点类型"
              :aria-expanded="menu === 'filter'"
              :class="{ active: typeFilter !== 'all' }"
              @click="toggleMenu('filter')"
            >
              <Filter />
            </button>
            <div v-if="menu === 'filter'" class="showcase-popup" role="menu">
              <button
                v-for="type in typeOptions"
                :key="type.value"
                role="menuitemradio"
                :aria-checked="typeFilter === type.value"
                @click="
                  typeFilter = type.value;
                  menu = '';
                "
              >
                {{ type.label }}<span v-if="typeFilter === type.value">✓</span>
              </button>
            </div>
          </div>
          <div class="showcase-menu-anchor showcase-display-menu">
            <button
              aria-label="节点展示设置"
              :aria-expanded="menu === 'display'"
              @click="toggleMenu('display')"
            >
              <Operation />
            </button>
            <div v-if="menu === 'display'" class="showcase-popup" role="menu">
              <button
                role="menuitem"
                @click="
                  directoryGrid = false;
                  menu = '';
                "
              >
                列表展示 <span v-if="!directoryGrid">✓</span></button
              ><button
                role="menuitem"
                @click="
                  directoryGrid = true;
                  menu = '';
                "
              >
                宫格展示 <span v-if="directoryGrid">✓</span>
              </button>
              <hr />
              <button
                role="menuitem"
                @click="
                  collapsedGroups = new Set();
                  menu = '';
                "
              >
                展开全部分组</button
              ><button
                role="menuitem"
                @click="
                  collapsedGroups = new Set(directoryGroups.map((g) => g.id));
                  menu = '';
                "
              >
                收起全部分组
              </button>
            </div>
          </div>
        </div>
        <label v-if="searchVisible" class="showcase-directory-search"
          ><Search /><input
            ref="searchRef"
            v-model="nodeQuery"
            type="search"
            placeholder="搜索节点"
            aria-label="搜索制作节点"
        /></label>
        <div class="showcase-directory-scroll">
          <section v-for="group in directoryGroups" :key="group.id">
            <button
              class="showcase-group-heading"
              :aria-expanded="!collapsedGroups.has(group.id)"
              @click="toggleGroup(group.id)"
            >
              <ArrowRight
                :class="{ expanded: !collapsedGroups.has(group.id) }"
              /><Folder /><span>{{ group.name }}</span>
            </button>
            <div
              v-show="!collapsedGroups.has(group.id)"
              class="showcase-directory-items"
              :class="{ 'is-grid': directoryGrid }"
            >
              <button
                v-for="node in group.nodes"
                :key="node.id"
                :class="{ selected: selectedNodeId === node.id }"
                :aria-label="`定位到节点 ${node.name}`"
                @click="focusNode(node)"
              >
                <span class="showcase-directory-thumbnail"
                  ><img
                    v-if="nodePreviewImage(node)"
                    :src="nodePreviewImage(node)"
                    alt=""
                    loading="lazy"
                  /><span v-else>{{ nodeTypeIcon(node.type) }}</span
                  ><i v-if="node.type === 'video'">▶</i></span
                ><span>{{ node.name || nodeTypeLabel(node.type) }}</span>
              </button>
            </div>
          </section>
          <p v-if="!directoryGroups.length" class="showcase-empty">
            没有匹配的节点
          </p>
        </div>
        <footer>
          <button aria-label="收起节点侧栏" @click="directoryCollapsed = true">
            <Fold /></button
          ><span>共 {{ canvasNodes.length }} 节点</span>
        </footer>
        <div
          class="showcase-directory-divider"
          role="separator"
          aria-label="调整工作区面板宽度"
          aria-orientation="vertical"
          :aria-valuenow="directoryWidth"
          :aria-valuemin="220"
          :aria-valuemax="480"
          tabindex="0"
          @pointerdown.prevent="startResize"
          @keydown.left.prevent="
            directoryWidth = Math.max(220, directoryWidth - 10)
          "
          @keydown.right.prevent="
            directoryWidth = Math.min(480, directoryWidth + 10)
          "
        ></div>
      </aside>
      <section
        v-show="viewMode === 'canvas'"
        ref="stageRef"
        class="showcase-replay-stage"
        aria-label="只读画布"
        @wheel.prevent="handleWheel"
        @pointerdown="startPan"
      >
        <button
          v-if="directoryCollapsed"
          class="showcase-expand-directory"
          aria-label="展开节点侧栏"
          @click="directoryCollapsed = false"
        >
          <Expand />
        </button>
        <div class="showcase-replay-board" :style="boardStyle">
          <div
            v-for="group in canvasGroups"
            :key="group.id"
            class="showcase-process-group"
            :style="group.style"
          >
            <span>{{ group.name }}</span>
          </div>
          <svg class="showcase-replay-edges" aria-hidden="true">
            <path v-for="edge in edgeLines" :key="edge.id" :d="edge.path" />
          </svg>

          <article
            v-for="node in canvasNodes"
            :key="node.id"
            v-memo="[
              selectedNodeId === node.id,
              isMediaHydrated(node.id),
              node.status,
              nodeOutputUrl(node),
            ]"
            class="showcase-replay-node"
            :class="[
              `tap-node-${node.type}`,
              { 'is-selected': selectedNode?.id === node.id },
            ]"
            :style="nodeStyle(node)"
            :aria-label="`${nodeTypeLabel(node.type)}节点：${node.name}`"
            @pointerdown.stop
            tabindex="0"
            @keydown.enter.self.stop="selectNode(node.id)"
            @keydown.space.self.stop.prevent="selectNode(node.id)"
            @click.stop="selectNode(node.id)"
            @dblclick.stop="openPreview(node)"
          >
            <div class="showcase-node-label">
              <span class="showcase-node-type-icon" aria-hidden="true">
                <MenuIcon v-if="node.type === 'text'" />
                <Picture v-else-if="node.type === 'image'" />
                <VideoCamera v-else-if="node.type === 'video'" />
                <Headset v-else />
              </span>
              <strong>{{ node.name || nodeTypeLabel(node.type) }}</strong>
            </div>

            <div
              class="showcase-node-shell"
              :class="[
                `is-${node.type}`,
                { 'has-output': nodeOutputUrl(node) },
              ]"
              :style="nodeShellStyle(node)"
            >
              <video
                v-if="
                  node.type === 'video' &&
                  nodeOutputUrl(node) &&
                  isMediaHydrated(node.id)
                "
                :src="nodeOutputUrl(node)"
                :poster="nodeVideoPoster(node) || undefined"
                controls
                playsinline
                preload="metadata"
                @pointerdown.stop
                @click.stop="selectNode(node.id)"
              />
              <img
                v-else-if="
                  node.type === 'image' &&
                  nodeOutputUrl(node) &&
                  isMediaHydrated(node.id)
                "
                :src="nodeThumbnailUrl(node)"
                alt="节点输出"
                loading="eager"
                decoding="async"
                fetchpriority="low"
                draggable="false"
              />
              <template
                v-else-if="
                  node.type === 'music' &&
                  nodeOutputUrl(node) &&
                  isMediaHydrated(node.id)
                "
              >
                <div class="showcase-audio-waveform" aria-hidden="true">
                  <span
                    v-for="(bar, index) in audioWaveform"
                    :key="index"
                    :style="{ height: `${bar}%` }"
                  ></span>
                </div>
                <audio
                  :src="nodeOutputUrl(node)"
                  controls
                  preload="metadata"
                  @pointerdown.stop
                  @click.stop
                />
              </template>
              <img
                v-else-if="nodeVideoPoster(node)"
                :src="nodeVideoPoster(node)"
                :alt="node.name"
                draggable="false"
              />
              <p v-else-if="node.type === 'text'">
                {{ nodeDisplayText(node) }}
              </p>
              <div v-else class="showcase-node-empty">
                <b aria-hidden="true">{{ nodeTypeIcon(node.type) }}</b>
                <span>{{
                  node.status === "failed" ? "生成失败" : "暂无输出"
                }}</span>
              </div>
            </div>
            <div
              v-if="selectedNodeId === node.id"
              class="showcase-prompt-card"
              @wheel.stop
              @pointerdown.stop
            >
              <div
                v-if="upstreamNodes.length"
                class="showcase-prompt-references"
              >
                <button
                  v-for="(source, index) in upstreamNodes"
                  :key="source.id"
                  :title="source.name"
                  :aria-label="`定位引用节点 ${source.name}`"
                  @click.stop="focusNode(source)"
                >
                  <img
                    v-if="nodePreviewImage(source)"
                    :src="nodePreviewImage(source)"
                    alt=""
                  />
                  <span v-else>{{ nodeTypeIcon(source.type) }}</span
                  ><small>{{ index + 1 }}</small>
                </button>
              </div>
              <pre>{{ nodePrompt(node) || "此节点未保存提示词" }}</pre>
              <footer>
                <span v-if="nodeModel(node)">{{ nodeModel(node) }}</span
                ><span
                  v-for="entry in nodeParameterEntries(node)"
                  :key="entry[0]"
                  >{{ parameterLabel(entry[0]) }} {{ entry[1] }}</span
                >
              </footer>
            </div>
          </article>
        </div>

        <div class="showcase-canvas-tools" @pointerdown.stop @click.stop>
          <button aria-label="适应全部节点" title="适合屏幕" @click="fitCanvas">
            <Aim />
          </button>
          <button
            :aria-label="edgesVisible ? '隐藏连线' : '显示连线'"
            :title="edgesVisible ? '隐藏连线' : '显示连线'"
            :aria-pressed="edgesVisible"
            @click="edgesVisible = !edgesVisible"
          >
            <Connection />
          </button>
          <button
            class="showcase-zoom-percent"
            aria-label="画布缩放菜单"
            :aria-expanded="menu === 'zoom'"
            @click="toggleMenu('zoom')"
          >
            {{ zoomPercent }}
          </button>
          <div
            v-if="menu === 'zoom'"
            class="showcase-popup showcase-zoom-menu"
            role="menu"
          >
            <label
              ><input
                type="number"
                :value="Math.round(zoom * 100)"
                min="3"
                max="800"
                aria-label="缩放比例"
                @change="changeZoomInput"
                @keydown.enter="($event.target as HTMLInputElement).blur()"
              />%</label
            >
            <button role="menuitem" @click="zoomBy(1.2)">
              放大 <kbd>⌘ +</kbd></button
            ><button role="menuitem" @click="zoomBy(1 / 1.2)">
              缩小 <kbd>⌘ −</kbd></button
            ><button
              role="menuitem"
              @click="
                fitCanvas();
                menu = '';
              "
            >
              适合屏幕 <kbd>⌘ 0</kbd>
            </button>
            <hr />
            <button
              v-for="scale in [0.5, 1, 8]"
              :key="scale"
              role="menuitem"
              @click="
                setZoomValue(scale);
                menu = '';
              "
            >
              缩放至 {{ scale * 100 }}%
            </button>
          </div>
        </div>
      </section>
      <section
        v-if="viewMode === 'storyboard'"
        class="showcase-storyboard"
        aria-label="故事板项目素材"
      >
        <header>
          <strong>项目素材</strong
          ><label
            ><Search /><input
              v-model="storyQuery"
              type="search"
              placeholder="搜索素材"
              aria-label="搜索故事板素材"
          /></label>
        </header>
        <div class="showcase-storyboard-panels">
          <section
            v-for="type in storyTypes"
            :key="type"
            :class="`showcase-story-${type}`"
          >
            <h2>
              {{ nodeTypeLabel(type) }}
              <small>{{
                canvasNodes.filter((node) => node.type === type).length
              }}</small>
            </h2>
            <nav
              v-if="storyCategories[type].length"
              class="showcase-story-categories"
              :aria-label="`${nodeTypeLabel(type)}分类`"
            >
              <button
                v-for="category in ['全部', ...storyCategories[type]]"
                :key="category"
                :class="{ active: storyFilters[type] === category }"
                :aria-pressed="storyFilters[type] === category"
                @click="storyFilters[type] = category"
              >
                {{ category }}
              </button>
            </nav>
            <div class="showcase-story-items">
              <button
                v-for="node in storyNodes(type)"
                :key="node.id"
                :aria-label="`预览素材 ${node.name}`"
                @click="openPreview(node)"
              >
                <span class="showcase-story-thumbnail"
                  ><img
                    v-if="nodePreviewImage(node)"
                    :src="nodePreviewImage(node)"
                    alt=""
                    loading="lazy"
                  /><video
                    v-else-if="node.type === 'video' && nodeOutputUrl(node)"
                    :src="nodeOutputUrl(node)"
                    preload="metadata"
                    muted
                  /><span v-else>{{ nodeTypeIcon(node.type) }}</span
                  ><i v-if="node.type === 'video'">▶</i></span
                ><span>{{ node.name }}</span>
              </button>
              <p v-if="!storyNodes(type).length" class="showcase-empty">
                暂无{{ nodeTypeLabel(type) }}素材
              </p>
            </div>
          </section>
        </div>
      </section>
      <aside class="showcase-process-inspector" aria-label="创作记录">
        <h2 :title="recordTitle">{{ recordTitle }}</h2>
        <div class="showcase-records-scroll">
          <p class="showcase-record-label"><Document />创作记录</p>
          <p v-if="document.description" class="showcase-record-description">
            {{ document.description }}
          </p>
          <details
            v-for="node in canvasNodes"
            :key="node.id"
            class="showcase-record"
            :open="canvasNodes.length <= 4"
          >
            <summary>
              {{ node.name }} <span>{{ nodeTypeLabel(node.type) }}</span>
            </summary>
            <pre>{{ nodePrompt(node) || "此节点未保存提示词" }}</pre>
            <pre
              v-if="node.outputText && node.outputText !== nodePrompt(node)"
              >{{ node.outputText }}</pre>
            <ul v-if="nodeModel(node) || nodeParameterEntries(node).length">
              <li v-if="nodeModel(node)">
                模型：<code>{{ nodeModel(node) }}</code>
              </li>
              <li v-for="entry in nodeParameterEntries(node)" :key="entry[0]">
                {{ parameterLabel(entry[0]) }}：{{ entry[1] }}
              </li>
            </ul>
            <button class="showcase-record-locate" @click="focusNode(node)">
              在画布中查看 <ArrowRight />
            </button>
          </details>
          <p v-if="!canvasNodes.length" class="showcase-empty">
            此项目暂无节点记录
          </p>
        </div>
        <div v-if="recordedSkills.length" class="showcase-record-skills">
          <span>创作中用到的 Skill</span>
          <div>
            <span v-for="skill in recordedSkills" :key="skill"
              ><Document />{{ skill }}</span
            >
          </div>
        </div>
      </aside>
    </main>
    <dialog
      ref="previewRef"
      class="showcase-media-preview"
      aria-label="素材预览"
      @click="closePreviewOnBackdrop"
      @close="previewNode = null"
    >
      <template v-if="previewNode"
        ><header>
          <h2>{{ previewNode.name }}</h2>
          <button aria-label="关闭素材预览" @click="previewRef?.close()">
            <Close />
          </button>
        </header>
        <video
          v-if="previewNode.type === 'video' && nodeOutputUrl(previewNode)"
          :src="nodeOutputUrl(previewNode)"
          :poster="nodeVideoPoster(previewNode)"
          controls
          playsinline
        /><audio
          v-else-if="previewNode.type === 'music' && nodeOutputUrl(previewNode)"
          :src="nodeOutputUrl(previewNode)"
          controls
        /><img
          v-else-if="nodePreviewImage(previewNode)"
          :src="nodePreviewImage(previewNode)"
          :alt="previewNode.name"
        />
        <pre v-else>{{ nodeDisplayText(previewNode) }}</pre>
        <footer>
          <button
            @click="
              focusNode(previewNode);
              previewRef?.close();
            "
          >
            在画布中查看
          </button>
        </footer></template
      >
    </dialog>
  </div>
</template>
<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";

import {
  Search,
  Filter,
  Operation,
  Folder,
  ArrowRight,
  Fold,
  Expand,
  Grid,
  CopyDocument,
  Close,
  Document,
  Aim,
  Connection,
  Headset,
  Menu as MenuIcon,
  Picture,
  VideoCamera,
} from "@element-plus/icons-vue";

import { getCanvasNodeSize } from "@/entities/canvas/lib/geometry";
import { getNodeOutputUrl } from "@/entities/canvas/lib/media-presentation";
import type { CanvasNode } from "@/entities/canvas/model/types";
import {
  hydrateCanvasEdges,
  hydrateCanvasNodes,
} from "@/features/canvas-integration/model/canvas-hydration";
const props = defineProps<{
  document: Record<string, any>;
  copying?: boolean;
  copyProgress?: string;
  copyError?: string;
}>();
const emit = defineEmits<{ copy: []; close: [] }>();

const MIN_ZOOM = 1 / 48;
const MAX_ZOOM = 8;
const FIT_PADDING = 100;
const stageRef = ref<HTMLElement | null>(null);
const canvasDocument = computed(() => props.document);
const selectedNodeId = ref("");
const zoom = ref(0.22);
const panX = ref(0);
const panY = ref(0);
const edgesVisible = ref(true);
const hydratedMediaIds = ref<Set<string>>(new Set());
const panState = ref<{
  pointerId: number;
  startX: number;
  startY: number;
  originX: number;
  originY: number;
} | null>(null);
let mediaHydrationTimers: number[] = [];

const title = computed(() => String(canvasDocument.value?.title || "画布回放"));
const rawNodes = computed(() =>
  Array.isArray(canvasDocument.value?.nodes) ? canvasDocument.value!.nodes : [],
);
const rawEdges = computed(() =>
  Array.isArray(canvasDocument.value?.edges) ? canvasDocument.value!.edges : [],
);
const canvasNodes = computed<CanvasNode[]>(() =>
  hydrateCanvasNodes(rawNodes.value, (node) => ({
    ...(node.inputs || {}),
  })).map((node, index) => ({
    ...node,
    config: rawNodes.value[index]?.config || {},
  })),
);
const canvasEdges = computed(() => hydrateCanvasEdges(rawEdges.value));
const selectedNode = computed(
  () =>
    canvasNodes.value.find((node) => node.id === selectedNodeId.value) || null,
);
const nodeQuery = ref("");
const typeFilter = ref("all");
const typeOptions = [
  { value: "all", label: "全部" },
  { value: "text", label: "文本" },
  { value: "image", label: "图片" },
  { value: "video", label: "视频" },
  { value: "music", label: "音频" },
];
const directoryGroups = computed(() => {
  const groups = new Map<
    string,
    { id: string; name: string; nodes: CanvasNode[] }
  >();
  for (const node of canvasNodes.value) {
    if (typeFilter.value !== "all" && node.type !== typeFilter.value) continue;
    if (
      !`${node.name} ${nodeTypeLabel(node.type)}`
        .toLowerCase()
        .includes(nodeQuery.value.trim().toLowerCase())
    )
      continue;
    const id = String(
      node.data?.groupId || node.data?.groupName || "ungrouped",
    );
    if (!groups.has(id))
      groups.set(id, {
        id,
        name: String(node.data?.groupName || "创作节点"),
        nodes: [],
      });
    groups.get(id)!.nodes.push(node);
  }
  return [...groups.values()];
});
const canvasGroups = computed(() => {
  const groups = new Map<string, CanvasNode[]>();
  for (const node of canvasNodes.value) {
    const id = String(node.data?.groupId || "");
    if (id) groups.set(id, [...(groups.get(id) || []), node]);
  }
  return [...groups].map(([id, nodes]) => {
    const x = Math.min(...nodes.map((n) => n.x)) - 30,
      y = Math.min(...nodes.map((n) => n.y)) - 65;
    return {
      id,
      name: String(nodes[0]?.data?.groupName || "节点分组"),
      style: {
        left: `${x}px`,
        top: `${y}px`,
        width: `${Math.max(...nodes.map((n) => n.x + nodeSize(n).width)) - x + 30}px`,
        height: `${Math.max(...nodes.map((n) => n.y + nodeSize(n).height)) - y + 30}px`,
      },
    };
  });
});
const upstreamNodes = computed(() => {
  const ids = new Set(
    canvasEdges.value
      .filter((edge) => edge.target === selectedNodeId.value)
      .map((edge) => edge.source),
  );
  return canvasNodes.value.filter((node) => ids.has(node.id));
});
const clampZoom = (value: number) =>
  Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, Number.isFinite(value) ? value : 0.22));
const nodeSize = (node: CanvasNode) => getCanvasNodeSize(node);
const nodeStyle = (node: CanvasNode) => ({
  width: `${nodeSize(node).width}px`,
  height: `${nodeSize(node).height}px`,
  transform: `translate3d(${node.x}px, ${node.y}px, 0)`,
  zIndex: selectedNodeId.value === node.id ? 30 : 10,
});
const nodeShellStyle = (node: CanvasNode) => ({
  width: `${nodeSize(node).width}px`,
  height: `${nodeSize(node).height}px`,
});
const boardStyle = computed(() => ({
  transform: `translate3d(${panX.value}px, ${panY.value}px, 0) scale(${zoom.value})`,
  transformOrigin: "0 0",
}));
const zoomPercent = computed(() => `${Math.round(zoom.value * 100)}%`);
const canvasBounds = computed(() => {
  if (!canvasNodes.value.length)
    return { minX: 0, minY: 0, maxX: 1, maxY: 1, width: 1, height: 1 };
  const result = canvasNodes.value.reduce(
    (bounds, node) => {
      const size = nodeSize(node);
      return {
        minX: Math.min(bounds.minX, node.x),
        minY: Math.min(bounds.minY, node.y),
        maxX: Math.max(bounds.maxX, node.x + size.width),
        maxY: Math.max(bounds.maxY, node.y + size.height),
      };
    },
    { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity },
  );
  return {
    ...result,
    width: Math.max(1, result.maxX - result.minX),
    height: Math.max(1, result.maxY - result.minY),
  };
});

const edgeLines = computed(() => {
  if (!edgesVisible.value) return [];
  const nodeMap = new Map(canvasNodes.value.map((node) => [node.id, node]));
  return canvasEdges.value.flatMap((edge) => {
    const source = nodeMap.get(edge.source);
    const target = nodeMap.get(edge.target);
    if (!source || !target) return [];
    const sourceSize = nodeSize(source);
    const targetSize = nodeSize(target);
    const x1 = source.x + sourceSize.width;
    const y1 = source.y + sourceSize.height / 2;
    const x2 = target.x;
    const y2 = target.y + targetSize.height / 2;
    const direction = x2 >= x1 ? 1 : -1;
    const curve = Math.max(120, Math.abs(x2 - x1) * 0.42);
    return [
      {
        id: edge.id,
        path: `M ${x1} ${y1} C ${x1 + curve * direction} ${y1}, ${x2 - curve * direction} ${y2}, ${x2} ${y2}`,
      },
    ];
  });
});

const nodeOutputUrl = (node: CanvasNode) =>
  String(getNodeOutputUrl(node) || node.outputs?.output || "").trim();
// Showcase resources are already copied to a dedicated public snapshot and
// hydrated to short-lived signed access URLs. Do not send them through the
// private Canvas thumbnail endpoint, which validates original ownership and
// can turn a perfectly valid public snapshot into a broken thumbnail.
const nodeThumbnailUrl = (node: CanvasNode) => nodeOutputUrl(node);
const nodeVideoPoster = (node: CanvasNode) =>
  String(
    node.data?.poster ||
      node.data?.posterUrl ||
      node.outputs?.poster_url ||
      node.outputs?.cover_url ||
      "",
  ).trim();
const isMediaHydrated = (nodeId: string) =>
  selectedNodeId.value === nodeId || hydratedMediaIds.value.has(nodeId);
const nodePrompt = (node: CanvasNode) =>
  String(
    node.inputs?.prompt ||
      node.inputs?.text ||
      node.config?.prompt ||
      node.data?.prompt ||
      node.outputText ||
      "",
  ).trim();
const nodeDisplayText = (node: CanvasNode) =>
  String(
    node.outputText ||
      node.outputs?.text ||
      node.inputs?.text ||
      nodePrompt(node) ||
      "文本节点没有保存内容",
  ).trim();
const nodeModel = (node: CanvasNode) => String(node.config?.model || "");
const nodeTypeLabel = (type: string) =>
  ({ text: "文本", image: "图片", video: "视频", music: "音频" })[type] ||
  "节点";
const nodeTypeIcon = (type: string) =>
  ({ text: "≡", image: "▧", video: "▷", music: "♫" })[type] || "◇";
const parameterLabel = (key: string) =>
  ({
    ratio: "比例",
    resolution: "画质",
    duration: "时长",
    frame_rate: "帧率",
    speed: "语速",
    voice: "音色",
    output_format: "格式",
  })[key] || key;
const formatParameter = (value: unknown) =>
  value === null || value === undefined || value === ""
    ? ""
    : typeof value === "object"
      ? JSON.stringify(value)
      : String(value);
const nodeParameterEntries = (node: CanvasNode) => {
  if (node.data?.recordedParameters)
    return Object.entries(node.data.recordedParameters)
      .filter(([key, value]) => key !== "model" && formatParameter(value))
      .map(([key, value]) => [key, formatParameter(value)] as [string, string]);
  const visibleKeys: Record<CanvasNode["type"], string[]> = {
    image: ["ratio", "resolution"],
    video: ["ratio", "resolution", "duration", "frame_rate"],
    music: ["voice", "speed", "output_format"],
    text: ["temperature", "max_tokens"],
  };
  return Object.entries(node.config || {})
    .filter(
      ([key, value]) =>
        (visibleKeys[node.type] || []).includes(key) && formatParameter(value),
    )
    .slice(0, 5)
    .map(([key, value]) => [key, formatParameter(value)] as [string, string]);
};
const audioWaveform = [
  28, 46, 68, 42, 76, 55, 88, 61, 38, 72, 51, 84, 47, 66, 34, 57, 81, 49, 73,
  44, 63, 86, 52, 35, 69, 79, 41, 58, 75, 48, 64, 39,
];

const setZoomValue = (value: number, anchorX?: number, anchorY?: number) => {
  const stage = stageRef.value?.getBoundingClientRect();
  const nextZoom = clampZoom(value);
  if (!stage || nextZoom === zoom.value) {
    zoom.value = nextZoom;
    return;
  }
  const x = anchorX ?? stage.left + stage.width / 2;
  const y = anchorY ?? stage.top + stage.height / 2;
  const stageX = x - stage.left;
  const stageY = y - stage.top;
  const boardX = (stageX - panX.value) / zoom.value;
  const boardY = (stageY - panY.value) / zoom.value;
  panX.value = stageX - boardX * nextZoom;
  panY.value = stageY - boardY * nextZoom;
  zoom.value = nextZoom;
};
const zoomBy = (factor: number) => setZoomValue(zoom.value * factor);
const handleWheel = (event: WheelEvent) => {
  if (event.metaKey || event.ctrlKey) {
    setZoomValue(
      zoom.value * Math.exp(-event.deltaY * 0.002),
      event.clientX,
      event.clientY,
    );
    return;
  }
  panX.value -= event.deltaX;
  panY.value -= event.deltaY;
};
const startPan = (event: PointerEvent) => {
  if (event.button !== 0) return;
  const target = event.target as HTMLElement;
  if (
    target.closest(
      ".showcase-replay-node, .showcase-canvas-tools, button, input, textarea, video, audio",
    )
  )
    return;
  panState.value = {
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    originX: panX.value,
    originY: panY.value,
  };
  stageRef.value?.setPointerCapture(event.pointerId);
  window.addEventListener("pointermove", movePan);
  window.addEventListener("pointerup", stopPan, { once: true });
  window.addEventListener("pointercancel", stopPan, { once: true });
};
const movePan = (event: PointerEvent) => {
  const state = panState.value;
  if (!state || event.pointerId !== state.pointerId) return;
  panX.value = state.originX + event.clientX - state.startX;
  panY.value = state.originY + event.clientY - state.startY;
};
const stopPan = () => {
  const id = panState.value?.pointerId;
  if (id !== undefined && stageRef.value?.hasPointerCapture(id))
    stageRef.value.releasePointerCapture(id);
  window.removeEventListener("pointerup", stopPan);
  window.removeEventListener("pointercancel", stopPan);
  panState.value = null;
  window.removeEventListener("pointermove", movePan);
};
const fitCanvas = () => {
  const stage = stageRef.value?.getBoundingClientRect();
  if (!stage || !canvasNodes.value.length) return;
  const bounds = canvasBounds.value;
  const availableWidth = Math.max(
    1,
    stage.width - Math.min(FIT_PADDING, stage.width * 0.15),
  );
  const availableHeight = Math.max(
    1,
    stage.height - Math.min(FIT_PADDING, stage.height * 0.2),
  );
  const nextZoom = clampZoom(
    Math.min(
      availableWidth / bounds.width,
      availableHeight / bounds.height,
      0.55,
    ) * 0.92,
  );
  zoom.value = nextZoom;
  panX.value = stage.width / 2 - (bounds.minX + bounds.width / 2) * nextZoom;
  panY.value =
    stage.height / 2 - (bounds.minY + bounds.height / 2) * nextZoom + 18;
};
const centerOnNode = (node: CanvasNode) => {
  const stage = stageRef.value?.getBoundingClientRect();
  if (!stage) return;
  const size = nodeSize(node);
  const nextZoom = Math.min(
    1,
    Math.max(0.3, (stage.width - 100) / size.width),
    Math.max(0.3, (stage.height - 260) / size.height),
  );
  zoom.value = nextZoom;
  panX.value = stage.width / 2 - (node.x + size.width / 2) * nextZoom;
  panY.value = stage.height / 2 - (node.y + size.height / 2) * nextZoom - 70;
};
const hydrateMediaNode = (nodeId: string) => {
  if (hydratedMediaIds.value.has(nodeId)) return;
  hydratedMediaIds.value = new Set([...hydratedMediaIds.value, nodeId]);
};
const cancelMediaHydration = () => {
  mediaHydrationTimers.forEach((timer) => window.clearTimeout(timer));
  mediaHydrationTimers = [];
};
const scheduleMediaHydration = () => {
  cancelMediaHydration();
  hydratedMediaIds.value = new Set();
  const mediaNodes = canvasNodes.value.filter(
    (node) => Boolean(nodeOutputUrl(node)) && node.type !== "text",
  );
  const ordered = [
    ...mediaNodes.filter((node) => node.type === "image"),
    ...mediaNodes.filter((node) => node.type === "music"),
    ...mediaNodes.filter((node) => node.type === "video"),
  ];
  let imageIndex = 0;
  let videoIndex = 0;
  ordered.forEach((node) => {
    const delay =
      node.type === "image"
        ? 40 + imageIndex++ * 90
        : node.type === "music"
          ? 700 + videoIndex++ * 150
          : 900 + videoIndex++ * 180;
    mediaHydrationTimers.push(
      window.setTimeout(() => hydrateMediaNode(node.id), delay),
    );
  });
};
const selectNode = (nodeId: string) => {
  selectedNodeId.value = nodeId;
  hydrateMediaNode(nodeId);
};

const nodePreviewImage = (node: CanvasNode) =>
  node.type === "image" ? nodeOutputUrl(node) : nodeVideoPoster(node);
const viewMode = ref<"canvas" | "storyboard">("canvas");
const directoryCollapsed = ref(false),
  directoryWidth = ref(320),
  directoryGrid = ref(false);
const collapsedGroups = ref(new Set<string>());
const searchVisible = ref(false),
  searchRef = ref<HTMLInputElement | null>(null);
const menu = ref("");
const toggleMenu = (value: string) => {
  menu.value = menu.value === value ? "" : value;
};
const toggleGroup = (id: string) => {
  const next = new Set(collapsedGroups.value);
  next.has(id) ? next.delete(id) : next.add(id);
  collapsedGroups.value = next;
};
const toggleSearch = async () => {
  searchVisible.value = !searchVisible.value;
  if (!searchVisible.value) nodeQuery.value = "";
  await nextTick();
  searchRef.value?.focus();
};
const switchView = async (value: "canvas" | "storyboard") => {
  viewMode.value = value;
  menu.value = "";
  await nextTick();
};
const focusNode = async (node: CanvasNode) => {
  await switchView("canvas");
  selectNode(node.id);
  centerOnNode(node);
};
const changeZoomInput = (event: Event) => {
  const input = event.target as HTMLInputElement;
  const value = Number(input.value);
  if (input.value && Number.isFinite(value)) setZoomValue(value / 100);
  input.value = String(Math.round(zoom.value * 100));
};
const storyQuery = ref("");
const storyTypes = ["text", "image", "music", "video"] as const;
const storyCategories: Record<CanvasNode["type"], string[]> = {
  text: ["脚本", "其他"],
  image: ["角色", "场景", "物品", "其他"],
  music: [],
  video: ["视频片段", "成片"],
};
const storyFilters = ref<Record<CanvasNode["type"], string>>({
  text: "全部",
  image: "全部",
  music: "全部",
  video: "全部",
});
const storyCategory = (node: CanvasNode) => {
  const category = String(
    node.data?.assetCategory || node.data?.category || "",
  );
  return storyCategories[node.type].includes(category)
    ? category
    : node.type === "video"
      ? "视频片段"
      : "其他";
};
const storyNodes = (type: CanvasNode["type"]) =>
  canvasNodes.value.filter(
    (node) =>
      node.type === type &&
      node.name.toLowerCase().includes(storyQuery.value.trim().toLowerCase()) &&
      (storyFilters.value[type] === "全部" ||
        storyCategory(node) === storyFilters.value[type]),
  );
const recordTitle = computed(() =>
  String(props.document.description || title.value),
);
const recordedSkills = computed(() => [
  ...new Set<string>(
    rawNodes.value.flatMap((node: any) =>
      Array.isArray(node.inputs?.skill_prompts)
        ? node.inputs.skill_prompts
            .map((skill: any) =>
              String(skill.name || skill.title || skill.id || ""),
            )
            .filter(Boolean)
        : [],
    ),
  ),
]);
const previewRef = ref<HTMLDialogElement | null>(null),
  previewNode = ref<CanvasNode | null>(null);
const openPreview = async (node: CanvasNode) => {
  previewNode.value = node;
  await nextTick();
  previewRef.value?.showModal();
};
const closePreviewOnBackdrop = (event: MouseEvent) => {
  if (event.target !== previewRef.value) return;
  const bounds = previewRef.value?.getBoundingClientRect();
  if (
    bounds &&
    (event.clientX < bounds.left ||
      event.clientX > bounds.right ||
      event.clientY < bounds.top ||
      event.clientY > bounds.bottom)
  )
    previewRef.value?.close();
};
let resizeStart: { x: number; width: number } | null = null;
const startResize = (event: PointerEvent) => {
  if (event.button !== 0) return;
  resizeStart = { x: event.clientX, width: directoryWidth.value };
  window.addEventListener("pointermove", resizeDirectory);
  window.addEventListener("pointerup", stopResize);
  window.addEventListener("pointercancel", stopResize);
};
const resizeDirectory = (event: PointerEvent) => {
  if (resizeStart)
    directoryWidth.value = Math.max(
      220,
      Math.min(480, resizeStart.width + event.clientX - resizeStart.x),
    );
};
const stopResize = () => {
  resizeStart = null;
  window.removeEventListener("pointermove", resizeDirectory);
  window.removeEventListener("pointerup", stopResize);
  window.removeEventListener("pointercancel", stopResize);
};
const onKeydown = (event: KeyboardEvent) => {
  if (event.key === "Escape") menu.value = "";
  if (
    previewRef.value?.open ||
    (event.target as HTMLElement)?.closest(
      'input, textarea, [contenteditable="true"]',
    ) ||
    viewMode.value !== "canvas"
  )
    return;
  if (!(event.metaKey || event.ctrlKey)) return;
  if (["+", "=", "-", "0"].includes(event.key)) {
    event.preventDefault();
    if (event.key === "0") fitCanvas();
    else zoomBy(event.key === "-" ? 1 / 1.2 : 1.2);
  }
};
let initialVersion = 0;
let stageObserver: ResizeObserver | null = null;
let stageDimensions: { width: number; height: number } | null = null;
const initialize = async () => {
  const version = ++initialVersion;
  cancelMediaHydration();
  stopPan();
  selectedNodeId.value = "";
  collapsedGroups.value = new Set();
  await nextTick();
  if (version !== initialVersion) return;
  const viewport = props.document.viewport;
  const savedZoom = viewport?.zoom ?? props.document.zoom;
  const x = viewport?.panX ?? viewport?.x,
    y = viewport?.panY ?? viewport?.y;
  if (
    [savedZoom, x, y].every(
      (value) => typeof value === "number" && Number.isFinite(value),
    ) &&
    savedZoom > 0
  ) {
    zoom.value = clampZoom(savedZoom);
    panX.value = x;
    panY.value = y;
  } else fitCanvas();
  scheduleMediaHydration();
};
watch(() => props.document, initialize);
onMounted(() => {
  stageObserver = new ResizeObserver(([entry]) => {
    const rect = entry?.contentRect;
    if (!rect?.width || !rect.height) return;
    if (stageDimensions && !panState.value) {
      panX.value += (rect.width - stageDimensions.width) / 2;
      panY.value += (rect.height - stageDimensions.height) / 2;
    }
    stageDimensions = { width: rect.width, height: rect.height };
  });
  if (stageRef.value) {
    const rect = stageRef.value.getBoundingClientRect();
    stageDimensions = { width: rect.width, height: rect.height };
    stageObserver.observe(stageRef.value);
  }
  void initialize();
  window.addEventListener("keydown", onKeydown);
});
onBeforeUnmount(() => {
  initialVersion++;
  stageObserver?.disconnect();
  stopPan();
  stopResize();
  cancelMediaHydration();
  window.removeEventListener("keydown", onKeydown);
});
</script>
<style scoped src="./canvas-process-viewer.css"></style>
