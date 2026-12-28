import { readonly, reactive } from "vue";

// A slightly longer minimum prevents a white/black flash when a lazy route
// commits just before its first meaningful paint. Slow routes remain covered
// until the router actually finishes; this is only a minimum, not a delay.
const MIN_VISIBLE_MS = 420;

const state = reactive({
  active: false,
});

let visibleSince = 0;
let hideTimer = 0;

export const routeLoadingState = readonly(state);

export function showRouteLoading() {
  window.clearTimeout(hideTimer);

  if (!state.active) {
    visibleSince = performance.now();
    state.active = true;
  }
}

export function hideRouteLoading() {
  const elapsed = performance.now() - visibleSince;
  const delay = Math.max(0, MIN_VISIBLE_MS - elapsed);

  window.clearTimeout(hideTimer);
  hideTimer = window.setTimeout(() => {
    state.active = false;
  }, delay);
}

export function clearRouteLoading() {
  window.clearTimeout(hideTimer);
  state.active = false;
}
