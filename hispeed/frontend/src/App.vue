<template>
  <RouterView />
</template>
<script setup lang="ts">
import { onMounted, onBeforeUnmount } from "vue";
import { useRoute } from "vue-router";
import { startAuthSessionMonitor } from "@/shared/api/auth";
const route = useRoute();
let stop: (() => void) | undefined;
onMounted(() => { stop = startAuthSessionMonitor(() => Boolean(route.meta.requiresAuth)); });
onBeforeUnmount(() => stop?.());
</script>
<style>html,body,#app{margin:0;min-height:100%;background:#101114;color:#eee;font-family:system-ui,sans-serif}*{box-sizing:border-box}</style>
