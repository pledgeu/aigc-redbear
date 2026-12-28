<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import {
  ArrowLeft,
  ArrowRight,
  Download,
  FolderOpened,
  Grid,
  Plus,
  Search,
  User,
  Tickets,
  Operation,
} from "@element-plus/icons-vue";
import type { CanvasNode } from "../../../entities/canvas/model/types";
import {
  characterPresets,
  characterRegions,
  type CharacterPreset,
} from "../../../features/canvas/model/character-studio";
import { characterLibraryRecords } from "../../../features/canvas/model/character-library";
import { getNodeCanvasThumbnailUrl } from "../../../features/canvas/model/media-presentation";
import mannequin from "./artwork/character-mannequin.webp";
const props = defineProps<{
  nodes: CanvasNode[];
  disabled: boolean;
  removeFromLibrary: (ids: string[]) => Promise<void>;
}>();
const emit = defineEmits<{
  close: [];
  create: [];
  local: [];
  assets: [];
  node: [node: CanvasNode, add: boolean];
  preset: [preset: CharacterPreset, add: boolean];
}>();
const tab = ref<"mine" | "official">("mine");
const query = ref(""),
  gender = ref(""),
  age = ref(""),
  region = ref("");
const searchOpen = ref(false),
  grid = ref(false),
  menu = ref<"" | "create" | "import">("");
const activeId = ref("new"),
  rail = ref<HTMLElement>(),
  footer = ref<HTMLElement>(),
  trigger = ref<HTMLButtonElement>(),
  search = ref<HTMLInputElement>();
const multi = ref(false),
  checked = ref<string[]>([]),
  confirming = ref(false),
  removing = ref(false),
  removeError = ref("");
function toggleMulti() {
  if (removing.value) return;
  multi.value = !multi.value;
  grid.value = multi.value;
  tab.value = "mine";
  checked.value = [];
  confirming.value = false;
  removeError.value = "";
  menu.value = "";
}
async function removeSelected() {
  if (removing.value || props.disabled || !checked.value.length) return;
  removing.value = true;
  try {
    await props.removeFromLibrary(checked.value);
    removing.value = false;
    toggleMulti();
  } catch (e) {
    removeError.value = e instanceof Error ? e.message : "角色移除失败";
    confirming.value = false;
  } finally {
    removing.value = false;
  }
}
type Card = {
  id: string;
  name: string;
  image: string;
  gender?: string;
  age?: string;
  region?: string;
  description?: string;
  node?: CanvasNode;
  preset?: CharacterPreset;
};
const createCard: Card = { id: "new", name: "创建新角色", image: mannequin };
const presets: Card[] = characterPresets.map((p) => ({
  ...p,
  id: p.image,
  preset: p,
}));
const cards = computed(() => {
  const mine: Card[] = characterLibraryRecords(props.nodes).map((node) => ({
    ...node.data?.characterStudio?.draft,
    id: node.id,
    name: node.name,
    image: getNodeCanvasThumbnailUrl(node),
    node,
  }));
  const list =
    tab.value === "official"
      ? presets
      : [...(multi.value ? [] : [createCard]), ...mine, ...presets];
  return list.filter(
    (c) =>
      (!query.value ||
        (c.name + " " + (c.description || "")).includes(query.value.trim())) &&
      (!gender.value || c.gender === gender.value) &&
      (!age.value || c.age === age.value) &&
      (!region.value || (c.region || "未指定") === region.value),
  );
});
const current = computed(
  () => cards.value.find((c) => c.id === activeId.value) || cards.value[0],
);
const activeIndex = computed(() =>
  cards.value.findIndex((c) => c === current.value),
);
function align() {
  const el = rail.value,
    card = el?.children[activeIndex.value] as HTMLElement | undefined;
  if (el && card && !grid.value)
    el.scrollTo({
      left: card.offsetLeft - (el.clientWidth - card.clientWidth) / 2,
      behavior: "instant",
    });
}
watch([tab, gender, age, region, query], () => {
  activeId.value = cards.value[0]?.id || "";
  menu.value = "";
  checked.value = [];
  confirming.value = false;
});
watch(
  [current, grid],
  async () => {
    await nextTick();
    align();
  },
  { immediate: true },
);
function selectCentered() {
  const el = rail.value;
  if (!el || grid.value || !el.clientWidth) return;
  const center = el.scrollLeft + el.clientWidth / 2;
  const nearest = [...el.children].reduce(
    (best, item, i) => {
      const card = item as HTMLElement;
      const distance = Math.abs(
        card.offsetLeft + card.offsetWidth / 2 - center,
      );
      return distance < best.distance ? { distance, i } : best;
    },
    { distance: Infinity, i: 0 },
  );
  const card = cards.value[nearest.i];
  if (card) activeId.value = card.id;
}
const selectable = computed(() =>
  cards.value
    .filter((c) => c.node)
    .map((c) => String(c.node!.data!.characterStudio.draft.id)),
);
function select(card: Card) {
  if (multi.value) {
    if (!card.node || removing.value || confirming.value) return;
    const id = String(card.node.data!.characterStudio.draft.id);
    checked.value = checked.value.includes(id)
      ? checked.value.filter((v) => v !== id)
      : [...checked.value, id];
    return;
  }
  activeId.value = card.id;
  menu.value = "";
}
function step(delta: number) {
  const card = cards.value[activeIndex.value + delta];
  if (card) select(card);
}
function openSelected(add = false) {
  const c = current.value;
  if (!c || props.disabled) return;
  menu.value = "";
  if (c.preset) emit("preset", c.preset, add);
  else if (c.node) emit("node", c.node, add);
  else menu.value = "create";
}
function toggleCreate() {
  menu.value = menu.value ? "" : "create";
}
function escape(event: KeyboardEvent) {
  if (multi.value) {
    event.stopPropagation();
    if (confirming.value) confirming.value = false;
    else toggleMulti();
    return;
  }
  if (!menu.value) return;
  event.stopPropagation();
  menu.value = menu.value === "import" ? "create" : "";
  trigger.value?.focus();
}
function dismiss(event: PointerEvent) {
  if (!footer.value?.contains(event.target as Node)) menu.value = "";
}
async function toggleSearch() {
  searchOpen.value = !searchOpen.value;
  if (searchOpen.value) {
    await nextTick();
    search.value?.focus();
  } else query.value = "";
}
</script>
<template>
  <div class="role-gallery" @pointerdown="dismiss" @keydown.esc="escape">
    <header class="role-gallery__header">
      <div class="role-tabs" role="tablist" aria-label="角色库">
        <button
          role="tab"
          :aria-selected="tab === 'mine'"
          @click="tab = 'mine'"
        >
          我的角色库</button
        ><i></i>
        <button
          role="tab"
          :disabled="multi"
          :aria-selected="tab === 'official'"
          @click="tab = 'official'"
        >
          官方角色库
        </button>
      </div>
      <button
        class="role-close"
        aria-label="关闭角色造型室"
        @click="emit('close')"
      >
        ×
      </button>
    </header>
    <div class="role-gallery__filters">
      <select v-model="gender" aria-label="筛选性别">
        <option value="">性别</option>
        <option>女性</option>
        <option>男性</option>
        <option>不指定</option>
      </select>
      <select v-model="age" aria-label="筛选年龄段">
        <option value="">年龄段</option>
        <option v-for="v in ['青年', '中年', '老年', '儿童']" :key="v">
          {{ v }}
        </option>
      </select>
      <select v-model="region" aria-label="筛选文化区域">
        <option value="">文化区域</option>
        <option v-for="r in characterRegions" :key="r">{{ r }}</option>
        <option>未指定</option>
      </select>
      <button
        aria-label="搜索角色名称或描述"
        :aria-expanded="searchOpen"
        @click="toggleSearch"
      >
        <Search />
      </button>
      <input
        v-if="searchOpen"
        ref="search"
        v-model="query"
        type="search"
        placeholder="搜索角色名称或描述"
        aria-label="搜索角色"
      />
      <button
        class="role-multi"
        :aria-label="multi ? '退出多选' : '多选'"
        :aria-pressed="multi"
        :disabled="disabled || removing"
        @click="toggleMulti"
      >
        <Operation />
      </button>
      <div class="role-gallery__views">
        <button
          aria-label="列表模式"
          :disabled="multi"
          :aria-pressed="!grid"
          @click="grid = false"
        >
          <Tickets /></button
        ><button
          aria-label="宫格模式"
          :aria-pressed="grid"
          @click="grid = true"
        >
          <Grid />
        </button>
      </div>
    </div>
    <div v-if="cards.length" class="role-gallery__stage">
      <div
        ref="rail"
        class="role-rail"
        @scrollend="selectCentered"
        :class="{ grid }"
        @keydown.left.prevent="step(-1)"
        @keydown.right.prevent="step(1)"
      >
        <button
          v-for="c in cards"
          :key="c.id"
          :aria-label="c.name"
          :disabled="multi && (!c.node || removing || confirming)"
          :aria-pressed="
            multi
              ? checked.includes(c.node?.data?.characterStudio?.draft?.id)
              : current?.id === c.id
          "
          class="role-card"
          :class="{ mannequin: c.id === 'new' }"
          :data-preset="c.preset?.image.split('/').pop()"
          @click="
            select(c);
            if (c.id === 'new') menu = 'create';
          "
          @dblclick="!multi && openSelected()"
        >
          <img v-if="c.image" :src="c.image" alt="" draggable="false" /><User
            v-else
          />
          <span>{{ c.name }}</span>
        </button>
      </div>
      <template v-if="!grid"
        ><button
          v-if="activeIndex > 0"
          class="role-prev"
          aria-label="上一个角色"
          @click="step(-1)"
        >
          <ArrowLeft /></button
        ><button
          v-if="activeIndex < cards.length - 1"
          class="role-next"
          aria-label="下一个角色"
          @click="step(1)"
        >
          <ArrowRight /></button
      ></template>
    </div>
    <div v-else class="role-empty">没有符合条件的角色</div>
    <footer ref="footer" class="role-gallery__footer">
      <template v-if="multi">
        <template v-if="confirming"
          ><span>从角色库移除选中的 {{ checked.length }} 个角色？</span
          ><button :disabled="removing" @click="confirming = false">取消</button
          ><button
            class="character-button"
            :disabled="removing"
            @click="removeSelected"
          >
            确认移除
          </button></template
        >
        <template v-else
          ><label
            ><input
              type="checkbox"
              :checked="
                !!selectable.length && checked.length === selectable.length
              "
              :disabled="!selectable.length"
              @change="
                checked =
                  checked.length === selectable.length ? [] : [...selectable]
              "
            />全选</label
          ><button
            class="character-button"
            :disabled="disabled || !checked.length"
            @click="confirming = true"
          >
            删除角色</button
          ><span v-if="removeError" role="alert">{{
            removeError
          }}</span></template
        >
      </template>
      <div v-else class="role-menu-anchor">
        <button
          ref="trigger"
          class="role-primary"
          :disabled="disabled"
          :aria-expanded="!!menu"
          @click="toggleCreate"
        >
          <Plus />创建新角色
        </button>
        <div v-if="menu" class="role-menu">
          <div class="role-menu__column">
            <button
              :disabled="disabled"
              @pointerenter="menu = 'create'"
              @click="
                menu = '';
                emit('create');
              "
            >
              <User />生成新角色
            </button>
            <button
              :disabled="disabled"
              :aria-expanded="menu === 'import'"
              @pointerenter="menu = 'import'"
              @click="menu = 'import'"
              @keydown.right.prevent="menu = 'import'"
            >
              <Download />导入已有角色 <ArrowRight />
            </button>
          </div>
          <div v-if="menu === 'import'" class="role-menu__column">
            <button
              :disabled="disabled"
              @click="
                menu = '';
                emit('local');
              "
            >
              <Download />从本地导入
            </button>
            <button
              :disabled="disabled"
              @click="
                menu = '';
                emit('assets');
              "
            >
              <FolderOpened />从我的资产导入
            </button>
          </div>
        </div>
      </div>
      <template v-if="!multi && current && current.id !== 'new'"
        ><button
          class="character-button"
          :disabled="
            disabled ||
            (current.node &&
              ['failed', 'running', 'uploading'].includes(current.node.status))
          "
          @click="openSelected(true)"
        >
          添加到画布</button
        ><button
          class="character-button"
          :disabled="disabled"
          @click="openSelected()"
        >
          编辑角色
        </button></template
      >
    </footer>
  </div>
</template>
