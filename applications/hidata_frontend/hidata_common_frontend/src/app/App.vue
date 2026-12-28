<template>
  <UnifiedWorkspaceNav v-if="showWorkspaceNav" />
  <div :class="{ 'workspace-nav-content': showWorkspaceNav }">
    <RouterView />
  </div>
  <RoseThreeLoading :visible="routeLoadingState.active" />
</template>

<script setup lang="ts">
import UnifiedWorkspaceNav from "@hidata/frontend-sdk/workspace-nav";
import { computed, onBeforeUnmount, onMounted } from "vue";
import { useRouter } from "vue-router";
import { startAuthSessionMonitor } from "@/shared/api/auth";
import { guestPreviewEnabled } from "@/shared/config/runtime";
import {
  routeLoadingState,
  showRouteLoading,
} from "@/shared/lib/route-loading";
import RoseThreeLoading from "@hidata/frontend-sdk/rose-three-loading";

const router = useRouter();
const showWorkspaceNav = computed(
  () =>
    router.currentRoute.value.name !== "public-models" &&
    !router.currentRoute.value.path.startsWith("/login/") &&
    !router.currentRoute.value.matched.some((entry) => entry.meta.hispeed === true) &&
    ![
      "/",
      "/home",
      "/group",
      "/login",
      "/official",
      "/payment",
      "/payment/result",
    ].includes(router.currentRoute.value.path) &&
    !/^\/showcase\/[^/]+\/replay\/?$/.test(router.currentRoute.value.path),
);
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
  stopAuthMonitor = startAuthSessionMonitor(
    () =>
      !guestPreviewEnabled &&
      Boolean(router.currentRoute.value.meta.requiresAuth),
  );
});

onBeforeUnmount(() => {
  document.removeEventListener("click", handleDocumentClick, true);
  stopAuthMonitor?.();
});
</script>

<style>
.workspace-nav-content {
  padding-top: 64px;
}
</style>
