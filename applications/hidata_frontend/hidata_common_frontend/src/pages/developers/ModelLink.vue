<template>
  <a v-if="isTextModel(model)" :href="TEXT_MODELS_URL"><slot /></a>
  <RouterLink
    v-else
    :to="
      go('developer-model', { modelId: model.id }, api ? { tab: 'api' } : {})
    "
    ><slot
  /></RouterLink>
</template>

<script setup lang="ts">
import type { Model } from "./api";
import { isTextModel, TEXT_MODELS_URL } from "./model-access";
import { useWorkspace } from "./workspace";
defineProps<{ model: Model; api?: boolean }>();
const { go } = useWorkspace();
</script>
