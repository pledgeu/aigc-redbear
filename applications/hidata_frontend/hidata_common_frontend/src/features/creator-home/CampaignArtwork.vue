<template>
  <span class="creator-campaign-visual" aria-hidden="true">
    <img class="creator-campaign-image" :src="homeArtwork(campaign.image)" alt="" width="1672" height="941" loading="lazy" decoding="async">
    <span class="creator-poster-copy">
      <span class="creator-poster-eyebrow">{{ campaign.eyebrow }}</span>
      <span class="creator-poster-headline"><span v-for="line in campaign.headline" :key="line">{{ line }}</span></span>
      <span class="creator-poster-tagline">{{ campaign.tagline }}</span>
    </span>
  </span>
</template>

<script setup lang="ts">
import { homeArtwork, type HomeCampaign } from './catalog'
defineProps<{ campaign: HomeCampaign }>()
</script>
