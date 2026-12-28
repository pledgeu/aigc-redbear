<template>
  <RouterView :key="$route.path + ':' + String($route.query.canvas || '')" />
  <RoseThreeLoading :visible="routeLoadingState.active" />
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted } from "vue";
import { useRouter } from "vue-router";
import { startAuthSessionMonitor } from "@/shared/api/auth";
import {
  routeLoadingState,
  showRouteLoading,
} from "@/shared/lib/route-loading";
import RoseThreeLoading from "@/shared/ui/rose-three-loading/RoseThreeLoading.vue";

const router = useRouter();
let stopAuthMonitor: (() => void) | null = null;

function shouldHandleLink(anchor: HTMLAnchorElement) {
  if (anchor.target || anchor.hasAttribute("download")) return false;

  const url = new URL(anchor.href);
  if (url.origin !== window.location.origin) return false;
  if (url.pathname === "/") return false;
  if (
    url.pathname === window.location.pathname &&
    url.search === window.location.search
  )
    return false;

  return true;
}

function handleDocumentClick(event: MouseEvent) {
  if (
    event.defaultPrevented ||
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey
  )
    return;

  const target = event.target;
  if (!(target instanceof Element)) return;

  const anchor = target.closest("a[href]");
  if (!(anchor instanceof HTMLAnchorElement) || !shouldHandleLink(anchor))
    return;

  showRouteLoading();
}

onMounted(() => {
  document.getElementById("initial-rose-loading")?.remove();
  document.addEventListener("click", handleDocumentClick, true);
  stopAuthMonitor = startAuthSessionMonitor(() =>
    Boolean(router.currentRoute.value.meta.requiresAuth),
  );
});

onBeforeUnmount(() => {
  document.removeEventListener("click", handleDocumentClick, true);
  stopAuthMonitor?.();
});
</script>
