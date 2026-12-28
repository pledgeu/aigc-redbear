import { ref } from "vue";

export type CanvasNodeQuote = { quoted_point: number; expires_at: string };

/** Quotes are scoped to the execution input fingerprint, never a result's receipt. */
export const createCanvasNodeQuote = (
  request: (payload: any, signal: AbortSignal) => Promise<CanvasNodeQuote>,
) => {
  const state = ref<{ key: string; quote?: CanvasNodeQuote; error?: string }>({
    key: "",
  });
  let controller: AbortController | undefined;
  let pending: { key: string; promise: Promise<CanvasNodeQuote> } | undefined;
  let disposed = false;
  let expiryTimer: ReturnType<typeof setTimeout> | undefined;

  const current = (key: string) =>
    state.value.key === key &&
    state.value.quote &&
    Date.parse(state.value.quote.expires_at) > Date.now() + 2_000
      ? state.value.quote
      : undefined;

  const load = (key: string, payload: any): Promise<CanvasNodeQuote> => {
    const saved = current(key);
    if (saved) return Promise.resolve(saved);
    if (pending?.key === key) return pending.promise;
    controller?.abort();
    clearTimeout(expiryTimer);
    controller = new AbortController();
    state.value = { key };
    const active = controller;
    const promise = request(payload, active.signal)
      .then((quote) => {
        if (
          !Number.isSafeInteger(quote.quoted_point) ||
          quote.quoted_point < 0 ||
          !(Date.parse(quote.expires_at) > Date.now())
        )
          throw new Error("报价已失效，请重试");
        if (!disposed && !active.signal.aborted) {
          state.value = { key, quote };
          expiryTimer = setTimeout(
            () => {
              if (state.value.key === key) state.value = { ...state.value };
            },
            Math.min(
              2_147_483_647,
              Math.max(0, Date.parse(quote.expires_at) - Date.now() - 1_950),
            ),
          );
        }
        return quote;
      })
      .catch((error) => {
        if (!disposed && !active.signal.aborted)
          state.value = { key, error: error.message || "报价暂时不可用" };
        throw error;
      })
      .finally(() => {
        if (pending?.promise === promise) pending = undefined;
      });
    pending = { key, promise };
    return promise;
  };
  const invalidate = () => {
    clearTimeout(expiryTimer);
    controller?.abort();
    pending = undefined;
    state.value = { key: "" };
  };
  const dispose = () => {
    disposed = true;
    invalidate();
  };
  return { state, current, load, invalidate, dispose };
};
