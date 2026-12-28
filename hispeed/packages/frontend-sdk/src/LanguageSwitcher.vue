<template>
  <div ref="root" class="hidata-language-switcher" data-i18n-skip @focusout="onFocusOut">
    <button
      ref="trigger"
      type="button"
      class="hidata-language-switcher__trigger"
      role="combobox"
      aria-label="Language / 语言"
      aria-haspopup="listbox"
      :aria-controls="listId"
      :aria-expanded="open"
      :aria-activedescendant="open ? optionId(activeIndex) : undefined"
      :data-locale="locale"
      @click.stop="toggle"
      @keydown="onKeydown"
    >
      <svg class="hidata-language-switcher__globe" viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="9" />
        <path d="M3 12h18M12 3c2.6 2.5 4 5.6 4 9s-1.4 6.5-4 9c-2.6-2.5-4-5.6-4-9s1.4-6.5 4-9Z" />
      </svg>
      <span class="hidata-language-switcher__value" :lang="locale">{{ selected.label }}</span>
      <svg class="hidata-language-switcher__chevron" :class="{ 'is-open': open }" viewBox="0 0 16 16" aria-hidden="true">
        <path d="m4 6 4 4 4-4" />
      </svg>
    </button>
    <Transition name="hidata-language-menu">
      <section v-if="open" class="hidata-language-switcher__panel" @click.stop>
        <div :id="`${listId}-label`" class="hidata-language-switcher__heading">{{ headings[locale] }}</div>
        <ul :id="listId" class="hidata-language-switcher__list" role="listbox" :aria-labelledby="`${listId}-label`">
          <li
            v-for="(option, index) in localeOptions"
            :id="optionId(index)"
            :key="option.value"
            class="hidata-language-switcher__option"
            :class="{ 'is-selected': option.value === locale, 'is-active': index === activeIndex }"
            role="option"
            :aria-selected="option.value === locale"
            :data-active="index === activeIndex"
            :data-locale="option.value"
            @pointermove="activeIndex = index"
            @mousedown.prevent
            @click="choose(option.value)"
          >
            <span class="hidata-language-switcher__code" aria-hidden="true">{{ option.value.slice(0, 2).toUpperCase() }}</span>
            <span class="hidata-language-switcher__name" :lang="option.value">{{ option.label }}</span>
            <svg v-if="option.value === locale" class="hidata-language-switcher__check" viewBox="0 0 20 20" aria-hidden="true">
              <path d="m5 10 3.2 3.2L15 6.5" />
            </svg>
          </li>
        </ul>
      </section>
    </Transition>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId } from "vue";
import {
  getLocale,
  LOCALE_CHANGE_EVENT,
  localeOptions,
  normalizeLocale,
  setLocale,
  type FrontendLocale,
} from "./localization";

const root = ref<HTMLElement>();
const trigger = ref<HTMLButtonElement>();
const locale = ref(getLocale());
const open = ref(false);
const activeIndex = ref(0);
const listId = `hidata-languages-${useId()}`;
const selected = computed(() => localeOptions.find((option) => option.value === locale.value)!);
const headings: Record<FrontendLocale, string> = {
  "zh-CN": "界面语言",
  "en-US": "Display language",
  "ja-JP": "表示言語",
  "ko-KR": "표시 언어",
  "id-ID": "Bahasa tampilan",
  "th-TH": "ภาษาที่แสดง",
};
const optionId = (index: number) => `${listId}-${index}`;
let search = "";
let lastKeyTime = 0;

function revealActive() {
  void nextTick(() => root.value?.querySelector('[data-active="true"]')?.scrollIntoView({ block: "nearest" }));
}
function show() {
  activeIndex.value = localeOptions.findIndex((option) => option.value === locale.value);
  search = "";
  open.value = true;
  revealActive();
}
function toggle() {
  if (open.value) open.value = false;
  else show();
}
function choose(value: FrontendLocale) {
  locale.value = value;
  open.value = false;
  setLocale(value);
  trigger.value?.focus({ preventScroll: true });
}
function onKeydown(event: KeyboardEvent) {
  const { key } = event;
  if (key === "Tab" || key === "Escape") {
    if (key === "Escape" && open.value) event.preventDefault();
    open.value = false;
    return;
  }
  if (["ArrowDown", "ArrowUp", "Home", "End"].includes(key)) {
    event.preventDefault();
    const wasOpen = open.value;
    if (!wasOpen) show();
    if (key === "Home") activeIndex.value = 0;
    else if (key === "End") activeIndex.value = localeOptions.length - 1;
    else if (wasOpen) activeIndex.value = (activeIndex.value + (key === "ArrowDown" ? 1 : -1) + localeOptions.length) % localeOptions.length;
    revealActive();
  } else if (key === "Enter" || key === " ") {
    event.preventDefault();
    if (open.value) choose(localeOptions[activeIndex.value]!.value);
    else show();
  } else if (key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey && !event.isComposing) {
    event.preventDefault();
    if (!open.value) show();
    const now = Date.now();
    search = (now - lastKeyTime < 700 ? search : "") + key.toLocaleLowerCase();
    lastKeyTime = now;
    const index = localeOptions.findIndex((option) => option.label.toLocaleLowerCase().startsWith(search));
    if (index >= 0) activeIndex.value = index;
    revealActive();
  }
}
function onOutsidePointer(event: PointerEvent) {
  if (event.target instanceof Node && !root.value?.contains(event.target)) open.value = false;
}
function onFocusOut(event: FocusEvent) {
  if (!(event.relatedTarget instanceof Node) || !root.value?.contains(event.relatedTarget)) open.value = false;
}
function handleLocaleChange(event: Event) {
  const value = normalizeLocale((event as CustomEvent<string>).detail);
  if (value) {
    locale.value = value;
    if (open.value) {
      activeIndex.value = localeOptions.findIndex((option) => option.value === value);
      revealActive();
    }
  }
}
onMounted(() => {
  window.addEventListener(LOCALE_CHANGE_EVENT, handleLocaleChange);
  document.addEventListener("pointerdown", onOutsidePointer);
});
onBeforeUnmount(() => {
  window.removeEventListener(LOCALE_CHANGE_EVENT, handleLocaleChange);
  document.removeEventListener("pointerdown", onOutsidePointer);
});
</script>

<style>
.hidata-language-switcher {
  --language-surface: #fffffff5;
  --language-text: #24262d;
  --language-muted: #737680;
  --language-line: #22242b1a;
  --language-hover: #22242b08;
  --language-selected: #22242b0c;
  --language-accent: #5154b7;
  --language-shadow: 0 16px 48px #17192326, 0 2px 8px #1719230d;
  position: relative;
  display: inline-flex;
  color: var(--language-text);
  font-family: inherit;
  font-size: 13px;
  text-align: left;
}
.hidata-language-switcher .hidata-language-switcher__trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  min-width: 164px;
  min-height: 44px;
  padding: 10px 14px;
  border: 1px solid var(--language-line);
  border-radius: 14px;
  color: var(--language-text);
  background: var(--language-surface);
  box-shadow: 0 4px 20px #00000012, inset 0 1px #ffffff0a;
  backdrop-filter: blur(24px);
  font: inherit;
  cursor: pointer;
  transition: border-color .18s, box-shadow .18s;
}
.hidata-language-switcher .hidata-language-switcher__trigger:hover,
.hidata-language-switcher .hidata-language-switcher__trigger[aria-expanded='true'] { border-color: var(--language-muted); }
.hidata-language-switcher .hidata-language-switcher__trigger:focus-visible { outline: 2px solid var(--language-accent); outline-offset: 4px; }
.hidata-language-switcher__globe { width: 18px; height: 18px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.5; color: var(--language-muted); }
.hidata-language-switcher__value { flex: 1; white-space: nowrap; font-weight: 550; line-height: 1.5; }
.hidata-language-switcher__chevron { width: 14px; height: 14px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; color: var(--language-muted); transition: transform .18s; }
.hidata-language-switcher__chevron.is-open { transform: rotate(180deg); }
.hidata-language-switcher__panel {
  position: absolute;
  z-index: 1;
  right: 0;
  bottom: calc(100% + 10px);
  width: min(252px, calc(100vw - 32px));
  max-height: calc(100dvh - 112px);
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 8px;
  border: 1px solid var(--language-line);
  border-radius: 18px;
  background: var(--language-surface);
  box-shadow: var(--language-shadow);
  backdrop-filter: blur(28px);
  transform-origin: bottom right;
}
.hidata-language-switcher__heading { padding: 7px 10px 11px; color: var(--language-muted); font-size: 11px; line-height: 1.5; font-weight: 500; }
.hidata-language-switcher__list { display: grid; gap: 3px; margin: 0; padding: 0; list-style: none; }
.hidata-language-switcher__option { display: flex; align-items: center; gap: 12px; min-height: 44px; padding: 9px 10px; border: 1px solid transparent; border-radius: 11px; cursor: pointer; line-height: 1.5; transition: background-color .12s; }
.hidata-language-switcher__option.is-active { background: var(--language-hover); }
.hidata-language-switcher__option.is-selected { background: var(--language-selected); border-color: var(--language-line); }
.hidata-language-switcher__option.is-active:not(.is-selected) { box-shadow: inset 2px 0 var(--language-accent); }
.hidata-language-switcher__code { width: 27px; flex: none; color: var(--language-muted); font-size: 10px; font-weight: 550; letter-spacing: .05em; }
.hidata-language-switcher__name { flex: 1; white-space: nowrap; font-size: 13px; font-weight: 450; }
.hidata-language-switcher__check { width: 18px; height: 18px; flex: none; color: var(--language-accent); fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.hidata-language-menu-enter-active, .hidata-language-menu-leave-active { transition: opacity .14s, transform .14s; }
.hidata-language-menu-enter-from, .hidata-language-menu-leave-to { opacity: 0; transform: translateY(5px) scale(.98); }
@media (prefers-reduced-motion: reduce) {
  .hidata-language-switcher *, .hidata-language-menu-enter-active, .hidata-language-menu-leave-active { transition: none !important; }
}
</style>
