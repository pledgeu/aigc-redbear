<script setup lang="ts">
import { computed } from "vue";
import CanvasProcessViewer from "@/features/showcase/ui/CanvasProcessViewer.vue";
import { layoutCaseNodes, type CaseProcess } from "./caseProcess";
const props = defineProps<{
  process: CaseProcess;
  title: string;
  copying?: boolean;
  copyProgress?: string;
  copyError?: string;
}>();
const emit = defineEmits<{ copy: []; close: [] }>();
const document = computed(() => ({
  title: props.title,
  description: props.process.note,
  nodes: layoutCaseNodes(props.process).map((node) => ({
    id: node.id,
    name: node.name,
    type: node.kind === "audio" ? "music" : node.kind,
    x: node.x * 3.4,
    y: node.y * 2.7,
    inputs: { prompt: node.prompt },
    config: node.parameters,
    outputUrl: node.kind === "image" ? node.image : "",
    outputText: node.kind === "text" ? node.prompt : "",
    // Curated process files only contain cover images, never playable videos.
    data: {
      poster: node.kind !== "image" ? node.image : "",
      recordedParameters: node.parameters,
    },
  })),
  edges: props.process.edges,
}));
</script>
<template>
  <CanvasProcessViewer
    :document="document"
    :copying="copying"
    :copy-progress="copyProgress"
    :copy-error="copyError"
    @copy="emit('copy')"
    @close="emit('close')"
  />
</template>
