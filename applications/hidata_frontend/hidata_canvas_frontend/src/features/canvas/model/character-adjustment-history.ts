import { computed, onBeforeUnmount, ref, watch, type Ref } from "vue";
import type { CharacterDraft } from "./character-studio";

/** Coalesce a slider drag or typing burst into one undo step. */
export function useCharacterAdjustmentHistory(draft: Ref<CharacterDraft>) {
  const keys = [
    "values",
    "selections",
    "detail",
    "referenceUrl",
    "frame",
    "gender",
    "age",
    "description",
  ] as const;
  const signature = computed(() =>
    JSON.stringify(
      Object.fromEntries(keys.map((key) => [key, draft.value[key]])),
    ),
  );
  const history = ref([signature.value]);
  const index = ref(0);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let restoring = false;
  const clearTimer = () => {
    clearTimeout(timer);
    timer = undefined;
  };
  function commit() {
    clearTimer();
    if (signature.value === history.value[index.value]) return;
    history.value = history.value.slice(0, index.value + 1);
    history.value.push(signature.value);
    if (history.value.length > 80) history.value.shift();
    index.value = history.value.length - 1;
  }
  watch(
    signature,
    () => {
      if (restoring) return;
      clearTimer();
      timer = setTimeout(commit, 300);
    },
    { flush: "sync" },
  );
  function reset() {
    clearTimer();
    history.value = [signature.value];
    index.value = 0;
  }
  function restore(next: number) {
    if (!history.value[next]) return;
    clearTimer();
    restoring = true;
    Object.assign(draft.value, JSON.parse(history.value[next]!));
    index.value = next;
    restoring = false;
  }
  const canUndo = computed(
    () => index.value > 0 || signature.value !== history.value[index.value],
  );
  const canRedo = computed(
    () =>
      signature.value === history.value[index.value] &&
      index.value < history.value.length - 1,
  );
  const undo = () => {
    commit();
    if (index.value > 0) restore(index.value - 1);
  };
  const redo = () => {
    if (canRedo.value) restore(index.value + 1);
  };
  onBeforeUnmount(clearTimer);
  return { canUndo, canRedo, undo, redo, reset };
}
