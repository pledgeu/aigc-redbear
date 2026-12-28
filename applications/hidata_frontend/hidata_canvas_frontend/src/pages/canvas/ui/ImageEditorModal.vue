<template>
  <div
    class="canvas-image-editor"
    role="dialog"
    aria-modal="true"
    aria-label="编辑图片"
    @pointerdown.stop
    @click.stop
  >
    <header class="canvas-image-editor__header">
      <div class="canvas-image-editor__heading">
        <strong>编辑图片</strong>
        <small>{{ toolHint }}</small>
      </div>
      <div class="canvas-image-editor__header-actions">
        <nav aria-label="AI 图片编辑">
          <button type="button" @click="$emit('openSpecialTool', 'redraw')">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="m4 17.5-.5 3 3-.5L18.8 7.7l-2.5-2.5L4 17.5Z" />
              <path d="m14.8 6.7 2.5 2.5" />
            </svg>
            局部重绘
          </button>
          <button type="button" @click="$emit('openSpecialTool', 'erase')">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path
                d="m7.5 18.5-3-3a2 2 0 0 1 0-2.8l8.2-8.2a2 2 0 0 1 2.8 0l4 4a2 2 0 0 1 0 2.8l-7.2 7.2H7.5Z"
              />
              <path d="m10 7.2 6.8 6.8M7.5 18.5H20" />
            </svg>
            擦除
          </button>
          <button type="button" @click="$emit('openSpecialTool', 'outpaint')">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M9 4H4v5M15 4h5v5M4 15v5h5M20 15v5h-5" />
              <path d="m4 9 5-5m6 0 5 5M4 15l5 5m6 0 5-5" />
            </svg>
            扩图
          </button>
        </nav>
        <button
          class="canvas-image-editor__reset"
          type="button"
          @click="resetCanvas"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M4 11a8 8 0 1 1 2.35 5.65" />
            <path d="M4 5v6h6" />
          </svg>
          重置
        </button>
        <button
          class="canvas-image-editor__close"
          type="button"
          aria-label="关闭编辑器"
          @click="$emit('close')"
        >
          ×
        </button>
      </div>
    </header>

    <div class="canvas-image-editor__body">
      <aside class="canvas-image-editor__tools" aria-label="图片编辑工具">
        <button
          v-for="item in tools"
          :key="item.id"
          type="button"
          :class="{
            'is-active':
              activeTool === item.id ||
              (item.id === 'shape' &&
                (activeTool === 'rect' || activeTool === 'circle')),
          }"
          :aria-pressed="
            activeTool === item.id ||
            (item.id === 'shape' &&
              (activeTool === 'rect' || activeTool === 'circle'))
          "
          @click="activateTool(item.id)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <template v-if="item.id === 'move'">
              <path
                d="M12 2v20M2 12h20M12 2 9 5m3-3 3 3M12 22l-3-3m3 3 3-3M2 12l3-3m-3 3 3 3M22 12l-3-3m3 3-3 3"
              />
            </template>
            <template v-else-if="item.id === 'crop'">
              <path d="M7 3v14h14M3 7h14v14" />
            </template>
            <template v-else-if="item.id === 'scale'">
              <path d="M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5" />
              <path d="m3 8 5-5m8 0 5 5M3 16l5 5m8 0 5-5" />
            </template>
            <template v-else-if="item.id === 'brush'">
              <path d="m4 17.5-.5 3 3-.5L18.8 7.7l-2.5-2.5L4 17.5Z" />
              <path d="m14.8 6.7 2.5 2.5" />
            </template>
            <template v-else-if="item.id === 'text'">
              <path d="M5 4h14M12 4v16M8 20h8" />
            </template>
            <template v-else-if="item.id === 'number'">
              <path d="M9 3 7 21M17 3l-2 18M4 9h16M3 15h16" />
            </template>
            <template v-else-if="item.id === 'arrow'">
              <path d="M5 19 19 5M11 5h8v8" />
            </template>
            <template v-else>
              <rect x="4" y="4" width="16" height="16" rx="1" />
            </template>
          </svg>
          <b>{{ item.label }}</b>
        </button>
        <div class="canvas-image-editor__divider"></div>
        <button type="button" title="水平翻转" @click="flipCanvas(true)">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M12 3v18M9 7 4 12l5 5V7Zm6 0 5 5-5 5V7Z" /></svg
          ><b>水平翻转</b>
        </button>
        <button type="button" title="垂直翻转" @click="flipCanvas(false)">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M3 12h18M7 9l5-5 5 5H7Zm0 6 5 5 5-5H7Z" /></svg
          ><b>垂直翻转</b>
        </button>
        <div class="canvas-image-editor__divider"></div>
        <button
          type="button"
          title="撤回"
          :disabled="history.length === 0"
          @click="undo"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="m9 7-5 5 5 5" />
            <path d="M5 12h8a6 6 0 0 1 6 6" /></svg
          ><b>撤回</b>
        </button>
        <button
          type="button"
          title="恢复"
          :disabled="redoHistory.length === 0"
          @click="redo"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="m15 7 5 5-5 5" />
            <path d="M19 12h-8a6 6 0 0 0-6 6" /></svg
          ><b>恢复</b>
        </button>
      </aside>

      <main
        class="canvas-image-editor__stage"
        :class="{
          'is-pannable': activeTool === 'move' || spacePressed,
          'is-panning': Boolean(panInteraction),
        }"
        @pointerdown="startStagePan"
        @pointermove="updateStagePan"
        @pointerup="endStagePan"
        @pointercancel="endStagePan"
        @wheel.prevent="handleStageWheel"
      >
        <div
          ref="canvasWrapRef"
          class="canvas-image-editor__canvas-wrap"
          :style="canvasWrapStyle"
        >
          <canvas ref="canvasRef"></canvas>
          <canvas
            ref="overlayRef"
            class="canvas-image-editor__drawing-layer"
            :class="'is-tool-' + activeTool"
            @pointerdown="handlePointerDown"
            @pointermove="handlePointerMove"
            @pointerup="handlePointerUp"
            @pointercancel="handlePointerUp"
            @dblclick="handleCanvasDoubleClick"
          ></canvas>
          <svg
            v-if="canvasSize.width && canvasSize.height"
            class="canvas-image-editor__text-layer"
            :class="{
              'is-interactive': activeTool === 'move' || activeTool === 'text',
            }"
            :viewBox="`0 0 ${canvasSize.width} ${canvasSize.height}`"
            preserveAspectRatio="none"
            aria-label="文字对象层"
          >
            <g
              v-for="item in textObjects"
              :key="item.id"
              class="canvas-image-editor__text-object"
              :class="{ 'is-selected': selectedTextId === item.id }"
              :transform="`translate(${item.x} ${item.y})`"
              @pointerdown.stop="startTextInteraction($event, item)"
            >
              <rect
                class="canvas-image-editor__text-hit"
                :x="-textSelectionPadding"
                :y="-textSelectionPadding"
                :width="item.width + textSelectionPadding * 2"
                :height="item.height + textSelectionPadding * 2"
                rx="6"
              ></rect>
              <rect
                v-if="selectedTextId === item.id"
                class="canvas-image-editor__text-selection"
                :x="-textSelectionPadding"
                :y="-textSelectionPadding"
                :width="item.width + textSelectionPadding * 2"
                :height="item.height + textSelectionPadding * 2"
                rx="6"
              ></rect>
              <text
                x="0"
                y="0"
                dominant-baseline="hanging"
                :fill="item.color"
                :font-size="item.fontSize"
                font-weight="700"
                font-family='Inter, "PingFang SC", sans-serif'
              >
                <tspan
                  v-for="(line, lineIndex) in getTextLines(item.text)"
                  :key="`${item.id}-${lineIndex}`"
                  x="0"
                  :dy="lineIndex === 0 ? 0 : item.fontSize * textLineHeight"
                >
                  {{ line || " " }}
                </tspan>
              </text>
              <g
                v-if="selectedTextId === item.id"
                class="canvas-image-editor__text-delete"
                :transform="`translate(${-textSelectionPadding} ${-textSelectionPadding})`"
                role="button"
                :aria-label="`删除文字：${item.text}`"
                @pointerdown.stop
                @click.stop="deleteTextObject(item.id)"
              >
                <circle r="16"></circle>
                <path d="M-6 -6 L6 6 M6 -6 L-6 6"></path>
              </g>
            </g>
          </svg>
          <div
            v-if="activeTool === 'crop' && !loading"
            class="canvas-image-editor__crop-mask"
          >
            <div
              class="canvas-image-editor__crop-box"
              :style="cropBoxStyle"
              @pointerdown.stop="startCropInteraction($event, 'move')"
            >
              <i
                v-for="handle in cropHandles"
                :key="handle"
                :class="'is-' + handle"
                @pointerdown.stop="startCropInteraction($event, handle)"
              ></i>
              <span class="canvas-image-editor__crop-size"
                >{{ Math.round(cropBox.width) }} ×
                {{ Math.round(cropBox.height) }}</span
              >
            </div>
          </div>
        </div>
        <div v-if="loading" class="canvas-image-editor__loading">
          图片载入中…
        </div>
        <div
          v-else-if="loadError"
          class="canvas-image-editor__loading is-error"
        >
          <strong>{{ loadError }}</strong>
          <button type="button" @click="retryLoad">重新载入</button>
        </div>
      </main>
    </div>

    <footer class="canvas-image-editor__footer">
      <div class="canvas-image-editor__footer-left">
        <button
          class="canvas-image-editor__zoom-button"
          type="button"
          aria-label="缩小"
          :disabled="viewZoom <= 0.25"
          @click="changeViewZoom(-0.1)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="10.5" cy="10.5" r="6.5" />
            <path d="m15.5 15.5 5 5M7.5 10.5h6" />
          </svg>
        </button>
        <strong>{{ Math.round(viewZoom * 100) }}%</strong>
        <button
          class="canvas-image-editor__zoom-button"
          type="button"
          aria-label="放大"
          :disabled="viewZoom >= 4"
          @click="changeViewZoom(0.1)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="10.5" cy="10.5" r="6.5" />
            <path d="m15.5 15.5 5 5M7.5 10.5h6M10.5 7.5v6" />
          </svg>
        </button>
        <div class="canvas-image-editor__shortcuts">
          <span><kbd>Space</kbd>按住拖动</span>
          <span><kbd>Ctrl+Z</kbd>撤回</span>
          <span><kbd>Ctrl+Y</kbd>恢复</span>
        </div>
      </div>

      <div class="canvas-image-editor__tool-options" aria-live="polite">
        <template v-if="activeTool === 'crop'">
          <label
            >比例
            <select v-model="cropRatio" @change="resetCropBox">
              <option
                v-for="ratio in cropRatios"
                :key="ratio.value"
                :value="ratio.value"
              >
                {{ ratio.label }}
              </option>
            </select>
          </label>
          <input
            aria-label="裁剪宽度"
            type="number"
            min="1"
            :max="canvasSize.width"
            :value="Math.round(cropBox.width)"
            @change="setCropDimension('width', $event)"
          />
          <span>×</span>
          <input
            aria-label="裁剪高度"
            type="number"
            min="1"
            :max="canvasSize.height"
            :value="Math.round(cropBox.height)"
            @change="setCropDimension('height', $event)"
          />
          <span>px</span>
          <button type="button" @click="applyCrop">应用裁剪</button>
        </template>
        <template v-else-if="activeTool === 'scale'">
          <label>输出分辨率</label>
          <button
            v-for="factor in [1, 2, 3]"
            :key="factor"
            type="button"
            :class="{ 'is-active': outputScale === factor }"
            :disabled="
              Math.max(canvasSize.width, canvasSize.height) * factor > 8192
            "
            @click="outputScale = factor"
          >
            {{ factor }}x
          </button>
          <span
            >{{ canvasSize.width * outputScale }} ×
            {{ canvasSize.height * outputScale }}</span
          >
        </template>
        <template v-else-if="activeTool === 'brush'">
          <button
            type="button"
            :class="{ 'is-active': brushMode === 'brush' }"
            @click="brushMode = 'brush'"
          >
            画笔
          </button>
          <button
            type="button"
            :class="{ 'is-active': brushMode === 'mosaic' }"
            @click="brushMode = 'mosaic'"
          >
            马赛克
          </button>
          <label>颜色</label
          ><button
            v-for="color in colorPresets"
            :key="color"
            class="canvas-image-editor__swatch"
            :class="{ 'is-active': strokeColor === color }"
            :style="{ '--swatch': color }"
            :aria-label="`颜色 ${color}`"
            @click="strokeColor = color"
          ></button>
          <label>粗细</label
          ><input
            v-model.number="strokeWidth"
            aria-label="画笔粗细"
            type="range"
            min="2"
            max="48"
          />
        </template>
        <template v-else-if="activeTool === 'text' || activeTool === 'number'">
          <label>颜色</label
          ><button
            v-for="color in colorPresets"
            :key="color"
            class="canvas-image-editor__swatch"
            :class="{ 'is-active': strokeColor === color }"
            :style="{ '--swatch': color }"
            :aria-label="`颜色 ${color}`"
            @click="strokeColor = color"
          ></button>
          <label>字号</label
          ><input
            v-model.number="fontSize"
            aria-label="字号"
            type="range"
            min="18"
            max="160"
          /><span>{{ fontSize }}</span>
          <input
            v-if="activeTool === 'text'"
            v-model="textDraft"
            class="canvas-image-editor__text-input"
            maxlength="240"
            placeholder="输入文字后双击图片放置"
          />
        </template>
        <template
          v-else-if="
            activeTool === 'arrow' ||
            activeTool === 'rect' ||
            activeTool === 'circle'
          "
        >
          <template v-if="activeTool === 'rect' || activeTool === 'circle'">
            <button
              type="button"
              :class="{ 'is-active': activeTool === 'rect' }"
              @click="activateTool('rect')"
            >
              矩形
            </button>
            <button
              type="button"
              :class="{ 'is-active': activeTool === 'circle' }"
              @click="activateTool('circle')"
            >
              椭圆
            </button>
          </template>
          <label>颜色</label
          ><button
            v-for="color in colorPresets"
            :key="color"
            class="canvas-image-editor__swatch"
            :class="{ 'is-active': strokeColor === color }"
            :style="{ '--swatch': color }"
            :aria-label="`颜色 ${color}`"
            @click="strokeColor = color"
          ></button>
          <label>粗细</label
          ><input
            v-model.number="strokeWidth"
            aria-label="线条粗细"
            type="range"
            min="2"
            max="48"
          />
        </template>
      </div>

      <div class="canvas-image-editor__footer-actions">
        <button type="button" @click="$emit('close')">取消</button>
        <button
          class="is-primary"
          type="button"
          :disabled="loading || saving || Boolean(loadError)"
          @click="save"
        >
          {{ saving ? "处理中…" : "确认" }}
        </button>
      </div>
    </footer>
  </div>
</template>

<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  watch,
} from "vue";

type EditorTool =
  | "move"
  | "crop"
  | "scale"
  | "brush"
  | "text"
  | "number"
  | "arrow"
  | "shape"
  | "rect"
  | "circle";
type Point = { x: number; y: number };
type CropHandle = "move" | "nw" | "n" | "ne" | "e" | "se" | "s" | "sw" | "w";
type CropBox = { x: number; y: number; width: number; height: number };
type TextObject = {
  id: string;
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
  color: string;
  fontSize: number;
};
type EditorFrame = {
  bitmap: ImageBitmap;
  textObjects: TextObject[];
};

const props = defineProps<{
  sourceUrl: string;
  sourceBlob?: Blob | null;
  title?: string;
  initialTool?: EditorTool;
  textEditCost?: number;
}>();

const emit = defineEmits<{
  close: [];
  save: [payload: { blob: Blob; width: number; height: number }];
  openSpecialTool: [tool: "redraw" | "erase" | "outpaint"];
  replaceText: [
    payload: {
      originalText: string;
      replacementText: string;
      bbox: { x: number; y: number; width: number; height: number };
    },
  ];
}>();

const tools: Array<{ id: EditorTool; label: string }> = [
  { id: "move", label: "移动" },
  { id: "crop", label: "裁剪" },
  { id: "scale", label: "缩放" },
  { id: "brush", label: "涂鸦" },
  { id: "text", label: "文字" },
  { id: "number", label: "标号" },
  { id: "arrow", label: "箭头" },
  { id: "shape", label: "框/圈" },
];
const cropRatios = [
  { value: "free", label: "自由裁剪" },
  { value: "1:1", label: "1:1" },
  { value: "4:3", label: "4:3" },
  { value: "3:4", label: "3:4" },
  { value: "16:9", label: "16:9" },
  { value: "9:16", label: "9:16" },
];
const cropHandles: Exclude<CropHandle, "move">[] = [
  "nw",
  "n",
  "ne",
  "e",
  "se",
  "s",
  "sw",
  "w",
];

const canvasRef = ref<HTMLCanvasElement>();
const overlayRef = ref<HTMLCanvasElement>();
const canvasWrapRef = ref<HTMLElement>();
const activeTool = ref<EditorTool>(props.initialTool || "move");
const cropRatio = ref("free");
const cropBox = ref<CropBox>({ x: 0, y: 0, width: 1, height: 1 });
const canvasSize = ref({ width: 0, height: 0 });
const textObjects = ref<TextObject[]>([]);
const selectedTextId = ref("");
const textSelectionPadding = 10;
const textLineHeight = 1.24;
const strokeColor = ref("#2f80ff");
const strokeWidth = ref(12);
const fontSize = ref(56);
const textDraft = ref("");
const brushMode = ref<"brush" | "mosaic">("brush");
const outputScale = ref(1);
const viewZoom = ref(1);
const panOffset = ref({ x: 0, y: 0 });
const spacePressed = ref(false);
const markerCounter = ref(1);
const colorPresets = [
  "#ffffff",
  "#111111",
  "#ff3b30",
  "#ff9500",
  "#ffcc00",
  "#34c759",
  "#2f80ff",
  "#af52de",
];
const loading = ref(true);
const loadError = ref("");
const saving = ref(false);
const history = shallowRef<EditorFrame[]>([]);
const redoHistory = shallowRef<EditorFrame[]>([]);
const pointerStart = ref<Point | null>(null);
const drawing = ref(false);
let originalBlob: Blob | null = null;
let historyQueue: Promise<void> = Promise.resolve();
let cropInteraction: {
  pointerId: number;
  handle: CropHandle;
  startClientX: number;
  startClientY: number;
  origin: CropBox;
} | null = null;
let textInteraction: {
  pointerId: number;
  id: string;
  startClientX: number;
  startClientY: number;
  originX: number;
  originY: number;
  captured: boolean;
} | null = null;
let syncingSelectedTextControls = false;
let textControlHistoryActive = false;
let textControlHistoryTimer: ReturnType<typeof setTimeout> | null = null;
let sourceLoadVersion = 0;
let panInteraction: {
  pointerId: number;
  startClientX: number;
  startClientY: number;
  originX: number;
  originY: number;
} | null = null;

const context = () => canvasRef.value?.getContext("2d") || null;
const overlayContext = () => overlayRef.value?.getContext("2d") || null;
const selectedTextObject = computed(
  () =>
    textObjects.value.find((item) => item.id === selectedTextId.value) || null,
);
const toolHint = computed(
  () =>
    ({
      move: "按住空格拖动画布，滚轮缩放",
      crop: "拖动裁剪框或边框调整范围",
      scale: "选择档位以调整导出图像分辨率",
      brush: "按住鼠标绘制",
      text: "输入文字后双击空白处创建，单击选中",
      number: "点击图片放置带序号的标记",
      arrow: "按住拖动创建箭头",
      shape: "按住拖动创建框/圈",
      rect: "按住拖动创建矩形",
      circle: "按住拖动创建椭圆",
    })[activeTool.value],
);

const canvasWrapStyle = computed(() => ({
  transform: `translate(${panOffset.value.x}px, ${panOffset.value.y}px) scale(${viewZoom.value})`,
}));

const cropBoxStyle = computed(() => {
  const canvas = canvasRef.value;
  if (!canvas?.width || !canvas.height) return {};
  return {
    left: `${(cropBox.value.x / canvas.width) * 100}%`,
    top: `${(cropBox.value.y / canvas.height) * 100}%`,
    width: `${(cropBox.value.width / canvas.width) * 100}%`,
    height: `${(cropBox.value.height / canvas.height) * 100}%`,
  };
});

const cloneTextObjects = (items = textObjects.value) =>
  items.map((item) => ({ ...item }));

const closeFrames = (frames: EditorFrame[]) =>
  frames.forEach((frame) => frame.bitmap.close());

const replaceFrames = (target: typeof history, frames: EditorFrame[]) => {
  target.value = frames;
};

const pushFrame = (target: typeof history, frame: EditorFrame, max = 12) => {
  const frames = [...target.value, frame];
  if (frames.length > max) frames.shift()?.bitmap.close();
  replaceFrames(target, frames);
};

const clearRedoHistory = () => {
  closeFrames(redoHistory.value);
  replaceFrames(redoHistory, []);
};

const captureEditorFrame = async (): Promise<EditorFrame | null> => {
  const canvas = canvasRef.value;
  if (!canvas) return null;
  const objects = cloneTextObjects();
  return { bitmap: await createImageBitmap(canvas), textObjects: objects };
};

const beginHistoryCapture = () => {
  const snapshot = captureEditorFrame();
  clearRedoHistory();
  historyQueue = historyQueue.then(async () => {
    const frame = await snapshot;
    if (frame) pushFrame(history, frame);
  });
};

const finishTextControlHistoryGroup = () => {
  if (textControlHistoryTimer) clearTimeout(textControlHistoryTimer);
  textControlHistoryTimer = null;
  textControlHistoryActive = false;
};

const beginTextControlHistoryCapture = () => {
  if (!textControlHistoryActive) {
    beginHistoryCapture();
    textControlHistoryActive = true;
  }
  if (textControlHistoryTimer) clearTimeout(textControlHistoryTimer);
  textControlHistoryTimer = setTimeout(finishTextControlHistoryGroup, 450);
};

const recordHistory = async () => {
  finishTextControlHistoryGroup();
  await historyQueue;
  clearRedoHistory();
  const frame = await captureEditorFrame();
  if (frame) pushFrame(history, frame);
};

const syncOverlay = () => {
  const canvas = canvasRef.value;
  const overlay = overlayRef.value;
  if (!canvas || !overlay) return;
  overlay.width = canvas.width;
  overlay.height = canvas.height;
  canvasSize.value = { width: canvas.width, height: canvas.height };
};

const clearOverlay = () => {
  const overlay = overlayRef.value;
  overlayContext()?.clearRect(0, 0, overlay?.width || 0, overlay?.height || 0);
};

const drawBitmap = async (bitmap: ImageBitmap) => {
  const canvas = canvasRef.value;
  if (!canvas) return;
  canvas.width = bitmap.width;
  canvas.height = bitmap.height;
  canvasSize.value = { width: bitmap.width, height: bitmap.height };
  const ctx = context();
  ctx?.clearRect(0, 0, canvas.width, canvas.height);
  ctx?.drawImage(bitmap, 0, 0);
  syncOverlay();
  resetCropBox();
  await nextTick();
};

const drawFrame = async (frame: EditorFrame) => {
  await drawBitmap(frame.bitmap);
  textObjects.value = cloneTextObjects(frame.textObjects);
  selectedTextId.value = "";
};

const loadBlob = async (blob: Blob) => {
  const bitmap = await createImageBitmap(blob);
  try {
    await drawBitmap(bitmap);
    textObjects.value = [];
    selectedTextId.value = "";
    markerCounter.value = 1;
  } finally {
    bitmap.close();
  }
};

const fetchSourceBlob = async (url: string) => {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 12_000);
  try {
    const response = await fetch(url, {
      credentials: "include",
      signal: controller.signal,
    });
    if (!response.ok) throw new Error(`图片读取失败（${response.status}）`);
    return await response.blob();
  } catch (error: any) {
    if (error?.name === "AbortError") throw new Error("图片载入超时，请重试");
    throw error;
  } finally {
    window.clearTimeout(timeout);
  }
};

const loadCurrentSource = async () => {
  const version = ++sourceLoadVersion;
  loading.value = true;
  loadError.value = "";
  try {
    const blob =
      props.sourceBlob ||
      (props.sourceUrl ? await fetchSourceBlob(props.sourceUrl) : null);
    if (!blob) throw new Error("没有可读取的图片源");
    if (version !== sourceLoadVersion) return;
    originalBlob = blob;
    await loadBlob(blob);
  } catch (error: any) {
    if (version !== sourceLoadVersion) return;
    loadError.value = error?.message || "图片载入失败，请重试";
  } finally {
    if (version === sourceLoadVersion) {
      loading.value = false;
    }
  }
};

const retryLoad = () => {
  void loadCurrentSource();
};

const activateTool = (tool: EditorTool) => {
  finishTextControlHistoryGroup();
  drawing.value = false;
  pointerStart.value = null;
  clearOverlay();
  activeTool.value = tool === "shape" ? "rect" : tool;
  if (tool === "crop") resetCropBox();
};

const changeViewZoom = (delta: number) => {
  viewZoom.value = Math.max(
    0.25,
    Math.min(4, Math.round((viewZoom.value + delta) * 10) / 10),
  );
};

const handleStageWheel = (event: WheelEvent) => {
  changeViewZoom(event.deltaY > 0 ? -0.1 : 0.1);
};

const startStagePan = (event: PointerEvent) => {
  if (activeTool.value !== "move" && !spacePressed.value) return;
  const target = event.currentTarget as HTMLElement;
  target.setPointerCapture(event.pointerId);
  panInteraction = {
    pointerId: event.pointerId,
    startClientX: event.clientX,
    startClientY: event.clientY,
    originX: panOffset.value.x,
    originY: panOffset.value.y,
  };
};

const updateStagePan = (event: PointerEvent) => {
  if (!panInteraction || panInteraction.pointerId !== event.pointerId) return;
  panOffset.value = {
    x: panInteraction.originX + event.clientX - panInteraction.startClientX,
    y: panInteraction.originY + event.clientY - panInteraction.startClientY,
  };
};

const endStagePan = (event: PointerEvent) => {
  if (panInteraction?.pointerId === event.pointerId) panInteraction = null;
};

const canvasPoint = (event: PointerEvent) => {
  const overlay = overlayRef.value;
  if (!overlay) return { x: 0, y: 0 };
  const rect = overlay.getBoundingClientRect();
  return {
    x: ((event.clientX - rect.left) * overlay.width) / Math.max(1, rect.width),
    y: ((event.clientY - rect.top) * overlay.height) / Math.max(1, rect.height),
  };
};

const configureDrawingContext = (ctx: CanvasRenderingContext2D) => {
  ctx.strokeStyle = strokeColor.value;
  ctx.fillStyle = strokeColor.value;
  ctx.lineWidth = strokeWidth.value;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
};

const drawMosaicAt = (point: Point) => {
  const canvas = canvasRef.value;
  const ctx = context();
  if (!canvas || !ctx) return;
  const size = Math.max(12, strokeWidth.value * 2);
  const left = Math.max(0, Math.round(point.x - size / 2));
  const top = Math.max(0, Math.round(point.y - size / 2));
  const width = Math.min(canvas.width - left, Math.round(size));
  const height = Math.min(canvas.height - top, Math.round(size));
  if (width <= 0 || height <= 0) return;
  const pixels = Math.max(2, Math.round(size / 8));
  const buffer = document.createElement("canvas");
  buffer.width = pixels;
  buffer.height = pixels;
  const bufferContext = buffer.getContext("2d");
  if (!bufferContext) return;
  bufferContext.drawImage(
    canvas,
    left,
    top,
    width,
    height,
    0,
    0,
    pixels,
    pixels,
  );
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(buffer, 0, 0, pixels, pixels, left, top, width, height);
  ctx.restore();
};

const drawNumberMarker = (point: Point) => {
  const ctx = context();
  if (!ctx) return;
  beginHistoryCapture();
  const radius = Math.max(16, fontSize.value * 0.55);
  ctx.save();
  ctx.fillStyle = strokeColor.value;
  ctx.beginPath();
  ctx.arc(point.x, point.y, radius, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle =
    strokeColor.value.toLowerCase() === "#ffffff" ? "#111111" : "#ffffff";
  ctx.font = `700 ${Math.max(14, fontSize.value)}px Inter, "PingFang SC", sans-serif`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(String(markerCounter.value), point.x, point.y + 1);
  ctx.restore();
  markerCounter.value += 1;
};

const drawArrow = (ctx: CanvasRenderingContext2D, start: Point, end: Point) => {
  const angle = Math.atan2(end.y - start.y, end.x - start.x);
  const head = Math.max(18, strokeWidth.value * 3);
  ctx.beginPath();
  ctx.moveTo(start.x, start.y);
  ctx.lineTo(end.x, end.y);
  ctx.moveTo(end.x, end.y);
  ctx.lineTo(
    end.x - head * Math.cos(angle - Math.PI / 6),
    end.y - head * Math.sin(angle - Math.PI / 6),
  );
  ctx.moveTo(end.x, end.y);
  ctx.lineTo(
    end.x - head * Math.cos(angle + Math.PI / 6),
    end.y - head * Math.sin(angle + Math.PI / 6),
  );
  ctx.stroke();
};

const drawShape = (
  ctx: CanvasRenderingContext2D,
  tool: EditorTool,
  start: Point,
  end: Point,
) => {
  configureDrawingContext(ctx);
  if (tool === "arrow") {
    drawArrow(ctx, start, end);
    return;
  }
  ctx.beginPath();
  if (tool === "rect") {
    ctx.rect(start.x, start.y, end.x - start.x, end.y - start.y);
  } else if (tool === "circle") {
    const centerX = (start.x + end.x) / 2;
    const centerY = (start.y + end.y) / 2;
    ctx.ellipse(
      centerX,
      centerY,
      Math.abs(end.x - start.x) / 2,
      Math.abs(end.y - start.y) / 2,
      0,
      0,
      Math.PI * 2,
    );
  }
  ctx.stroke();
};

const measureTextObject = (text: string, size: number) => {
  const ctx = context();
  const lines = getTextLines(text);
  if (!ctx)
    return {
      width: Math.max(size, ...lines.map((line) => line.length * size)),
      height: size * textLineHeight * lines.length,
    };
  ctx.font = `700 ${size}px Inter, "PingFang SC", sans-serif`;
  return {
    width: Math.max(
      1,
      ...lines.map((line) => ctx.measureText(line || " ").width),
    ),
    height: size * textLineHeight * lines.length,
  };
};

const getTextLines = (text: string) => String(text || "").split(/\r?\n/);

const addTextObject = (point: Point) => {
  const value = textDraft.value.trim();
  const canvas = canvasRef.value;
  if (!value || !canvas) return;
  finishTextControlHistoryGroup();
  beginHistoryCapture();
  const size = measureTextObject(value, fontSize.value);
  const item: TextObject = {
    id: `text-${Date.now()}-${Math.random().toString(16).slice(2)}`,
    text: value,
    x: Math.max(0, Math.min(canvas.width - size.width, point.x)),
    y: Math.max(0, Math.min(canvas.height - size.height, point.y)),
    width: size.width,
    height: size.height,
    color: strokeColor.value,
    fontSize: fontSize.value,
  };
  textObjects.value = [...textObjects.value, item];
  selectedTextId.value = item.id;
};

const selectTextObject = (item: TextObject) => {
  if (selectedTextId.value !== item.id) finishTextControlHistoryGroup();
  selectedTextId.value = item.id;
  activeTool.value = "text";
  syncingSelectedTextControls = true;
  textDraft.value = item.text;
  strokeColor.value = item.color;
  fontSize.value = item.fontSize;
  void nextTick(() => {
    syncingSelectedTextControls = false;
  });
};

const deleteTextObject = (id = selectedTextId.value) => {
  if (!id || !textObjects.value.some((item) => item.id === id)) return;
  finishTextControlHistoryGroup();
  beginHistoryCapture();
  textObjects.value = textObjects.value.filter((item) => item.id !== id);
  if (selectedTextId.value === id) selectedTextId.value = "";
};

const startTextInteraction = (event: PointerEvent, item: TextObject) => {
  finishTextControlHistoryGroup();
  const target = event.currentTarget as SVGGElement;
  target.setPointerCapture(event.pointerId);
  selectTextObject(item);
  textInteraction = {
    pointerId: event.pointerId,
    id: item.id,
    startClientX: event.clientX,
    startClientY: event.clientY,
    originX: item.x,
    originY: item.y,
    captured: false,
  };
  target.addEventListener("pointermove", updateTextInteraction);
  target.addEventListener("pointerup", endTextInteraction, { once: true });
  target.addEventListener("pointercancel", endTextInteraction, { once: true });
};

const updateTextInteraction = (event: PointerEvent) => {
  const canvas = canvasRef.value;
  const overlay = overlayRef.value;
  if (!canvas || !overlay || !textInteraction) return;
  const rect = overlay.getBoundingClientRect();
  const dx =
    ((event.clientX - textInteraction.startClientX) * canvas.width) /
    Math.max(1, rect.width);
  const dy =
    ((event.clientY - textInteraction.startClientY) * canvas.height) /
    Math.max(1, rect.height);
  if (!textInteraction.captured && Math.hypot(dx, dy) < 2) return;
  if (!textInteraction.captured) {
    beginHistoryCapture();
    textInteraction.captured = true;
  }
  const id = textInteraction.id;
  textObjects.value = textObjects.value.map((item) =>
    item.id === id
      ? {
          ...item,
          x: Math.max(
            0,
            Math.min(canvas.width - item.width, textInteraction!.originX + dx),
          ),
          y: Math.max(
            0,
            Math.min(
              canvas.height - item.height,
              textInteraction!.originY + dy,
            ),
          ),
        }
      : item,
  );
};

const endTextInteraction = (event: PointerEvent) => {
  const target = event.currentTarget as SVGGElement;
  target.removeEventListener("pointermove", updateTextInteraction);
  textInteraction = null;
};

const handlePointerDown = (event: PointerEvent) => {
  if (
    activeTool.value === "move" ||
    activeTool.value === "crop" ||
    activeTool.value === "scale" ||
    loading.value ||
    spacePressed.value
  )
    return;
  finishTextControlHistoryGroup();
  event.preventDefault();
  const overlay = overlayRef.value;
  if (!overlay) return;
  overlay.setPointerCapture(event.pointerId);
  const point = canvasPoint(event);
  if (activeTool.value === "text") return;
  if (activeTool.value === "number") {
    drawNumberMarker(point);
    return;
  }
  selectedTextId.value = "";
  beginHistoryCapture();
  pointerStart.value = point;
  drawing.value = true;
  if (activeTool.value === "brush") {
    if (brushMode.value === "mosaic") {
      drawMosaicAt(point);
      return;
    }
    const ctx = context();
    if (!ctx) return;
    configureDrawingContext(ctx);
    ctx.beginPath();
    ctx.moveTo(point.x, point.y);
    ctx.lineTo(point.x + 0.01, point.y + 0.01);
    ctx.stroke();
  }
};

const handlePointerMove = (event: PointerEvent) => {
  if (!drawing.value || !pointerStart.value) return;
  const point = canvasPoint(event);
  if (activeTool.value === "text") {
    const ctx = overlayContext();
    if (!ctx) return;
    clearOverlay();
    ctx.save();
    ctx.strokeStyle = "#4b91ff";
    ctx.fillStyle = "rgba(47,128,255,.14)";
    ctx.lineWidth = Math.max(
      2,
      Math.min(canvasSize.value.width, canvasSize.value.height) * 0.003,
    );
    ctx.setLineDash([10, 7]);
    const start = pointerStart.value;
    ctx.fillRect(start.x, start.y, point.x - start.x, point.y - start.y);
    ctx.strokeRect(start.x, start.y, point.x - start.x, point.y - start.y);
    ctx.restore();
    return;
  }
  if (activeTool.value === "brush") {
    if (brushMode.value === "mosaic") {
      drawMosaicAt(point);
      return;
    }
    const ctx = context();
    if (!ctx) return;
    configureDrawingContext(ctx);
    ctx.lineTo(point.x, point.y);
    ctx.stroke();
    return;
  }
  const ctx = overlayContext();
  if (!ctx) return;
  clearOverlay();
  drawShape(ctx, activeTool.value, pointerStart.value, point);
};

const handlePointerUp = (event: PointerEvent) => {
  if (!drawing.value || !pointerStart.value) return;
  const start = pointerStart.value;
  const end = canvasPoint(event);
  drawing.value = false;
  pointerStart.value = null;
  if (activeTool.value === "brush") return;
  clearOverlay();
  const ctx = context();
  if (ctx) drawShape(ctx, activeTool.value, start, end);
};

const handleCanvasDoubleClick = (event: MouseEvent) => {
  if (activeTool.value !== "text" || loading.value) return;
  event.preventDefault();
  if (!textDraft.value.trim()) textDraft.value = "请输入文字";
  addTextObject(canvasPoint(event as unknown as PointerEvent));
};

const cropRatioNumber = () => {
  if (cropRatio.value === "free") return 0;
  const [width, height] = cropRatio.value.split(":").map(Number);
  return width / height;
};

const resetCropBox = () => {
  const canvas = canvasRef.value;
  if (!canvas) return;
  const inset = Math.max(
    2,
    Math.round(Math.min(canvas.width, canvas.height) * 0.06),
  );
  let width = Math.max(1, canvas.width - inset * 2);
  let height = Math.max(1, canvas.height - inset * 2);
  const ratio = cropRatioNumber();
  if (ratio) {
    if (width / height > ratio) width = height * ratio;
    else height = width / ratio;
  }
  cropBox.value = {
    x: (canvas.width - width) / 2,
    y: (canvas.height - height) / 2,
    width,
    height,
  };
};

const setCropDimension = (dimension: "width" | "height", event: Event) => {
  const canvas = canvasRef.value;
  const input = event.target as HTMLInputElement;
  if (!canvas) return;
  const limit = dimension === "width" ? canvas.width : canvas.height;
  const value = Math.max(1, Math.min(limit, Number(input.value) || 1));
  const next = { ...cropBox.value, [dimension]: value };
  next.x = Math.min(next.x, canvas.width - next.width);
  next.y = Math.min(next.y, canvas.height - next.height);
  cropBox.value = next;
};

const startCropInteraction = (event: PointerEvent, handle: CropHandle) => {
  const target = event.currentTarget as HTMLElement;
  target.setPointerCapture(event.pointerId);
  cropInteraction = {
    pointerId: event.pointerId,
    handle,
    startClientX: event.clientX,
    startClientY: event.clientY,
    origin: { ...cropBox.value },
  };
  target.addEventListener("pointermove", updateCropInteraction);
  target.addEventListener("pointerup", endCropInteraction, { once: true });
  target.addEventListener("pointercancel", endCropInteraction, { once: true });
};

const updateCropInteraction = (event: PointerEvent) => {
  const canvas = canvasRef.value;
  const wrap = canvasWrapRef.value;
  if (!canvas || !wrap || !cropInteraction) return;
  const rect = wrap.getBoundingClientRect();
  const dx =
    ((event.clientX - cropInteraction.startClientX) * canvas.width) /
    Math.max(1, rect.width);
  const dy =
    ((event.clientY - cropInteraction.startClientY) * canvas.height) /
    Math.max(1, rect.height);
  const origin = cropInteraction.origin;
  const minSize = Math.max(20, Math.min(canvas.width, canvas.height) * 0.04);
  let left = origin.x;
  let top = origin.y;
  let right = origin.x + origin.width;
  let bottom = origin.y + origin.height;
  const handle = cropInteraction.handle;

  if (handle === "move") {
    left = Math.min(canvas.width - origin.width, Math.max(0, origin.x + dx));
    top = Math.min(canvas.height - origin.height, Math.max(0, origin.y + dy));
    cropBox.value = {
      x: left,
      y: top,
      width: origin.width,
      height: origin.height,
    };
    return;
  }
  if (handle.includes("w"))
    left = Math.min(right - minSize, Math.max(0, origin.x + dx));
  if (handle.includes("e"))
    right = Math.max(
      left + minSize,
      Math.min(canvas.width, origin.x + origin.width + dx),
    );
  if (handle.includes("n"))
    top = Math.min(bottom - minSize, Math.max(0, origin.y + dy));
  if (handle.includes("s"))
    bottom = Math.max(
      top + minSize,
      Math.min(canvas.height, origin.y + origin.height + dy),
    );

  const ratio = cropRatioNumber();
  if (ratio) {
    const horizontalHandle = handle.includes("e") || handle.includes("w");
    if (horizontalHandle) {
      const targetHeight = (right - left) / ratio;
      if (handle.includes("n")) top = bottom - targetHeight;
      else bottom = top + targetHeight;
    } else {
      const targetWidth = (bottom - top) * ratio;
      if (handle.includes("w")) left = right - targetWidth;
      else right = left + targetWidth;
    }
    if (left < 0 || right > canvas.width || top < 0 || bottom > canvas.height) {
      return;
    }
  }
  cropBox.value = {
    x: left,
    y: top,
    width: right - left,
    height: bottom - top,
  };
};

const endCropInteraction = (event: PointerEvent) => {
  const target = event.currentTarget as HTMLElement;
  target.removeEventListener("pointermove", updateCropInteraction);
  cropInteraction = null;
};

const transformCanvas = async (
  width: number,
  height: number,
  draw: (ctx: CanvasRenderingContext2D, bitmap: ImageBitmap) => void,
) => {
  const canvas = canvasRef.value;
  if (!canvas) return;
  await recordHistory();
  const bitmap = await createImageBitmap(canvas);
  try {
    canvas.width = width;
    canvas.height = height;
    const ctx = context();
    if (ctx) draw(ctx, bitmap);
    syncOverlay();
    resetCropBox();
  } finally {
    bitmap.close();
  }
};

const flipCanvas = async (horizontal: boolean) => {
  const canvas = canvasRef.value;
  if (!canvas) return;
  await transformCanvas(canvas.width, canvas.height, (ctx, bitmap) => {
    ctx.translate(
      horizontal ? canvas.width : 0,
      horizontal ? 0 : canvas.height,
    );
    ctx.scale(horizontal ? -1 : 1, horizontal ? 1 : -1);
    ctx.drawImage(bitmap, 0, 0);
  });
  textObjects.value = textObjects.value.map((item) =>
    horizontal
      ? { ...item, x: Math.max(0, canvas.width - item.x - item.width) }
      : { ...item, y: Math.max(0, canvas.height - item.y - item.height) },
  );
};

const applyCrop = async () => {
  const canvas = canvasRef.value;
  if (!canvas) return;
  const box = {
    x: Math.round(cropBox.value.x),
    y: Math.round(cropBox.value.y),
    width: Math.max(1, Math.round(cropBox.value.width)),
    height: Math.max(1, Math.round(cropBox.value.height)),
  };
  await recordHistory();
  const bitmap = await createImageBitmap(canvas);
  try {
    canvas.width = box.width;
    canvas.height = box.height;
    canvasSize.value = { width: box.width, height: box.height };
    context()?.drawImage(
      bitmap,
      box.x,
      box.y,
      box.width,
      box.height,
      0,
      0,
      box.width,
      box.height,
    );
    textObjects.value = textObjects.value
      .filter(
        (item) =>
          item.x + item.width > box.x &&
          item.y + item.height > box.y &&
          item.x < box.x + box.width &&
          item.y < box.y + box.height,
      )
      .map((item) => ({
        ...item,
        x: Math.max(0, item.x - box.x),
        y: Math.max(0, item.y - box.y),
      }));
    selectedTextId.value = textObjects.value.some(
      (item) => item.id === selectedTextId.value,
    )
      ? selectedTextId.value
      : "";
    syncOverlay();
    resetCropBox();
  } finally {
    bitmap.close();
  }
};

const undo = async () => {
  finishTextControlHistoryGroup();
  await historyQueue;
  const frames = [...history.value];
  const previous = frames.pop();
  if (!previous) return;
  const current = await captureEditorFrame();
  if (current) pushFrame(redoHistory, current);
  replaceFrames(history, frames);
  await drawFrame(previous);
  previous.bitmap.close();
};

const redo = async () => {
  finishTextControlHistoryGroup();
  await historyQueue;
  const frames = [...redoHistory.value];
  const next = frames.pop();
  if (!next) return;
  const current = await captureEditorFrame();
  if (current) pushFrame(history, current);
  replaceFrames(redoHistory, frames);
  await drawFrame(next);
  next.bitmap.close();
};

const resetCanvas = async () => {
  if (!originalBlob || !canvasRef.value) return;
  finishTextControlHistoryGroup();
  await recordHistory();
  await loadBlob(originalBlob);
  outputScale.value = 1;
  viewZoom.value = 1;
  panOffset.value = { x: 0, y: 0 };
};

const save = async () => {
  if (activeTool.value === "crop") await applyCrop();
  const canvas = canvasRef.value;
  if (!canvas || saving.value) return;
  finishTextControlHistoryGroup();
  saving.value = true;
  try {
    await historyQueue;
    const output = document.createElement("canvas");
    const scale = outputScale.value;
    output.width = canvas.width * scale;
    output.height = canvas.height * scale;
    const outputContext = output.getContext("2d");
    if (!outputContext) throw new Error("图片合成失败");
    outputContext.imageSmoothingEnabled = true;
    outputContext.imageSmoothingQuality = "high";
    outputContext.drawImage(canvas, 0, 0, output.width, output.height);
    textObjects.value.forEach((item) => {
      outputContext.fillStyle = item.color;
      outputContext.font = `700 ${item.fontSize * scale}px Inter, "PingFang SC", sans-serif`;
      outputContext.textBaseline = "top";
      getTextLines(item.text).forEach((line, index) => {
        outputContext.fillText(
          line,
          item.x * scale,
          (item.y + index * item.fontSize * textLineHeight) * scale,
        );
      });
    });
    const blob = await new Promise<Blob>((resolve, reject) =>
      output.toBlob((value) => {
        if (value) resolve(value);
        else reject(new Error("图片编码失败"));
      }, "image/png"),
    );
    emit("save", { blob, width: output.width, height: output.height });
  } finally {
    saving.value = false;
  }
};

const handleEditorKeydown = (event: KeyboardEvent) => {
  const target = event.target as HTMLElement | null;
  if (target?.matches('input, textarea, [contenteditable="true"]')) return;
  const commandKey = event.metaKey || event.ctrlKey;
  if (event.code === "Space") {
    event.preventDefault();
    spacePressed.value = true;
    return;
  }
  if (commandKey && event.key.toLowerCase() === "z") {
    event.preventDefault();
    event.stopImmediatePropagation();
    if (event.shiftKey) void redo();
    else void undo();
    return;
  }
  if (commandKey && event.key.toLowerCase() === "y") {
    event.preventDefault();
    event.stopImmediatePropagation();
    void redo();
    return;
  }
  if (
    !selectedTextId.value ||
    (event.key !== "Delete" && event.key !== "Backspace")
  )
    return;
  event.preventDefault();
  event.stopImmediatePropagation();
  deleteTextObject();
};

const handleEditorKeyup = (event: KeyboardEvent) => {
  if (event.code === "Space") spacePressed.value = false;
};

watch(
  [textDraft, strokeColor, fontSize],
  () => {
    const selected = selectedTextObject.value;
    if (!selected || syncingSelectedTextControls) return;
    beginTextControlHistoryCapture();
    const text = textDraft.value;
    const size = measureTextObject(text, fontSize.value);
    textObjects.value = textObjects.value.map((item) =>
      item.id === selected.id
        ? {
            ...item,
            text,
            color: strokeColor.value,
            fontSize: fontSize.value,
            width: size.width,
            height: size.height,
          }
        : item,
    );
  },
  { flush: "sync" },
);

watch(
  [() => props.sourceBlob, () => props.sourceUrl],
  ([blob], previous) => {
    if (!blob && previous?.[1] === props.sourceUrl && previous?.[0]) return;
    void loadCurrentSource();
  },
  { immediate: true },
);

onMounted(() => {
  window.addEventListener("keydown", handleEditorKeydown, { capture: true });
  window.addEventListener("keyup", handleEditorKeyup, { capture: true });
});

onBeforeUnmount(() => {
  sourceLoadVersion += 1;
  window.removeEventListener("keydown", handleEditorKeydown, { capture: true });
  window.removeEventListener("keyup", handleEditorKeyup, { capture: true });
  finishTextControlHistoryGroup();
  closeFrames(history.value);
  closeFrames(redoHistory.value);
});
</script>

<style scoped>
.canvas-image-editor {
  position: fixed;
  inset: 4vh 4vw;
  z-index: 220;
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: 26px;
  background: #171719;
  color: #fff;
  box-shadow: 0 36px 120px rgba(0, 0, 0, 0.72);
}
.canvas-image-editor__header,
.canvas-image-editor__footer {
  min-height: 72px;
  padding: 14px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
  background: rgba(30, 30, 32, 0.98);
}
.canvas-image-editor__header div {
  display: grid;
  gap: 5px;
}
.canvas-image-editor__header strong {
  font-size: 18px;
}
.canvas-image-editor__header small {
  color: rgba(255, 255, 255, 0.48);
}
.canvas-image-editor__header > button {
  width: 42px;
  height: 42px;
  border: 0;
  border-radius: 13px;
  background: rgba(255, 255, 255, 0.08);
  color: #fff;
  font-size: 27px;
  cursor: pointer;
}
.canvas-image-editor__body {
  min-height: 0;
  display: grid;
  grid-template-columns: 116px minmax(0, 1fr) 340px;
}
.canvas-image-editor__tools,
.canvas-image-editor__options {
  min-height: 0;
  padding: 16px 12px;
  overflow-y: auto;
  background: #202022;
}
.canvas-image-editor__tools {
  border-right: 1px solid rgba(255, 255, 255, 0.08);
}
.canvas-image-editor__options {
  border-left: 1px solid rgba(255, 255, 255, 0.08);
}
.canvas-image-editor__tools button {
  width: 100%;
  min-height: 58px;
  border: 0;
  border-radius: 13px;
  background: transparent;
  color: rgba(255, 255, 255, 0.7);
  display: grid;
  grid-template-columns: 26px 1fr;
  align-items: center;
  gap: 8px;
  padding: 8px;
  text-align: left;
  cursor: pointer;
}
.canvas-image-editor__tools button:hover,
.canvas-image-editor__tools button.is-active {
  background: rgba(47, 128, 255, 0.18);
  color: #fff;
}
.canvas-image-editor__tools button span {
  text-align: center;
  font-size: 21px;
}
.canvas-image-editor__tools button b {
  font-size: 13px;
}
.canvas-image-editor__divider {
  height: 1px;
  margin: 9px 5px;
  background: rgba(255, 255, 255, 0.08);
}
.canvas-image-editor__stage {
  min-width: 0;
  min-height: 0;
  position: relative;
  display: grid;
  place-items: center;
  overflow: hidden;
  padding: 28px;
  background:
    linear-gradient(45deg, #19191b 25%, transparent 25%),
    linear-gradient(-45deg, #19191b 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, #19191b 75%),
    linear-gradient(-45deg, transparent 75%, #19191b 75%), #111113;
  background-size: 30px 30px;
  background-position:
    0 0,
    0 15px,
    15px -15px,
    -15px 0;
}
.canvas-image-editor__canvas-wrap {
  position: relative;
  display: grid;
  place-items: stretch;
  max-width: 100%;
  max-height: 100%;
  line-height: 0;
  box-shadow: 0 18px 70px rgba(0, 0, 0, 0.5);
}
.canvas-image-editor__canvas-wrap > canvas {
  grid-area: 1 / 1;
  display: block;
  max-width: 100%;
  max-height: calc(100vh - 260px);
  width: auto;
  height: auto;
}
.canvas-image-editor__canvas-wrap > canvas:first-child {
  background: #fff;
}
.canvas-image-editor__drawing-layer {
  width: 100% !important;
  height: 100% !important;
  touch-action: none;
}
.canvas-image-editor__text-layer {
  grid-area: 1 / 1;
  z-index: 2;
  display: block;
  width: 100%;
  height: 100%;
  overflow: visible;
  pointer-events: none;
}
.canvas-image-editor__text-object {
  pointer-events: none;
  cursor: move;
  touch-action: none;
}
.canvas-image-editor__text-hit {
  fill: transparent;
  pointer-events: none;
}
.canvas-image-editor__text-layer.is-interactive .canvas-image-editor__text-hit {
  pointer-events: all;
}
.canvas-image-editor__text-object text {
  paint-order: stroke;
  stroke: rgba(0, 0, 0, 0.08);
  stroke-width: 1px;
  user-select: none;
  pointer-events: none;
}
.canvas-image-editor__text-selection {
  fill: rgba(47, 128, 255, 0.08);
  stroke: #2f80ff;
  stroke-width: 2;
  stroke-dasharray: 8 5;
  vector-effect: non-scaling-stroke;
  pointer-events: none;
}
.canvas-image-editor__text-delete {
  cursor: pointer;
  pointer-events: none;
}
.canvas-image-editor__text-layer.is-interactive
  .canvas-image-editor__text-delete {
  pointer-events: all;
}
.canvas-image-editor__text-delete circle {
  fill: #202225;
  stroke: #fff;
  stroke-width: 2;
  vector-effect: non-scaling-stroke;
}
.canvas-image-editor__text-delete path {
  fill: none;
  stroke: #fff;
  stroke-width: 3;
  stroke-linecap: round;
  vector-effect: non-scaling-stroke;
}
.canvas-image-editor__manual-text-selection {
  position: absolute;
  z-index: 4;
  box-sizing: border-box;
  min-width: 10px;
  min-height: 10px;
  border: 2px solid #4b91ff;
  border-radius: 5px;
  background: rgba(47, 128, 255, 0.14);
  box-shadow:
    0 0 0 3px rgba(47, 128, 255, 0.18),
    inset 0 0 0 1px rgba(255, 255, 255, 0.22);
  cursor: move;
  pointer-events: auto;
  touch-action: none;
}
.canvas-image-editor__manual-text-selection > i {
  position: absolute;
  width: 12px;
  height: 12px;
  border: 2px solid #1e5fca;
  border-radius: 3px;
  background: #fff;
  box-shadow: 0 2px 7px rgba(0, 0, 0, 0.35);
}
.canvas-image-editor__manual-text-selection > i.is-nw {
  left: -7px;
  top: -7px;
  cursor: nwse-resize;
}
.canvas-image-editor__manual-text-selection > i.is-n {
  left: 50%;
  top: -7px;
  transform: translateX(-50%);
  cursor: ns-resize;
}
.canvas-image-editor__manual-text-selection > i.is-ne {
  right: -7px;
  top: -7px;
  cursor: nesw-resize;
}
.canvas-image-editor__manual-text-selection > i.is-e {
  right: -7px;
  top: 50%;
  transform: translateY(-50%);
  cursor: ew-resize;
}
.canvas-image-editor__manual-text-selection > i.is-se {
  right: -7px;
  bottom: -7px;
  cursor: nwse-resize;
}
.canvas-image-editor__manual-text-selection > i.is-s {
  left: 50%;
  bottom: -7px;
  transform: translateX(-50%);
  cursor: ns-resize;
}
.canvas-image-editor__manual-text-selection > i.is-sw {
  left: -7px;
  bottom: -7px;
  cursor: nesw-resize;
}
.canvas-image-editor__manual-text-selection > i.is-w {
  left: -7px;
  top: 50%;
  transform: translateY(-50%);
  cursor: ew-resize;
}
.canvas-image-editor__manual-text-selection > span {
  position: absolute;
  left: 50%;
  top: -29px;
  transform: translateX(-50%);
  padding: 5px 8px;
  border-radius: 7px;
  background: rgba(24, 25, 29, 0.92);
  color: rgba(255, 255, 255, 0.9);
  font:
    700 11px/1 Inter,
    "PingFang SC",
    sans-serif;
  line-height: 1;
  white-space: nowrap;
  pointer-events: none;
}
.canvas-image-editor__drawing-layer.is-tool-move,
.canvas-image-editor__drawing-layer.is-tool-crop {
  cursor: default;
  pointer-events: none;
}
.canvas-image-editor__drawing-layer:not(.is-tool-move):not(.is-tool-crop) {
  cursor: crosshair;
}
.canvas-image-editor__loading.is-error {
  display: grid;
  gap: 14px;
  justify-items: center;
  text-align: center;
}
.canvas-image-editor__loading.is-error strong {
  max-width: 360px;
  font-size: 15px;
  line-height: 1.55;
}
.canvas-image-editor__loading.is-error button {
  height: 38px;
  padding: 0 16px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.1);
  color: #fff;
  font-weight: 700;
  cursor: pointer;
}
.canvas-image-editor__crop-mask {
  position: absolute;
  inset: 0;
  z-index: 3;
  background: transparent;
  pointer-events: none;
}
.canvas-image-editor__crop-box {
  position: absolute;
  box-sizing: border-box;
  border: 2px solid #fff;
  background: transparent;
  box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.52);
  cursor: move;
  pointer-events: auto;
}
.canvas-image-editor__crop-box::before,
.canvas-image-editor__crop-box::after {
  content: "";
  position: absolute;
  inset: 33.333% 0 auto;
  border-top: 1px solid rgba(255, 255, 255, 0.45);
  pointer-events: none;
}
.canvas-image-editor__crop-box::after {
  inset: 66.666% 0 auto;
}
.canvas-image-editor__crop-box i {
  position: absolute;
  width: 13px;
  height: 13px;
  border: 2px solid #202022;
  border-radius: 3px;
  background: #fff;
}
.canvas-image-editor__crop-box i.is-nw {
  left: -7px;
  top: -7px;
  cursor: nwse-resize;
}
.canvas-image-editor__crop-box i.is-n {
  left: 50%;
  top: -7px;
  transform: translateX(-50%);
  cursor: ns-resize;
}
.canvas-image-editor__crop-box i.is-ne {
  right: -7px;
  top: -7px;
  cursor: nesw-resize;
}
.canvas-image-editor__crop-box i.is-e {
  right: -7px;
  top: 50%;
  transform: translateY(-50%);
  cursor: ew-resize;
}
.canvas-image-editor__crop-box i.is-se {
  right: -7px;
  bottom: -7px;
  cursor: nwse-resize;
}
.canvas-image-editor__crop-box i.is-s {
  left: 50%;
  bottom: -7px;
  transform: translateX(-50%);
  cursor: ns-resize;
}
.canvas-image-editor__crop-box i.is-sw {
  left: -7px;
  bottom: -7px;
  cursor: nesw-resize;
}
.canvas-image-editor__crop-box i.is-w {
  left: -7px;
  top: 50%;
  transform: translateY(-50%);
  cursor: ew-resize;
}
.canvas-image-editor__crop-size {
  position: absolute;
  left: 50%;
  bottom: 8px;
  transform: translateX(-50%);
  padding: 4px 7px;
  border-radius: 6px;
  background: rgba(0, 0, 0, 0.64);
  color: #fff;
  font:
    700 11px/1.2 Inter,
    sans-serif;
  white-space: nowrap;
}
.canvas-image-editor__loading {
  position: absolute;
  inset: 0;
  z-index: 5;
  display: grid;
  place-items: center;
  background: rgba(17, 17, 19, 0.82);
}
.canvas-image-editor__loading.is-error {
  color: #ff9b9b;
}
.canvas-image-editor__options h4 {
  margin: 3px 0 14px;
  font-size: 15px;
}
.canvas-image-editor__options p {
  margin: 0;
  color: rgba(255, 255, 255, 0.55);
  font-size: 13px;
  line-height: 1.7;
}
.canvas-image-editor__options .canvas-image-editor__option-hint {
  margin: 0 0 13px;
}
.canvas-image-editor__options button,
.canvas-image-editor__options input[type="text"],
.canvas-image-editor__options textarea {
  width: 100%;
  min-height: 40px;
  margin-bottom: 9px;
  padding: 0 12px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.045);
  color: #fff;
}
.canvas-image-editor__options textarea {
  min-height: 82px;
  padding: 10px 12px;
  resize: vertical;
  font:
    500 14px/1.5 Inter,
    "PingFang SC",
    sans-serif;
}
.canvas-image-editor__text-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.canvas-image-editor__text-heading h4 {
  margin-right: auto;
}
.canvas-image-editor__text-heading button {
  width: auto;
  min-height: 30px;
  padding: 0 10px;
}
.canvas-image-editor__replace-text small {
  display: inline;
  margin: 0 0 0 6px;
  color: rgba(255, 255, 255, 0.62);
}
.canvas-image-editor__manual-text-panel {
  margin: 0 0 14px;
  padding: 13px;
  border: 1px solid rgba(75, 145, 255, 0.24);
  border-radius: 14px;
  background: rgba(47, 128, 255, 0.075);
}
.canvas-image-editor__manual-text-panel > strong {
  display: block;
  margin-bottom: 6px;
  color: rgba(255, 255, 255, 0.92);
  font-size: 14px;
}
.canvas-image-editor__manual-text-panel > p {
  margin-bottom: 10px;
}
.canvas-image-editor__manual-text-panel > em {
  display: block;
  padding: 9px 10px;
  border: 1px dashed rgba(255, 255, 255, 0.14);
  border-radius: 9px;
  color: rgba(255, 255, 255, 0.42);
  font-size: 12px;
  font-style: normal;
  text-align: center;
}
.canvas-image-editor__manual-text-panel label {
  margin-top: 8px;
  justify-content: flex-start;
}
.canvas-image-editor__add-text {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}
.canvas-image-editor__add-text summary {
  margin-bottom: 12px;
  color: rgba(255, 255, 255, 0.62);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
}
.canvas-image-editor__text-list {
  max-height: 180px;
  margin: 0 0 10px;
  padding-right: 3px;
  overflow-y: auto;
  display: grid;
  gap: 7px;
}
.canvas-image-editor__text-list button {
  min-height: 44px;
  margin: 0;
  padding: 9px 11px;
  overflow: hidden;
  white-space: pre-line;
  text-align: left;
  text-overflow: ellipsis;
  line-height: 1.45;
  background: rgba(255, 255, 255, 0.055);
}
.canvas-image-editor__options button {
  cursor: pointer;
}
.canvas-image-editor__options button:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.canvas-image-editor__options button.is-active {
  border-color: #2f80ff;
  background: rgba(47, 128, 255, 0.18);
}
.canvas-image-editor__options button.is-primary {
  border-color: transparent;
  background: #2f80ff;
}
.canvas-image-editor__options button.is-danger {
  border-color: rgba(255, 96, 96, 0.45);
  background: rgba(255, 76, 76, 0.12);
  color: #ffadad;
}
.canvas-image-editor__options label {
  margin: 13px 0 7px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  color: rgba(255, 255, 255, 0.66);
  font-size: 13px;
}
.canvas-image-editor__options label input[type="range"] {
  min-width: 0;
  width: 130px;
}
.canvas-image-editor__options small {
  display: block;
  margin-bottom: 14px;
  color: rgba(255, 255, 255, 0.44);
}
.canvas-image-editor__footer {
  min-height: 68px;
  border-top: 1px solid rgba(255, 255, 255, 0.1);
  border-bottom: 0;
}
.canvas-image-editor__footer > div {
  display: flex;
  gap: 10px;
}
.canvas-image-editor__footer button {
  min-width: 78px;
  height: 42px;
  padding: 0 16px;
  border: 1px solid rgba(255, 255, 255, 0.13);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.06);
  color: #fff;
  font-weight: 800;
  cursor: pointer;
}
.canvas-image-editor__footer button:disabled {
  opacity: 0.34;
  cursor: not-allowed;
}
.canvas-image-editor__footer button.is-primary {
  min-width: 158px;
  border-color: transparent;
  background: #f4f5f7;
  color: #111;
}
@media (max-width: 900px) {
  .canvas-image-editor {
    inset: 2vh 2vw;
  }
  .canvas-image-editor__body {
    grid-template-columns: 94px minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr) minmax(118px, auto);
  }
  .canvas-image-editor__tools {
    grid-column: 1;
    grid-row: 1;
  }
  .canvas-image-editor__stage {
    grid-column: 2;
    grid-row: 1;
  }
  .canvas-image-editor__options {
    grid-column: 1 / -1;
    grid-row: 2;
    max-height: 180px;
    border-top: 1px solid rgba(255, 255, 255, 0.08);
    border-left: 0;
  }
}

/* Updream-compatible editor shell and control placement. */
.canvas-image-editor {
  inset: 3.4vh 4vw;
  border-radius: 20px;
  border-color: rgba(255, 255, 255, 0.16);
  background: #151515;
  box-shadow: 0 32px 100px rgba(0, 0, 0, 0.72);
  font-family:
    Inter,
    "PingFang SC",
    -apple-system,
    BlinkMacSystemFont,
    "Segoe UI",
    sans-serif;
}
.canvas-image-editor__header {
  min-height: 78px;
  padding: 0 29px 0 20px;
  background: #202020;
}
.canvas-image-editor__heading {
  display: flex !important;
  grid-auto-flow: column;
  align-items: center;
  gap: 12px !important;
  white-space: nowrap;
}
.canvas-image-editor__heading strong {
  font-size: 19px;
  line-height: 1;
  font-weight: 750;
}
.canvas-image-editor__heading small {
  color: #717171;
  font-size: 13px;
  font-weight: 600;
}
.canvas-image-editor__header-actions {
  display: flex !important;
  align-items: center;
  gap: 9px !important;
}
.canvas-image-editor__header-actions nav {
  height: 40px;
  display: flex;
  align-items: center;
  padding: 0 5px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 999px;
  background: #171717;
}
.canvas-image-editor__header-actions button {
  width: auto;
  height: 32px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0 10px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #a1a1a1;
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
  white-space: nowrap;
}
.canvas-image-editor__header-actions button:hover {
  color: #f5f5f5;
  background: rgba(255, 255, 255, 0.055);
}
.canvas-image-editor__header-actions svg {
  width: 17px;
  height: 17px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.canvas-image-editor__header-actions .canvas-image-editor__reset {
  height: 36px;
  padding: 0 12px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 7px;
}
.canvas-image-editor__header-actions .canvas-image-editor__close {
  width: 34px;
  height: 36px;
  padding: 0;
  justify-content: center;
  color: #f5f5f5;
  font-size: 25px;
  font-weight: 300;
}
.canvas-image-editor__body {
  grid-template-columns: 128px minmax(0, 1fr);
  background: #151515;
}
.canvas-image-editor__tools {
  padding: 13px 10px;
  background: #171717;
  scrollbar-width: thin;
  scrollbar-color: rgba(255, 255, 255, 0.18) transparent;
}
.canvas-image-editor__tools button {
  width: 54px;
  min-height: 48px;
  margin: 0 auto 3px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  padding: 4px 2px;
  border: 1px solid transparent;
  border-radius: 10px;
  color: #a1a1a1;
  text-align: center;
}
.canvas-image-editor__tools button:hover {
  background: rgba(255, 255, 255, 0.045);
  color: #e7e7e7;
}
.canvas-image-editor__tools button:disabled {
  opacity: 0.28;
  cursor: not-allowed;
}
.canvas-image-editor__tools button.is-active {
  border-color: rgba(255, 255, 255, 0.23);
  background: rgba(255, 255, 255, 0.055);
  color: #f4f4f4;
}
.canvas-image-editor__tools button svg {
  width: 21px;
  height: 21px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.canvas-image-editor__tools button b {
  font-size: 11px;
  line-height: 1.15;
  font-weight: 600;
}
.canvas-image-editor__divider {
  width: 44px;
  margin: 8px auto;
}
.canvas-image-editor__stage {
  padding: 18px 28px;
  background: #151515;
  touch-action: none;
}
.canvas-image-editor__stage.is-pannable {
  cursor: grab;
}
.canvas-image-editor__stage.is-panning {
  cursor: grabbing;
}
.canvas-image-editor__canvas-wrap {
  transition: transform 0.08s ease-out;
  transform-origin: center;
  box-shadow: none;
}
.canvas-image-editor__stage.is-panning .canvas-image-editor__canvas-wrap {
  transition: none;
}
.canvas-image-editor__canvas-wrap > canvas {
  max-height: calc(100vh - 235px);
}
.canvas-image-editor__drawing-layer.is-tool-move,
.canvas-image-editor__drawing-layer.is-tool-crop,
.canvas-image-editor__drawing-layer.is-tool-scale {
  pointer-events: none;
}
.canvas-image-editor__drawing-layer:not(.is-tool-move):not(.is-tool-crop):not(
    .is-tool-scale
  ) {
  cursor: crosshair;
}
.canvas-image-editor__footer {
  position: relative;
  min-height: 76px;
  padding: 0 20px;
  background: #202020;
}
.canvas-image-editor__footer-left,
.canvas-image-editor__footer-actions,
.canvas-image-editor__tool-options {
  display: flex;
  align-items: center;
}
.canvas-image-editor__footer-left {
  gap: 10px;
}
.canvas-image-editor__footer-left > strong {
  min-width: 44px;
  font-size: 14px;
  text-align: center;
}
.canvas-image-editor__footer button {
  min-width: 0;
}
.canvas-image-editor__footer .canvas-image-editor__zoom-button {
  width: 34px;
  height: 34px;
  padding: 0;
  display: grid;
  place-items: center;
  border-radius: 7px;
  background: transparent;
}
.canvas-image-editor__zoom-button svg {
  width: 19px;
  height: 19px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
}
.canvas-image-editor__shortcuts {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-left: 5px;
  color: #666;
  font-size: 11px;
}
.canvas-image-editor__shortcuts span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}
.canvas-image-editor__shortcuts kbd {
  padding: 2px 5px;
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.13);
  color: #777;
  font: inherit;
}
.canvas-image-editor__tool-options {
  position: absolute;
  left: 50%;
  top: 50%;
  max-width: 48%;
  transform: translate(-50%, -50%);
  gap: 7px;
  color: #919191;
  font-size: 11px;
  white-space: nowrap;
}
.canvas-image-editor__tool-options label {
  color: #919191;
  font-size: 11px;
}
.canvas-image-editor__tool-options button,
.canvas-image-editor__tool-options select,
.canvas-image-editor__tool-options input[type="number"],
.canvas-image-editor__tool-options .canvas-image-editor__text-input {
  height: 30px;
  min-width: 42px;
  padding: 0 9px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.035);
  color: #c8c8c8;
  font: inherit;
  outline: none;
}
.canvas-image-editor__tool-options button {
  cursor: pointer;
}
.canvas-image-editor__tool-options button.is-active {
  border-color: rgba(255, 255, 255, 0.28);
  background: rgba(255, 255, 255, 0.12);
  color: #fff;
}
.canvas-image-editor__tool-options input[type="number"] {
  width: 70px;
}
.canvas-image-editor__tool-options input[type="range"] {
  width: 84px;
  accent-color: #f1f1f1;
}
.canvas-image-editor__tool-options .canvas-image-editor__text-input {
  width: 170px;
}
.canvas-image-editor__tool-options .canvas-image-editor__swatch {
  --swatch: #fff;
  width: 19px;
  height: 19px;
  min-width: 19px;
  padding: 0;
  border: 2px solid transparent;
  border-radius: 50%;
  background: var(--swatch);
  box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.15);
}
.canvas-image-editor__tool-options .canvas-image-editor__swatch.is-active {
  border-color: #fff;
  box-shadow: 0 0 0 2px #626262;
}
.canvas-image-editor__footer-actions {
  gap: 10px;
}
.canvas-image-editor__footer-actions button {
  min-width: 70px;
  height: 40px;
  padding: 0 16px;
  border-radius: 999px;
  background: transparent;
  font-size: 14px;
}
.canvas-image-editor__footer-actions button.is-primary {
  min-width: 68px;
  background: #fafafa;
  color: #0a0a0a;
}
@media (max-width: 1100px) {
  .canvas-image-editor {
    inset: 2vh 2vw;
  }
  .canvas-image-editor__heading small,
  .canvas-image-editor__shortcuts {
    display: none;
  }
  .canvas-image-editor__header-actions nav button {
    padding: 0 7px;
    font-size: 12px;
  }
  .canvas-image-editor__tool-options {
    max-width: 55%;
    overflow-x: auto;
  }
}
@media (max-width: 1400px) {
  .canvas-image-editor__shortcuts {
    display: none;
  }
}
@media (max-width: 760px) {
  .canvas-image-editor {
    inset: 0;
    border-radius: 0;
  }
  .canvas-image-editor__header {
    min-height: 64px;
    padding: 0 12px;
  }
  .canvas-image-editor__header-actions nav {
    display: none;
  }
  .canvas-image-editor__body {
    grid-template-columns: 76px minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr);
  }
  .canvas-image-editor__tools {
    grid-column: 1;
    grid-row: 1;
  }
  .canvas-image-editor__stage {
    grid-column: 2;
    grid-row: 1;
    padding: 12px;
  }
  .canvas-image-editor__tool-options {
    position: static;
    max-width: 46vw;
    transform: none;
    overflow-x: auto;
  }
  .canvas-image-editor__footer {
    gap: 8px;
    padding: 0 10px;
  }
  .canvas-image-editor__footer-left > strong {
    display: none;
  }
}
</style>
