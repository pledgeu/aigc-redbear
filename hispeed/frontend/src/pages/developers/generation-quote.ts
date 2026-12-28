import { ref, watch, type Ref } from "vue";
import { api, humanError, type GenerationInput, type Quote } from "./api";

/** Cancel stale debounces, requests and expiry timers together. */
export function useGenerationQuote(
  appId: Readonly<Ref<string | undefined>>,
  input: Readonly<Ref<GenerationInput>>,
  fingerprint: Readonly<Ref<string>>,
  ready: Readonly<Ref<boolean>>,
) {
  const quote = ref<Quote | null>(null);
  const quoteError = ref("");
  const quoteBusy = ref(false);
  const quoteRevision = ref(0);

  watch(
    [appId, fingerprint, ready, quoteRevision],
    ([app], _, clean) => {
      let current = true;
      let expiryTimer = 0;
      quote.value = null;
      quoteError.value = "";
      quoteBusy.value = !!(app && ready.value);
      const controller = new AbortController();
      const timer = window.setTimeout(async () => {
        if (!app || !ready.value) return;
        try {
          const result = await api.quote(app, input.value, controller.signal);
          if (current) {
            quote.value = result;
            const ms = Date.parse(result.expires_at) - Date.now();
            if (Number.isFinite(ms))
              expiryTimer = window.setTimeout(
                () => {
                  quote.value = null;
                  quoteError.value = "报价已过期。";
                },
                Math.max(ms, 0),
              );
          }
        } catch (e) {
          if (current) quoteError.value = humanError(e);
        } finally {
          if (current) quoteBusy.value = false;
        }
      }, 250);
      clean(() => {
        current = false;
        controller.abort();
        window.clearTimeout(timer);
        window.clearTimeout(expiryTimer);
      });
    },
    { immediate: true, flush: "sync" },
  );

  return { quote, quoteError, quoteBusy, quoteRevision };
}
