<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      class="motion-dialog"
      aria-label="运镜库"
      @cancel.prevent="$emit('close')"
      @click.self="$emit('close')"
      @pointerdown.stop
      @mousedown.stop
      @keydown.stop
      @wheel.stop
    >
      <section class="motion-library">
        <header>
          <nav aria-label="运镜库分类">
            <button
              v-for="item in tabs"
              :key="item.id"
              type="button"
              :class="{ active: tab === item.id }"
              @click="tab = item.id"
            >
              {{ item.name }}
            </button>
          </nav>
          <label class="motion-search"
            ><span>⌕</span
            ><input
              v-model="query"
              placeholder="搜索运镜名称"
              aria-label="搜索运镜名称"
            /><button
              v-if="query"
              type="button"
              aria-label="清空搜索"
              @click="query = ''"
            >
              ×
            </button></label
          ><button
            class="motion-close"
            type="button"
            aria-label="关闭运镜库"
            @click="$emit('close')"
          >
            ×
          </button>
        </header>
        <div class="motion-filter">
          <button
            v-for="item in categories"
            :key="item"
            type="button"
            :class="{ active: category === item }"
            @click="category = item"
          >
            {{ item }}</button
          ><span>{{ filtered.length }} 种运镜</span
          ><button
            v-if="tab === 'mine'"
            type="button"
            :disabled="readonly"
            @click="edit()"
          >
            ＋ 新建运镜
          </button>
        </div>
        <form v-if="editing" class="motion-edit" @submit.prevent="saveCustom">
          <h3>{{ editing.id ? "编辑运镜" : "新建运镜" }}</h3>
          <label
            >运镜名称<input
              v-model="editing.name"
              required
              maxlength="40"
              placeholder="为运镜命名" /></label
          ><label
            >运镜提示词<textarea
              v-model="editing.prompt"
              required
              maxlength="2000"
              rows="3"
              placeholder="描述机位、轨迹、方向和节奏"
            ></textarea></label
          ><label
            >预览图（可选，JPG / PNG / WebP，最多 2 MB）<input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              @change="uploadPreview" /></label
          ><img
            v-if="editing.image"
            :src="editing.image"
            alt="自定义运镜预览"
          />
          <div>
            <button type="button" @click="editing = null">取消</button
            ><button type="submit">保存运镜</button>
          </div>
        </form>
        <div class="motion-grid" tabindex="0" aria-label="运镜预览列表">
          <article
            v-for="motion in filtered"
            :key="motion.id"
            class="motion-card"
            :class="{ selected: selected?.id === motion.id }"
          >
            <button
              class="motion-preview"
              type="button"
              :aria-label="'选择运镜：' + motion.name"
              :aria-pressed="selected?.id === motion.id"
              @click="$emit('apply', motion)"
              @mouseenter="
                activePreviewId = motion.id;
                selected = motion;
              "
              @mouseleave="activePreviewId = ''"
              @focus="
                activePreviewId = motion.id;
                selected = motion;
              "
              @blur="activePreviewId = ''"
            >
              <img
                v-if="motion.image"
                :src="motion.image"
                :alt="motion.name"
                loading="lazy"
              /><span
                v-else-if="motion.category === '自定义'"
                class="motion-custom-cover"
                >◎<small>{{ motion.name }}</small></span
              ><CameraMotionPreview
                v-else
                :id="motion.id"
                :name="motion.name"
                :active="activePreviewId === motion.id"
              />

            </button>
            <button
              class="motion-favorite"
              type="button"
              :aria-label="
                (favorites.includes(motion.id) ? '取消收藏：' : '收藏：') +
                motion.name
              "
              :aria-pressed="favorites.includes(motion.id)"
              :disabled="readonly"
              @click="toggleFavorite(motion.id)"
            >
              {{ favorites.includes(motion.id) ? "★" : "☆" }}
            </button>
            <div class="motion-name">
              <button type="button" @click="$emit('apply', motion)">
                {{ motion.name }}</button
              ><template v-if="tab === 'mine'"
                ><button
                  type="button"
                  :disabled="readonly"
                  :aria-label="'编辑：' + motion.name"
                  @click="edit(motion)"
                >
                  ✎</button
                ><button
                  type="button"
                  :disabled="readonly"
                  :aria-label="'删除：' + motion.name"
                  @click="remove(motion)"
                >
                  ×
                </button></template
              >
            </div>
          </article>
          <p v-if="!filtered.length" class="motion-empty">
            {{
              query
                ? "没有找到匹配的运镜，试试其他关键词。"
                : tab === "favorites"
                  ? "还没有收藏，点击预览卡片上的星标即可收藏。"
                  : "还没有自定义运镜，点击“新建运镜”开始创建。"
            }}
          </p>
        </div>
        <footer>
          <div>
            <strong>{{ selected?.name || "选择一种运镜" }}</strong>
            <p>{{ selected?.prompt || "悬停或聚焦卡片预览运镜，点击应用到当前节点。" }}</p>
            <small
              >收藏与自定义运镜保存在当前浏览器，按账号区分。预览为示意，实际效果由生成模型决定。</small
            >
            <p v-if="error" class="motion-error" role="alert">{{ error }}</p>
          </div>
          <button
            type="button"
            class="motion-apply"
            :disabled="!selected || readonly"
            @click="selected && $emit('apply', selected)"
          >
            应用运镜 →
          </button>
        </footer>
      </section>
    </dialog>
  </Teleport>
</template>
<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from "vue";
import CameraMotionPreview from "./CameraMotionPreview.vue";
import {
  cameraMotions,
  type CameraMotion,
} from "../../../features/canvas/model/camera-motion";
const props = defineProps<{ storageKey: string; readonly: boolean }>();
const emit = defineEmits<{ close: []; apply: [motion: CameraMotion] }>();
const dialog = ref<HTMLDialogElement>(),
  query = ref(""),
  category = ref("全部"),
  tab = ref("all"),
  error = ref("");
const favorites = ref<string[]>([]),
  custom = ref<CameraMotion[]>([]),
  selected = ref<CameraMotion | null>(null);
const editing = ref<{
  id: string;
  name: string;
  prompt: string;
  image?: string;
} | null>(null);
const tabs = [
  { id: "all", name: "运镜广场" },
  { id: "favorites", name: "我的收藏" },
  { id: "mine", name: "我的运镜" },
];
const categories = [
  "全部",
  ...new Set(cameraMotions.map((item) => item.category)),
  "自定义",
];
const activePreviewId = ref("");
const filtered = computed(() =>
  (tab.value === "mine"
    ? custom.value
    : tab.value === "favorites"
      ? [...cameraMotions, ...custom.value].filter((item) =>
          favorites.value.includes(item.id),
        )
      : cameraMotions
  ).filter(
    (item) =>
      (category.value === "全部" || category.value === item.category) &&
      `${item.name} ${item.prompt}`
        .toLowerCase()
        .includes(query.value.trim().toLowerCase()),
  ),
);
onMounted(() => {
  try {
    const saved = JSON.parse(localStorage.getItem(props.storageKey) || "{}");
    favorites.value = Array.isArray(saved.favorites)
      ? saved.favorites.filter((id: unknown) => typeof id === "string")
      : [];
    custom.value = Array.isArray(saved.custom)
      ? saved.custom
          .filter(
            (item: CameraMotion) =>
              item &&
              typeof item.id === "string" &&
              typeof item.name === "string" &&
              typeof item.prompt === "string",
          )
          .map((item: CameraMotion) => ({
            ...item,
            category: "自定义",
            image: /^data:image\/(png|jpeg|webp);base64,/.test(item.image || "")
              ? item.image
              : undefined,
          }))
      : [];
  } catch {
    error.value = "本地运镜记录读取失败，可继续使用预设运镜。";
  }
  dialog.value?.showModal();
});
onBeforeUnmount(() => dialog.value?.close());
function persist() {
  try {
    localStorage.setItem(
      props.storageKey,
      JSON.stringify({ favorites: favorites.value, custom: custom.value }),
    );
    error.value = "";
  } catch {
    error.value = "浏览器存储空间不足，本次修改尚未保存。";
  }
}
function toggleFavorite(id: string) {
  if (props.readonly) return;
  favorites.value = favorites.value.includes(id)
    ? favorites.value.filter((item) => item !== id)
    : [...favorites.value, id];
  persist();
}
function edit(motion?: CameraMotion) {
  if (props.readonly) return;
  editing.value = {
    id: motion?.id || "",
    name: motion?.name || "",
    prompt: motion?.prompt || "",
    image: motion?.image,
  };
  error.value = "";
}
function saveCustom() {
  if (!editing.value || props.readonly) return;
  const draft = editing.value;
  if (!draft.name.trim() || !draft.prompt.trim()) {
    error.value = "请填写运镜名称和提示词。";
    return;
  }
  const motion: CameraMotion = {
    id: draft.id || `custom-${crypto.randomUUID()}`,
    name: draft.name.trim(),
    prompt: draft.prompt.trim(),
    preview: 1,
    category: "自定义",
    image: draft.image,
  };
  custom.value = [
    ...custom.value.filter((item) => item.id !== motion.id),
    motion,
  ];
  selected.value = motion;
  editing.value = null;
  tab.value = "mine";
  category.value = "全部";
  query.value = "";
  persist();
}
function remove(motion: CameraMotion) {
  if (props.readonly) return;
  custom.value = custom.value.filter((item) => item.id !== motion.id);
  favorites.value = favorites.value.filter((id) => id !== motion.id);
  if (selected.value?.id === motion.id) selected.value = null;
  persist();
}
function uploadPreview(event: Event) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0];
  if (!file || !editing.value) return;
  if (
    !["image/jpeg", "image/png", "image/webp"].includes(file.type) ||
    file.size > 2 * 1024 * 1024
  ) {
    error.value = "请选择 2 MB 以内的 JPG、PNG 或 WebP 图片。";
    input.value = "";
    return;
  }
  const draft = editing.value;
  const reader = new FileReader();
  reader.onload = () => {
    if (editing.value === draft) draft.image = String(reader.result);
  };
  reader.onerror = () => {
    error.value = "预览图读取失败，请重试。";
  };
  reader.readAsDataURL(file);
}
</script>
<style scoped>
.motion-dialog {
  padding: 0;
  border: 1px solid #454545;
  border-radius: 17px;
  background: #1e2024;
  color: #eee;
  width: min(1280px, 94vw);
  max-width: none;
  height: min(1000px, 88dvh);
  max-height: none;
  overflow: hidden;
  box-shadow: 0 30px 100px #0009;
}
.motion-dialog::backdrop {
  background: #000a;
  backdrop-filter: blur(3px);
}
.motion-library {
  display: flex;
  flex-direction: column;
  height: 100%;
  font:
    14px/1.5 system-ui,
    sans-serif;
}
button,
input,
textarea {
  font: inherit;
  color: inherit;
}
button {
  cursor: pointer;
  background: none;
  border: 0;
  border-radius: 8px;
  padding: 8px 12px;
}
button:hover {
  background: #ffffff12;
}
button:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
header {
  display: flex;
  align-items: center;
  gap: 18px;
  padding: 14px 20px;
  border-bottom: 1px solid #444;
}
nav {
  display: flex;
  gap: 12px;
  flex: none;
}
nav button {
  font-size: 15px;
  color: #b3b5bb;
  padding: 8px 13px;
}
nav button.active {
  background: #424242;
  color: white;
}
.motion-search {
  display: flex;
  align-items: center;
  background: #2b2e34;
  border-radius: 9px;
  padding: 8px 14px;
  flex: 1;
  gap: 10px;
}
.motion-search input {
  width: 100%;
  background: none;
  border: 0;
  outline: none;
  min-width: 40px;
}
.motion-search span {
  font-size: 26px;
  color: #aaa;
}
.motion-close {
  font-size: 30px;
  color: #aaa;
  margin-left: auto;
}
.motion-filter {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  padding: 12px 24px;
  color: #aaa;
  font-size: 12px;
}
.motion-filter button.active {
  color: white;
  background: #454545;
}
.motion-filter > span {
  margin-left: auto;
}
.motion-grid {
  overflow: auto;
  min-height: 0;
  flex: 1;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
  padding: 8px 24px 24px;
  align-content: start;
  scrollbar-width: thin;
  scrollbar-color: #666 transparent;
}
.motion-card {
  position: relative;
  min-width: 0;
}
.motion-preview {
  display: block;
  width: 100%;
  aspect-ratio: 8 / 5;
  padding: 0;
  border-radius: 10px;
  overflow: hidden;
  background: #171b20;
  position: relative;
  border: 2px solid transparent;
}
.selected .motion-preview {
  border-color: #bdb0e2;
}
.motion-preview img,
.motion-preview video {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.motion-favorite {
  position: absolute;
  top: 9px;
  right: 9px;
  border-radius: 50%;
  padding: 2px 7px;
  background: #0009;
  color: white;
  font-size: 20px;
}
.motion-favorite[aria-pressed="true"] {
  color: #ffe29c;
}
.motion-name {
  display: flex;
  align-items: center;
  justify-content: center;
}
.motion-name > button:first-child {
  font-size: 14px;
  font-weight: 550;
  text-align: left;
  flex: 1;
  padding: 7px 4px;
}
.motion-empty {
  grid-column: 1/-1;
  text-align: center;
  color: #aaa;
  padding: 70px 12px;
}
footer {
  display: flex;
  align-items: center;
  gap: 25px;
  padding: 16px 24px;
  border-top: 1px solid #444;
  background: #24262b;
}
footer > div {
  flex: 1;
  min-width: 0;
}
footer strong {
  font-size: 16px;
}
footer p {
  font-size: 12px;
  color: #ccc;
  margin: 5px 0;
}
footer small {
  font-size: 10px;
  color: #999;
}
.motion-apply {
  background: #eee;
  color: #171717;
  padding: 12px 22px;
  white-space: nowrap;
  font-weight: 600;
}
.motion-apply:hover {
  background: white;
}
.motion-edit {
  background: #333;
  padding: 14px 24px;
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 12px;
  max-height: 45%;
  overflow: auto;
}
.motion-edit h3 {
  width: 100%;
  margin: 0;
}
.motion-edit label {
  display: grid;
  gap: 5px;
  flex: 1;
  font-size: 12px;
  min-width: 180px;
}
.motion-edit input,
.motion-edit textarea {
  background: #222;
  border: 1px solid #666;
  border-radius: 6px;
  padding: 8px;
}
.motion-edit img {
  width: 70px;
  height: 70px;
  object-fit: cover;
}
.motion-edit button {
  background: #555;
}
.motion-custom-cover {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  background: linear-gradient(135deg, #24313f, #443b53);
  font-size: 60px;
}
.motion-custom-cover small {
  font-size: 16px;
}
.motion-error {
  color: #ffb1a5;
}
@media (max-width: 800px) {
  header {
    gap: 8px;
    padding: 12px;
    flex-wrap: wrap;
  }
  nav {
    gap: 0;
  }
  nav button {
    font-size: 14px;
    padding: 8px;
  }
  .motion-search {
    order: 2;
    flex-basis: 100%;
  }
  .motion-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    padding: 8px 12px;
  }
  .motion-filter {
    padding: 8px 12px;
  }
  footer {
    padding: 12px;
    gap: 10px;
  }
  .motion-apply {
    padding: 10px;
  }
  .motion-dialog {
    width: 96vw;
    height: 94dvh;
  }
}
</style>
